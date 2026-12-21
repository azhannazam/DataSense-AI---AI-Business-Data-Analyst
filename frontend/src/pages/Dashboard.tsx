import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Pencil, RefreshCw, Trash2 } from "lucide-react";
import { type FormEvent, Suspense, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";

import { api } from "../api/client";
import { drawable } from "../charts/data";
import { Chart } from "../components/ChartPanel";
import { DataGrid } from "../components/DataGrid";
import { SqlText } from "../components/SqlBlock";
import {
  Button,
  cx,
  EmptyState,
  ErrorBanner,
  Field,
  IconButton,
  linkButton,
  messageOf,
  Modal,
  PageHeader,
  Spinner,
  useToast,
} from "../components/ui";
import { formatInt, formatWhen, plural } from "../lib/format";
import type { DatasetDetail, Pin, PinResult } from "../types";

export function DashboardPage() {
  const dataset = useOutletContext<DatasetDetail>();
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["pins", dataset.id],
    queryFn: () => api.get<{ items: Pin[] }>(`/datasets/${dataset.id}/pins`),
  });
  const pins = query.data?.items ?? [];
  return (
    <>
      <PageHeader
        title="Dashboard"
        sub={pins.length > 0 && `${plural(pins.length, "pinned answer")}. Each one runs again when you open this page.`}
        actions={
          pins.length > 0 && (
            <Button onClick={() => void client.refetchQueries({ queryKey: ["pin-result", dataset.id] })}>
              <RefreshCw size={16} aria-hidden /> Refresh all
            </Button>
          )
        }
      />
      <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />
      {query.isPending && <Spinner />}
      {query.data && pins.length === 0 && (
        <EmptyState
          title="Nothing pinned yet"
          action={
            <Link className={linkButton("primary")} to={`/datasets/${dataset.id}/ask`}>
              Ask a question
            </Link>
          }
        >
          Choose Pin under an answer to keep it here. Only you see your dashboard.
        </EmptyState>
      )}
      <ul aria-label="Pinned answers" className="grid grid-cols-1 gap-4 md:grid-cols-2 2xl:grid-cols-3">
        {pins.map((pin, i) => (
          <PinCard key={pin.id} pin={pin} first={i === 0} last={i === pins.length - 1} />
        ))}
      </ul>
    </>
  );
}

function PinCard({ pin, first, last }: { pin: Pin; first: boolean; last: boolean }) {
  const client = useQueryClient();
  const toast = useToast();
  const [renaming, setRenaming] = useState(false);
  const result = useQuery({
    queryKey: ["pin-result", pin.dataset_id, pin.id],
    queryFn: () => api.post<PinResult>(`/pins/${pin.id}/refresh`),
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const done = () => client.invalidateQueries({ queryKey: ["pins", pin.dataset_id] });
  const change = useMutation({
    mutationFn: (body: { title?: string; position?: number }) => api.patch(`/pins/${pin.id}`, body),
    onSuccess: async () => {
      await done();
      setRenaming(false);
    },
  });
  const remove = useMutation({
    mutationFn: () => api.delete(`/pins/${pin.id}`),
    onSuccess: async () => {
      void client.invalidateQueries({ queryKey: ["session", pin.session_id] });
      await done();
      toast("Removed from the dashboard. The answer is still in the history.");
    },
    onError: (error) => toast(messageOf(error), true),
  });
  const move = (position: number) => change.mutate({ position }, { onError: (error) => toast(messageOf(error), true) });
  const data = result.data;
  const answer = `/datasets/${pin.dataset_id}/ask/${pin.session_id}#q-${pin.question_id}`;
  return (
    <li className="panel flex min-w-0 flex-col gap-3 p-4">
      <div className="flex items-start justify-between gap-2">
        <h2 className="min-w-0 pt-1 font-semibold break-words">
          <Link to={answer} title={pin.question} className="hover:text-brand hover:underline">
            {pin.title}
          </Link>
        </h2>
        <div className="flex shrink-0">
          <IconButton
            label={`Move ${pin.title} earlier`}
            disabled={first || change.isPending}
            onClick={() => move(pin.position - 1)}
          >
            <ArrowLeft size={16} />
          </IconButton>
          <IconButton
            label={`Move ${pin.title} later`}
            disabled={last || change.isPending}
            onClick={() => move(pin.position + 1)}
          >
            <ArrowRight size={16} />
          </IconButton>
          <IconButton label={`Rename ${pin.title}`} onClick={() => setRenaming(true)}>
            <Pencil size={16} />
          </IconButton>
          <IconButton label={`Remove ${pin.title}`} disabled={remove.isPending} onClick={() => remove.mutate()}>
            <Trash2 size={16} />
          </IconButton>
        </div>
      </div>

      <div className={cx("min-w-0 flex-1", result.isFetching && data && "opacity-60")} aria-busy={result.isFetching}>
        {result.isPending && <Spinner label="Running…" />}
        {result.error ? (
          <div className="space-y-3">
            <p className="font-medium text-warn">Needs attention</p>
            <ErrorBanner error={result.error} onRetry={() => void result.refetch()} />
            <SqlText sql={pin.sql} />
            <p className="text-sm text-muted">
              If the data was imported differently, ask the question again and pin the new answer.
            </p>
          </div>
        ) : (
          data && <PinBody result={data} title={pin.title} />
        )}
      </div>

      {data && !result.error && (
        <footer className="flex items-center justify-between gap-2 text-sm text-muted">
          <span>
            {data.truncated ? `First ${formatInt(data.row_count)} rows` : plural(data.row_count, "row")}, updated{" "}
            {formatWhen(data.refreshed_at)}
          </span>
          <IconButton label={`Refresh ${pin.title}`} disabled={result.isFetching} onClick={() => void result.refetch()}>
            <RefreshCw size={16} className={cx(result.isFetching && "animate-spin")} />
          </IconButton>
        </footer>
      )}

      {renaming && (
        <Modal title="Rename" onClose={() => setRenaming(false)}>
          <form
            className="space-y-4"
            onSubmit={(e: FormEvent<HTMLFormElement>) => {
              e.preventDefault();
              change.mutate({ title: String(new FormData(e.currentTarget).get("title")) });
            }}
          >
            <Field label="Title">
              {(id) => (
                <input id={id} name="title" className="input" required maxLength={120} defaultValue={pin.title} />
              )}
            </Field>
            <ErrorBanner error={change.error} />
            <Button type="submit" variant="primary" busy={change.isPending}>
              Save
            </Button>
          </form>
        </Modal>
      )}
    </li>
  );
}

function PinBody({ result, title }: { result: PinResult; title: string }) {
  if (result.row_count === 0) return <p className="rounded-[0.45rem] bg-wash px-4 py-3">No rows match any more.</p>;
  if (!drawable(result.chart))
    return <DataGrid caption={title} columns={result.columns} rows={result.rows} maxHeight={300} />;
  return (
    <>
      <Suspense fallback={<Spinner label="Drawing…" />}>
        <Chart spec={result.chart} />
      </Suspense>
      {result.chart.note && <p className="mt-1 text-sm text-muted">{result.chart.note}</p>}
    </>
  );
}

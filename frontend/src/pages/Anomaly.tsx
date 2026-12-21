import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, MessageSquareText, RotateCcw } from "lucide-react";
import { Suspense, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";

import { api } from "../api/client";
import { drawable } from "../charts/data";
import { Chart } from "../components/ChartPanel";
import { DataGrid } from "../components/DataGrid";
import { Badge, Button, ErrorBanner, Field, linkButton, PageHeader, Spinner, useToast } from "../components/ui";
import { DETECTORS, measured, questionFor, SEVERITY, STATUS, whereOf } from "../lib/anomalies";
import { formatInt, formatNumber, formatWhen } from "../lib/format";
import type { AnomalyDetail } from "../types";

export function AnomalyPage() {
  const { id, aid } = useParams();
  const back = (useLocation().state as { search?: string } | null)?.search ?? "";
  const query = useQuery({
    queryKey: ["anomaly", Number(aid)],
    queryFn: () => api.get<AnomalyDetail>(`/anomalies/${aid}`),
  });
  const a = query.data;
  const list = (
    <Link
      to={{ pathname: `/datasets/${id}/anomalies`, search: back }}
      className="mb-3 inline-flex min-h-10 items-center gap-2 text-muted hover:text-brand"
    >
      <ArrowLeft size={17} aria-hidden /> All anomalies
    </Link>
  );
  if (!a)
    return (
      <>
        {list}
        {query.isPending ? <Spinner /> : <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />}
      </>
    );
  const values = measured(a);
  const kind = DETECTORS[a.detector];
  const facts: [string, string][] = [
    ["Table", a.table ?? ""],
    ["Column", a.column ?? ""],
    [
      "Group",
      Object.entries(a.group ?? {})
        .map(([name, value]) => `${name}: ${value}`)
        .join(", "),
    ],
    ["Where", whereOf(a)],
    ["Observed", values?.observed ?? ""],
    ["Expected", values?.expected ?? ""],
    ["Score", formatNumber(a.score)],
  ];
  return (
    <>
      {list}
      <PageHeader
        title={[kind.label, a.column].filter(Boolean).join(": ")}
        sub={
          <span className="flex flex-wrap items-center gap-2">
            <Badge tone={SEVERITY[a.severity].tone}>{SEVERITY[a.severity].label} severity</Badge>
            <Badge tone={a.status === "NEW" ? "neutral" : "brand"}>{STATUS[a.status]}</Badge>
          </span>
        }
        actions={
          <Link
            className={linkButton()}
            to={{ pathname: `/datasets/${id}/ask/new`, search: new URLSearchParams({ q: questionFor(a) }).toString() }}
          >
            <MessageSquareText size={17} aria-hidden /> Ask about this
          </Link>
        }
      />
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-5">
          <p className="max-w-prose text-lg break-words">{a.explanation}</p>
          {drawable(a.chart) && (
            <section className="panel p-4" aria-label="Chart">
              <h2 className="mb-1 font-medium break-words">{a.chart.title}</h2>
              <Suspense fallback={<Spinner label="Drawing…" />}>
                <Chart spec={a.chart} />
              </Suspense>
              <p className="mt-1 text-sm text-muted">
                Amber marks what was flagged. {a.chart.band && "The grey band is the expected range. "}
                {a.chart.note}
              </p>
            </section>
          )}
          {a.rows.length > 0 && (
            <section>
              <h2 className="mb-2 font-medium">
                {a.detector === "TIME_SERIES" ? "Rows of this period" : "Affected rows"}
              </h2>
              <DataGrid
                caption="Affected rows"
                columns={a.columns.map((c) => (c.name === "_row_id" ? { ...c, title: "Source row" } : c))}
                rows={a.rows}
              />
              {a.row_total > a.rows.length && (
                <p className="mt-1 text-sm text-muted">
                  Showing {formatInt(a.rows.length)} of {formatInt(a.row_total)} rows
                </p>
              )}
            </section>
          )}
        </div>
        <aside className="min-w-0 space-y-5">
          <dl className="panel grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 p-4">
            {facts
              .filter(([, value]) => value)
              .map(([name, value]) => (
                <div key={name} className="contents">
                  <dt className="text-muted">{name}</dt>
                  <dd className="break-words tabular">{value}</dd>
                </div>
              ))}
          </dl>
          <Review key={`${a.id}:${a.status}`} anomaly={a} />
          <section className="text-sm text-muted">
            <h2 className="font-medium text-ink">How it was found</h2>
            <p>{kind.how}</p>
            <p className="mt-2">Method: {a.method}.</p>
            <p className="mt-2">This is a statistical flag. Check the source before you change or remove anything.</p>
          </section>
        </aside>
      </div>
    </>
  );
}

const DONE = { acknowledge: "Acknowledged", dismiss: "Dismissed", reopen: "Marked as new again" };

function Review({ anomaly: a }: { anomaly: AnomalyDetail }) {
  const client = useQueryClient();
  const toast = useToast();
  const [note, setNote] = useState(a.note ?? "");
  const decide = useMutation({
    mutationFn: (action: keyof typeof DONE) =>
      api.post(`/anomalies/${a.id}/${action}`, action === "reopen" ? undefined : { note: note.trim() || null }),
    onSuccess: async (_, action) => {
      toast(DONE[action]);
      for (const key of [["anomalies", a.dataset_id], ["datasets"]]) void client.invalidateQueries({ queryKey: key });
      await client.invalidateQueries({ queryKey: ["anomaly", a.id] });
    },
  });
  if (a.status !== "NEW")
    return (
      <section className="panel space-y-3 p-4" aria-label="Review">
        <p>
          {STATUS[a.status]} {formatWhen(a.status_at)}
          {a.status === "DISMISSED" && ". Later scans will not raise it again."}
        </p>
        {a.note && <p className="break-words whitespace-pre-line">“{a.note}”</p>}
        <ErrorBanner error={decide.error} />
        {a.is_owner && (
          <Button size="sm" busy={decide.isPending} onClick={() => decide.mutate("reopen")}>
            <RotateCcw size={15} aria-hidden /> Undo
          </Button>
        )}
      </section>
    );
  if (!a.is_owner)
    return <p className="panel p-4 text-muted">Only the owner of the dataset can acknowledge or dismiss this.</p>;
  return (
    <section className="panel space-y-3 p-4" aria-label="Review">
      <Field label="Note (optional)">
        {(id) => (
          <textarea
            id={id}
            rows={2}
            maxLength={500}
            className="input"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        )}
      </Field>
      <ErrorBanner error={decide.error} />
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" disabled={decide.isPending} onClick={() => decide.mutate("acknowledge")}>
          Acknowledge
        </Button>
        <Button disabled={decide.isPending} onClick={() => decide.mutate("dismiss")}>
          Dismiss
        </Button>
      </div>
      <p className="text-sm text-muted">Acknowledge what is real. Dismiss what is fine, and it will not come back.</p>
    </section>
  );
}

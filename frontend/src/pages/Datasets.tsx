import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, Trash2, Upload, Users } from "lucide-react";
import { type DragEvent, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { api, ApiError, uploadFile } from "../api/client";
import {
  Badge,
  Button,
  Confirm,
  cx,
  EmptyState,
  ErrorBanner,
  IconButton,
  PageHeader,
  Progress,
  Spinner,
  type Tone,
  useToast,
} from "../components/ui";
import { formatBytes, formatWhen, plural } from "../lib/format";
import type { DatasetStatus, DatasetSummary, Health } from "../types";

export const STATUS: Record<DatasetStatus, { label: string; tone: Tone; busy?: boolean }> = {
  UPLOADED: { label: "Uploaded", tone: "neutral" },
  QUEUED: { label: "Waiting to import", tone: "neutral", busy: true },
  PARSING: { label: "Reading file", tone: "neutral", busy: true },
  NEEDS_REVIEW: { label: "Needs review", tone: "warn" },
  LOADING: { label: "Importing", tone: "neutral", busy: true },
  PROFILING: { label: "Profiling", tone: "neutral", busy: true },
  READY: { label: "Ready", tone: "brand" },
  FAILED: { label: "Import failed", tone: "bad" },
  DELETING: { label: "Deleting", tone: "neutral", busy: true },
};

export const useDatasets = () =>
  useQuery({
    queryKey: ["datasets"],
    queryFn: () => api.get<{ items: DatasetSummary[] }>("/datasets"),
    refetchInterval: (q) => (q.state.data?.items.some((d) => STATUS[d.status].busy) ? 1500 : false),
  });

export function DatasetsPage() {
  const { data, error, isPending, refetch } = useDatasets();
  const client = useQueryClient();
  const toast = useToast();
  const input = useRef<HTMLInputElement>(null);
  const [share, setShare] = useState(0);
  const [over, setOver] = useState(false);
  const [doomed, setDoomed] = useState<DatasetSummary | null>(null);
  const refresh = () => client.invalidateQueries({ queryKey: ["datasets"] });

  const upload = useMutation({
    mutationFn: (file: File) => {
      if (!/\.(xlsx|csv)$/i.test(file.name))
        throw new ApiError(400, "UNSUPPORTED_FILE_TYPE", "Choose an Excel workbook (.xlsx) or a CSV file (.csv).");
      const limit = client.getQueryData<Health>(["health"])?.limits.max_upload_mb ?? 50;
      if (file.size > limit * 1024 * 1024)
        throw new ApiError(400, "FILE_TOO_LARGE", `The file is larger than the ${limit} MB limit.`);
      return uploadFile<DatasetSummary>("/datasets", file, setShare);
    },
    onSuccess: (d) => {
      toast(`Uploaded ${d.original_filename}`);
      void refresh();
    },
    onSettled: () => setShare(0),
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.delete(`/datasets/${id}`),
    onSuccess: () => {
      setDoomed(null);
      toast("Dataset deleted");
      void refresh();
    },
  });
  const pick = (files: FileList | null) => {
    if (!files?.[0]) return;
    if (files.length > 1) toast("Only the first file was taken. Upload one file at a time.", true);
    upload.mutate(files[0]);
  };
  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    if (!upload.isPending) pick(e.dataTransfer.files);
  };
  const items = data?.items ?? [];

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && setOver(false)}
      onDrop={drop}
    >
      <PageHeader
        title="Datasets"
        sub="Each file you upload becomes a dataset you can profile and question."
        actions={
          <Button variant="primary" busy={upload.isPending} onClick={() => input.current?.click()}>
            {!upload.isPending && <Upload size={17} aria-hidden />} Upload file
          </Button>
        }
      />
      <input
        ref={input}
        type="file"
        accept=".xlsx,.csv"
        className="sr-only"
        tabIndex={-1}
        aria-label="Choose a file to upload"
        onChange={(e) => {
          pick(e.target.files);
          e.target.value = "";
        }}
      />
      <div className="mb-4 space-y-3">
        <ErrorBanner error={upload.error} />
        {upload.isPending && <Progress value={share} label="Uploading" />}
        <ErrorBanner error={error} onRetry={() => void refetch()} />
      </div>

      <div
        className={cx(
          "rounded-[0.625rem] transition-shadow",
          over && "ring-2 ring-brand ring-offset-4 ring-offset-paper",
        )}
      >
        {isPending ? (
          <Spinner />
        ) : items.length === 0 && !error ? (
          <EmptyState
            title="Upload your first file"
            action={<Button onClick={() => input.current?.click()}>Choose a file</Button>}
          >
            Drop an Excel workbook (.xlsx) or CSV file here. Up to 50 MB. The file stays on this computer.
          </EmptyState>
        ) : (
          <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-3">
            {items.map((d) => (
              <DatasetCard
                key={d.id}
                dataset={d}
                onDelete={() => {
                  remove.reset();
                  setDoomed(d);
                }}
              />
            ))}
          </ul>
        )}
      </div>
      {doomed && (
        <Confirm
          title={`Delete “${doomed.name}”?`}
          body="This removes the uploaded file, its imported tables, questions, anomalies and pins. It cannot be undone."
          action="Delete dataset"
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate(doomed.id)}
          onClose={() => setDoomed(null)}
        />
      )}
    </div>
  );
}

function DatasetCard({ dataset: d, onDelete }: { dataset: DatasetSummary; onDelete: () => void }) {
  const status = STATUS[d.status];
  return (
    <li className="panel flex flex-col gap-3 p-4">
      <div className="flex items-start gap-3">
        <FileSpreadsheet size={22} className="mt-0.5 shrink-0 text-brand" aria-hidden />
        <div className="min-w-0 flex-1">
          <h2 className="truncate font-semibold" title={d.name}>
            <Link
              to={d.status === "NEEDS_REVIEW" && d.is_owner ? `/datasets/${d.id}/import` : `/datasets/${d.id}`}
              className="hover:text-brand hover:underline"
            >
              {d.name}
            </Link>
          </h2>
          <p className="truncate text-sm text-muted" title={d.original_filename}>
            {d.original_filename}, {formatBytes(d.file_size_bytes)}
          </p>
        </div>
        {d.is_owner && (
          <IconButton label={`Delete ${d.name}`} onClick={onDelete} className="-mt-1 -mr-1">
            <Trash2 size={17} />
          </IconButton>
        )}
      </div>
      {d.status === "READY" && (
        <p className="tabular">
          {plural(d.total_rows, "row")} × {plural(d.column_count, "column")}
          {d.anomaly_count > 0 && (
            <>
              {", "}
              <Link to={`/datasets/${d.id}/anomalies`} className="text-warn underline">
                {plural(d.anomaly_count, "new anomaly", "new anomalies")}
              </Link>
            </>
          )}
        </p>
      )}
      {status.busy && <Progress value={d.progress} label={status.label} />}
      {d.error_message && <p className="text-sm text-bad">{d.error_message}</p>}
      <div className="mt-auto flex flex-wrap items-center gap-2 text-sm text-muted">
        <Badge tone={status.tone}>{status.label}</Badge>
        {d.visibility === "ALL" && (
          <Badge>
            <Users size={12} aria-hidden /> {d.is_owner ? "Shared" : `From ${d.owner}`}
          </Badge>
        )}
        <span>{formatWhen(d.created_at)}</span>
      </div>
    </li>
  );
}

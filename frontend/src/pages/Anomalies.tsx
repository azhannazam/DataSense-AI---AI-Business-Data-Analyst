import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ScanSearch } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, Navigate, useOutletContext, useParams, useSearchParams } from "react-router-dom";

import { api } from "../api/client";
import { Pager } from "../components/DataGrid";
import { Badge, Button, cx, EmptyState, ErrorBanner, Field, Modal, PageHeader, Spinner } from "../components/ui";
import { useSchema } from "../hooks/useDataset";
import { DETECTORS, measured, SEVERITY, STATUS, whereOf } from "../lib/anomalies";
import { formatInt, formatWhen, isNumeric, plural } from "../lib/format";
import type { Anomaly, AnomalyDetail, AnomalyList, AnomalyRun, DatasetDetail, Detector, Severity } from "../types";

const SIZE = 25;
const active = (run: AnomalyRun | undefined) => run?.status === "QUEUED" || run?.status === "RUNNING";

export function AnomaliesPage() {
  const dataset = useOutletContext<DatasetDetail>();
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [form, setForm] = useState(false);
  // Filters live in the address, so going back from a finding returns to the same list.
  const get = (name: string) => params.get(name) ?? "";
  const set = (name: string, value: string) =>
    setParams(
      (old) => {
        const next = new URLSearchParams(old);
        if (value) next.set(name, value);
        else next.delete(name);
        if (name !== "page") next.delete("page");
        return next;
      },
      { replace: true },
    );
  const page = Math.max(1, Number(get("page")) || 1);
  const status = get("status") || "OPEN";
  const run = get("run");

  const runs = useQuery({
    queryKey: ["scans", dataset.id],
    queryFn: () => api.get<{ items: AnomalyRun[] }>(`/datasets/${dataset.id}/anomaly-runs`),
    refetchInterval: (q) => (active(q.state.data?.items[0]) ? 1500 : false),
  });
  const latest = runs.data?.items[0];
  const scanning = active(latest);
  const list = useQuery({
    queryKey: ["anomalies", dataset.id, params.toString()],
    queryFn: () => {
      const search = new URLSearchParams({ page: String(page), page_size: String(SIZE) });
      if (status !== "ANY") search.set("status", status);
      for (const name of ["detector", "severity", "column", "run"]) if (get(name)) search.set(name, get(name));
      return api.get<AnomalyList>(`/datasets/${dataset.id}/anomalies?${search.toString()}`);
    },
    placeholderData: keepPreviousData,
  });
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !scanning) {
      void client.invalidateQueries({ queryKey: ["anomalies", dataset.id] });
      void client.invalidateQueries({ queryKey: ["datasets"] });
    }
    was.current = scanning;
  }, [scanning, client, dataset.id]);

  const data = list.data;
  const filtered = ["detector", "severity", "column", "status"].some(get);
  const choice = (name: string, label: string, any: string, options: [value: string, label: string][]) => (
    <select
      aria-label={label}
      className="input sm:!w-auto"
      value={get(name)}
      onChange={(e) => set(name, e.target.value)}
    >
      <option value="">{any}</option>
      {options.map(([value, text]) => (
        <option key={value} value={value}>
          {text}
        </option>
      ))}
    </select>
  );
  return (
    <>
      <PageHeader
        title="Anomalies"
        sub="Found by statistics. Each one is a reason to look, not proof of an error."
        actions={
          <Button variant="primary" busy={scanning} onClick={() => setForm(true)}>
            {!scanning && <ScanSearch size={17} aria-hidden />} {scanning ? "Scanning…" : "Run scan"}
          </Button>
        }
      />
      <ScanStatus run={latest} />
      <ErrorBanner error={runs.error} onRetry={() => void runs.refetch()} />
      {run && (
        <p className="mb-4 flex flex-wrap items-center gap-x-3 rounded-[0.45rem] bg-brand-soft px-4 py-2 text-brand-dark">
          Only the findings of one scan are shown.
          <button type="button" className="min-h-9 font-medium underline" onClick={() => set("run", "")}>
            Show all
          </button>
        </p>
      )}
      {data && (
        <div className="mb-4 grid grid-cols-3 gap-2 md:max-w-xl md:gap-3" role="group" aria-label="Filter by severity">
          {(["HIGH", "MEDIUM", "LOW"] as Severity[]).map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={get("severity") === s}
              onClick={() => set("severity", get("severity") === s ? "" : s)}
              className={cx(
                "panel px-3 py-2.5 text-left transition-colors hover:border-brand md:px-4",
                get("severity") === s && "!border-brand bg-brand-soft/50",
              )}
            >
              <span className="block text-2xl font-semibold tabular">{formatInt(data.by_severity[s])}</span>
              <span className="text-sm text-muted">{SEVERITY[s].label}</span>
            </button>
          ))}
        </div>
      )}
      <div className="mb-4 grid grid-cols-1 gap-2 sm:flex sm:flex-wrap">
        {choice(
          "detector",
          "Kind",
          "Every kind",
          (data?.detectors ?? []).map((d) => [d, DETECTORS[d].finds]),
        )}
        {choice(
          "column",
          "Column",
          "Every column",
          (data?.columns ?? []).map((c) => [c, c]),
        )}
        {choice("status", "Status", "Not dismissed", [...Object.entries(STATUS), ["ANY", "Any status"]])}
      </div>
      <ErrorBanner error={list.error} onRetry={() => void list.refetch()} />
      {list.isPending && <Spinner />}
      {data?.items.length === 0 &&
        !scanning &&
        (filtered ? (
          <EmptyState
            title="No matching anomalies"
            action={<Button onClick={() => setParams(run ? { run } : {}, { replace: true })}>Clear filters</Button>}
          />
        ) : latest?.status === "SUCCEEDED" || run ? (
          <EmptyState title="No open findings">
            Nothing is waiting for review. The notes of the scan say what could not be checked. To look closer, scan one
            measure, for example per week.
          </EmptyState>
        ) : runs.isSuccess && !latest ? (
          <EmptyState
            title="Not scanned yet"
            action={
              <Button variant="primary" onClick={() => setForm(true)}>
                Run the first scan
              </Button>
            }
          />
        ) : null)}
      {data && data.items.length > 0 && (
        <ul
          className={cx("panel divide-y divide-line", list.isPlaceholderData && "pointer-events-none opacity-60")}
          aria-label="Findings"
          aria-busy={list.isPlaceholderData}
        >
          {data.items.map((a) => (
            <AnomalyItem key={a.id} anomaly={a} search={params.toString()} />
          ))}
        </ul>
      )}
      {data && data.total > 0 && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 text-sm text-muted">
          <span>{plural(data.total, "anomaly", "anomalies")}</span>
          <Pager page={page} pages={Math.ceil(data.total / SIZE)} onPage={(n) => set("page", String(n))} />
        </div>
      )}
      {form && <ScanForm dataset={dataset} onClose={() => setForm(false)} />}
    </>
  );
}

function ScanStatus({ run }: { run: AnomalyRun | undefined }) {
  if (!run) return null;
  if (active(run)) return <Spinner label="Scanning the data. You can leave this page." />;
  if (run.status === "FAILED")
    return (
      <div className="mb-4">
        <ErrorBanner error={`The last scan failed. ${run.summary?.error ?? ""}`} />
      </div>
    );
  const notes = run.summary?.notes ?? [];
  const omitted = run.summary?.omitted ?? 0;
  return (
    <div className="mb-4 text-sm text-muted">
      <p>
        Last scan {formatWhen(run.finished_at)}: {plural(run.summary?.total ?? 0, "finding")},{" "}
        {formatInt(run.summary?.new ?? 0)} new.
        {omitted > 0 && ` ${plural(omitted, "weaker finding")} left out.`}
      </p>
      {notes.length > 0 && (
        <details className="mt-1">
          <summary className="min-h-9 cursor-pointer py-1.5 underline">
            {plural(notes.length, "note")} on what was skipped or limited
          </summary>
          <ul className="list-disc space-y-1 pl-5">
            {notes.map((n, i) => (
              <li key={i}>
                {n.table}: {n.text}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function AnomalyItem({ anomaly: a, search }: { anomaly: Anomaly; search: string }) {
  const values = measured(a);
  return (
    <li className="relative p-4 hover:bg-paper">
      <div className="mb-1 flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={SEVERITY[a.severity].tone}>{SEVERITY[a.severity].label}</Badge>
        <span className="font-medium">{DETECTORS[a.detector].label}</span>
        <span className="min-w-0 break-words text-muted">
          {[a.column ?? a.table, whereOf(a)].filter(Boolean).join(", ")}
        </span>
        {a.status !== "NEW" && <Badge tone="brand">{STATUS[a.status]}</Badge>}
      </div>
      <Link
        to={`/datasets/${a.dataset_id}/anomalies/${a.id}`}
        state={{ search }}
        className={cx(
          "block max-w-prose break-words after:absolute after:inset-0 hover:text-brand",
          a.status === "DISMISSED" && "text-muted",
        )}
      >
        {a.explanation}
      </Link>
      <p className="mt-1 text-sm break-words text-muted tabular">
        {values && `Observed ${values.observed}`}
        {values?.expected && `, expected ${values.expected}`}
        {values && ". "}
        {a.method}
      </p>
      {a.note && <p className="mt-1 text-sm break-words">Note: {a.note}</p>}
    </li>
  );
}

const PERIODS: [string, string][] = [
  ["DAY", "Day"],
  ["WEEK", "Week"],
  ["MONTH", "Month"],
];
const TOTALS: [string, string][] = [
  ["SUM", "Total"],
  ["AVG", "Average"],
  ["COUNT", "Number of rows"],
  ["MIN", "Lowest value"],
  ["MAX", "Highest value"],
];

function ScanForm({ dataset, onClose }: { dataset: DatasetDetail; onClose: () => void }) {
  const client = useQueryClient();
  const schema = useSchema(dataset.id);
  const [values, setValues] = useState<Record<string, string>>({});
  const [detectors, setDetectors] = useState<Detector[]>([]);
  const tables = schema.data?.tables ?? [];
  const table = tables.find((t) => t.table_name === values.table) ?? (tables.length === 1 ? tables[0] : undefined);
  const start = useMutation({
    mutationFn: () => {
      const chosen = Object.fromEntries(Object.entries(values).filter(([, value]) => value));
      return api.post(`/datasets/${dataset.id}/anomaly-runs`, { ...chosen, detectors });
    },
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["scans", dataset.id] });
      onClose();
    },
  });
  const pick = (name: string, label: string, any: string, options: [value: string, label: string][]) => (
    <Field label={label}>
      {(id) => (
        <select
          id={id}
          className="input"
          value={values[name] ?? ""}
          disabled={options.length === 0}
          onChange={(e) => {
            const value = e.target.value;
            // Columns belong to a table, so another table starts with a clean form.
            setValues((old) => (name === "table" ? { table: value } : { ...old, [name]: value }));
          }}
        >
          <option value="">{any}</option>
          {options.map(([value, text]) => (
            <option key={value} value={value}>
              {text}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
  const columns = (types: (type: string, role: string) => boolean): [string, string][] =>
    (table?.columns ?? [])
      .filter((c) => types(c.data_type, c.semantic_role))
      .map((c) => [c.column_name, c.source_name || c.column_name]);
  return (
    <Modal title="Run a scan" onClose={onClose} wide>
      <form
        className="space-y-4"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          start.mutate();
        }}
      >
        <p className="text-muted">Leave everything as it is to check the whole dataset, or narrow the scan down.</p>
        <ErrorBanner error={schema.error} onRetry={() => void schema.refetch()} />
        <fieldset>
          <legend className="mb-1 text-sm font-medium">Look for (nothing selected means every check)</legend>
          <div className="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
            {(Object.keys(DETECTORS) as Detector[])
              .filter((d) => d !== "MULTIVARIATE") // switched on in the settings
              .map((d) => (
                <label key={d} className="flex min-h-10 items-center gap-2">
                  <input
                    type="checkbox"
                    className="size-4 accent-brand"
                    checked={detectors.includes(d)}
                    onChange={(e) =>
                      setDetectors((old) => (e.target.checked ? [...old, d] : old.filter((x) => x !== d)))
                    }
                  />
                  {DETECTORS[d].finds}
                </label>
              ))}
          </div>
        </fieldset>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {tables.length > 1 &&
            pick(
              "table",
              "Table",
              "All tables",
              tables.map((t) => [t.table_name, t.source_name]),
            )}
          {table ? (
            <>
              {pick(
                "measure",
                "Measure",
                "All measures",
                columns((type) => isNumeric(type)),
              )}
              {pick(
                "time_column",
                "Date column",
                "Choose for me",
                columns((type) => type.startsWith("DATE")),
              )}
              {pick("granularity", "Compare periods by", "Choose for me", PERIODS)}
              {pick("aggregation", "Combine each period as", "Choose for me", TOTALS)}
              {pick(
                "group_by",
                "Compare within each",
                "Choose for me",
                columns((_, role) => role === "DIMENSION" || role === "IDENTIFIER"),
              )}
            </>
          ) : (
            tables.length > 1 && <p className="self-end text-sm text-muted">Choose a table to select its columns.</p>
          )}
        </div>
        <ErrorBanner error={start.error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" busy={start.isPending}>
            Start scan
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** Short links: /anomalies/:aid opens the finding inside its dataset. */
export function AnomalyRedirect() {
  const { aid } = useParams();
  const query = useQuery({
    queryKey: ["anomaly", Number(aid)],
    queryFn: () => api.get<AnomalyDetail>(`/anomalies/${aid}`),
  });
  if (query.isPending) return <Spinner />;
  if (!query.data) return <ErrorBanner error={query.error} />;
  return <Navigate replace to={`/datasets/${query.data.dataset_id}/anomalies/${aid}`} />;
}

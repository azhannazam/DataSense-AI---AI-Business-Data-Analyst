import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, EyeOff, RotateCcw } from "lucide-react";
import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { api } from "../api/client";
import {
  Badge,
  Button,
  cx,
  EmptyState,
  ErrorBanner,
  linkButton,
  PageHeader,
  Progress,
  Spinner,
  Tabs,
} from "../components/ui";
import { BUSY, useDataset, useDatasetId } from "../hooks/useDataset";
import { formatInt, plural } from "../lib/format";
import type {
  ColumnOverride,
  DatasetDetail,
  DataType,
  ImportOptions,
  ImportPreview,
  TableOverride,
  Warning,
} from "../types";
import { STATUS } from "./Datasets";

const TYPES: [DataType, string][] = [
  ["INTEGER", "Whole number"],
  ["DECIMAL", "Decimal number"],
  ["TEXT", "Text"],
  ["DATE", "Date"],
  ["DATETIME", "Date and time"],
  ["BOOLEAN", "Yes / no"],
];

const REASONS: Record<string, string> = {
  TITLE_ROW: "Title",
  ABOVE_HEADER: "Above header",
  GROUP_HEADER: "Group header",
  TOTALS_ROW: "Totals",
  FOOTER_ROW: "Footer",
};

export function ImportReviewPage() {
  const id = useDatasetId();
  const navigate = useNavigate();
  const client = useQueryClient();
  const dataset = useDataset(id);
  const status = dataset.data?.status;
  const reviewable = !!status && !BUSY.includes(status);
  const preview = useQuery({
    queryKey: ["preview", id],
    queryFn: () => api.get<ImportPreview>(`/datasets/${id}/import-preview`),
    enabled: reviewable && status !== "FAILED",
  });
  const [tab, setTab] = useState(0);
  const settle = (d: DatasetDetail) => client.setQueryData(["dataset", id], d);
  const leave = (d: DatasetDetail) => {
    settle(d);
    navigate(`/datasets/${id}`);
  };
  const change = useMutation({
    mutationFn: (options: ImportOptions) => api.put<DatasetDetail>(`/datasets/${id}/import-options`, options),
    onSuccess: settle,
  });
  const confirm = useMutation({
    mutationFn: () => api.post<DatasetDetail>(`/datasets/${id}/confirm-import`),
    onSuccess: leave,
  });
  const discard = useMutation({
    mutationFn: () => api.post<DatasetDetail>(`/datasets/${id}/discard-import`),
    onSuccess: leave,
  });

  if (dataset.isPending) return <Spinner />;
  if (!dataset.data) return <ErrorBanner error={dataset.error} />;
  if (!dataset.data.is_owner) return <Navigate to={`/datasets/${id}`} replace />;
  if (status === "FAILED")
    return (
      <ImportFailed
        dataset={dataset.data}
        onReset={() => change.mutate({})}
        error={change.error}
        busy={change.isPending}
      />
    );
  if (!reviewable || change.isPending) return <Importing dataset={dataset.data} />;
  if (!preview.data)
    return preview.error ? <ErrorBanner error={preview.error} onRetry={() => void preview.refetch()} /> : <Spinner />;

  const { detected, tables, warnings, options } = preview.data;
  const table = tables[Math.min(tab, tables.length - 1)]!;
  const override = options.tables?.[table.source_name] ?? {};
  const setTable = (patch: TableOverride) =>
    change.mutate({ ...options, tables: { ...options.tables, [table.source_name]: { ...override, ...patch } } });
  const setColumn = (ordinal: number, patch: ColumnOverride) =>
    setTable({ columns: { ...override.columns, [ordinal]: { ...override.columns?.[ordinal], ...patch } } });
  const failures = new Set(table.preview_failures.map(([r, c]) => `${r}:${c}`));
  const dropped = table.excluded_rows.filter((e) => e.reason !== "BLANK_ROW");
  const before = dropped.filter((e) => table.header_row !== null && e.row < table.header_row);
  const after = dropped.filter((e) => !before.includes(e));
  const isReady = status === "READY";
  const mine = warnings.filter((w) => !w.table || w.table === table.table_name);
  const headerChoices: [string, string][] = [
    ["0", "No header"],
    ...Array.from({ length: Math.max(20, table.header_row ?? 0) }, (_, i): [string, string] => [
      String(i + 1),
      `Row ${i + 1}`,
    ]),
  ];

  return (
    <>
      <PageHeader
        title={`Review ${dataset.data.name}`}
        sub="Check how the file was read. Corrections re-read the original; your file is never changed."
        actions={
          <>
            {!isReady && preview.data.can_discard && (
              <Button busy={discard.isPending} onClick={() => discard.mutate()}>
                Keep previous import
              </Button>
            )}
            {isReady ? (
              <Link to={`/datasets/${id}`} className={linkButton()}>
                Back to overview
              </Link>
            ) : (
              <Button variant="primary" busy={confirm.isPending} onClick={() => confirm.mutate()}>
                Confirm import
              </Button>
            )}
          </>
        }
      />
      <div className="space-y-4">
        <ErrorBanner error={change.error ?? confirm.error ?? discard.error} />
        {isReady && (
          <p className="rounded-[0.45rem] bg-brand-soft px-4 py-3">
            This file is imported. Changing an option below starts a new review.
          </p>
        )}

        <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
          <Choice
            label="Dates are"
            value={detected.date_order}
            options={[
              ["DMY", "Day first"],
              ["MDY", "Month first"],
            ]}
            onChange={(v) => change.mutate({ ...options, date_order: v as "DMY" | "MDY" })}
          />
          <Choice
            label="Numbers use"
            value={detected.decimal_style}
            options={[
              ["POINT", "1,234.50"],
              ["COMMA", "1.234,50"],
            ]}
            onChange={(v) => change.mutate({ ...options, decimal_style: v as "POINT" | "COMMA" })}
          />
          {detected.file_type === "CSV" && (
            <>
              <Choice
                label="Separator"
                value={detected.delimiter!}
                options={[
                  [",", "Comma"],
                  [";", "Semicolon"],
                  ["\t", "Tab"],
                  ["|", "Pipe"],
                ]}
                onChange={(v) => change.mutate({ ...options, delimiter: v })}
              />
              <Choice
                label="Encoding"
                value={detected.encoding!}
                options={[
                  ...new Set([detected.encoding!, "utf-8", "cp1252", "cp1250", "cp1251", "latin-1", "utf-16"]),
                ].map((e) => [e, e])}
                onChange={(v) => change.mutate({ ...options, encoding: v })}
              />
            </>
          )}
          <Choice
            label="Header row"
            value={String(table.header_row ?? 0)}
            options={headerChoices}
            onChange={(v) => setTable({ header_row: Number(v), columns: {} })}
          />
          {Object.keys(options).length > 0 && (
            <Button variant="ghost" onClick={() => change.mutate({})}>
              <RotateCcw size={16} aria-hidden /> Use detected settings
            </Button>
          )}
        </div>

        {mine.length > 0 && <WarningList warnings={mine} />}

        {tables.length > 1 && (
          <Tabs
            label="Tables"
            value={table.source_name}
            onChange={(name) => setTab(tables.findIndex((t) => t.source_name === name))}
            items={tables.map((t) => {
              const count = warnings.filter((w) => w.table === t.table_name).length;
              return [
                t.source_name,
                <span key="label" className="flex items-center gap-2">
                  {t.source_name} {count > 0 && <Badge tone="warn">{count}</Badge>}
                </span>,
              ];
            })}
          />
        )}

        <p className="text-sm text-muted">
          {plural(table.row_count, "data row")} will become table{" "}
          <code className="font-mono text-ink">{table.table_name}</code>. Showing the first{" "}
          {formatInt(table.preview_rows.length)}.
        </p>
        <div
          className="panel relative overflow-auto"
          style={{ maxHeight: "65dvh" }}
          tabIndex={0}
          role="region"
          aria-label="Import preview"
        >
          <table className="border-separate border-spacing-0 text-left text-sm">
            <thead className="sticky top-0 z-10">
              <tr>
                <th scope="col" className="border-b border-line bg-wash px-3 py-2 align-bottom font-medium">
                  Row
                </th>
                {table.columns.map((c) => (
                  <th
                    key={c.ordinal}
                    scope="col"
                    className="min-w-44 border-b border-line bg-wash px-3 py-2 align-top font-normal"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className={cx("truncate font-medium", c.excluded && "line-through")} title={c.source_name}>
                        {c.source_name}
                      </span>
                      <button
                        type="button"
                        aria-pressed={c.excluded}
                        title={c.excluded ? "Include column" : "Exclude column"}
                        aria-label={`${c.excluded ? "Include" : "Exclude"} column ${c.source_name}`}
                        onClick={() => setColumn(c.ordinal, { excluded: !c.excluded })}
                        className={cx(
                          "grid size-8 shrink-0 place-items-center rounded hover:bg-white",
                          c.excluded ? "text-bad" : "text-muted",
                        )}
                      >
                        <EyeOff size={15} />
                      </button>
                    </div>
                    <code className="block truncate font-mono text-xs text-muted">{c.column_name}</code>
                    <select
                      aria-label={`Type of ${c.source_name}`}
                      disabled={c.excluded}
                      value={c.data_type}
                      onChange={(e) => setColumn(c.ordinal, { data_type: e.target.value as DataType })}
                      className={cx(
                        "mt-1.5 min-h-9 w-full rounded border bg-white px-1.5",
                        c.overridden ? "border-brand font-medium" : "border-[#b4c0ba]",
                      )}
                    >
                      {TYPES.map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                          {value === c.inferred_type ? " (detected)" : ""}
                        </option>
                      ))}
                    </select>
                    {c.unit && <span className="mt-1 block text-xs text-muted">Unit {c.unit}</span>}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {before.map((e) => (
                <ExcludedRow key={e.row} entry={e} span={table.columns.length} />
              ))}
              {table.preview_rows.map((row, r) => (
                <tr key={String(row[0])}>
                  <td className="border-b border-line/70 px-3 py-1.5 text-muted tabular">{row[0]}</td>
                  {table.columns.map((c, i) => {
                    const bad = failures.has(`${r}:${i}`);
                    return (
                      <td
                        key={c.ordinal}
                        title={bad ? "Cannot be read as this type; will be empty" : undefined}
                        className={cx(
                          "max-w-72 truncate border-b border-line/70 px-3 py-1.5",
                          c.excluded && "text-muted line-through",
                          bad && "bg-warn-soft text-warn",
                        )}
                      >
                        {bad && <AlertTriangle size={13} className="mr-1 inline" aria-label="Will be empty" />}
                        {row[i + 1]}
                      </td>
                    );
                  })}
                </tr>
              ))}
              {table.row_count > table.preview_rows.length && (
                <tr>
                  <td colSpan={table.columns.length + 1} className="px-3 py-2 text-muted">
                    {formatInt(table.row_count - table.preview_rows.length)} more rows
                  </td>
                </tr>
              )}
              {after.map((e) => (
                <ExcludedRow key={e.row} entry={e} span={table.columns.length} />
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

function ExcludedRow({ entry, span }: { entry: { row: number; reason: string; cells: string[] }; span: number }) {
  return (
    <tr className="bg-warn-soft text-warn">
      <td className="border-b border-line/70 px-3 py-1.5 tabular">{entry.row}</td>
      <td colSpan={span} className="border-b border-line/70 px-3 py-1.5">
        <strong className="font-medium">{REASONS[entry.reason] ?? entry.reason}, not imported:</strong>{" "}
        {entry.cells.join(", ")}
      </td>
    </tr>
  );
}

function Choice({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: [string, string][];
  onChange: (value: string) => void;
}) {
  return (
    <label className="text-sm">
      <span className="mb-1 block font-medium">{label}</span>
      <select
        className="min-h-10 rounded-[0.45rem] border border-[#b4c0ba] bg-white px-2"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map(([v, text]) => (
          <option key={v} value={v}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

export function WarningList({ warnings, withTable = false }: { warnings: Warning[]; withTable?: boolean }) {
  return (
    <section aria-label="Import warnings" className="rounded-[0.45rem] bg-warn-soft px-4 py-3 text-warn">
      <ul className="space-y-1.5">
        {warnings.map((w, i) => (
          <li key={i} className="flex gap-2">
            <AlertTriangle size={16} className="mt-1 shrink-0" aria-hidden />
            <span>
              {(w.column || (withTable && w.table)) && (
                <code className="mr-1.5 font-mono text-sm font-medium">
                  {[withTable && w.table, w.column].filter(Boolean).join(".")}
                </code>
              )}
              {w.message}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function Importing({ dataset }: { dataset: DatasetDetail }) {
  return (
    <EmptyState title={`${STATUS[dataset.status].label}…`}>
      <p className="mb-4">{dataset.original_filename}</p>
      <div className="w-64 max-w-full">
        <Progress value={dataset.progress} label={STATUS[dataset.status].label} />
      </div>
    </EmptyState>
  );
}

export function ImportFailed({
  dataset,
  onReset,
  busy,
  error,
}: {
  dataset: DatasetDetail;
  onReset?: () => void;
  busy?: boolean;
  error?: unknown;
}) {
  return (
    <EmptyState
      title="This file could not be imported"
      action={
        onReset ? (
          <Button busy={busy} onClick={onReset}>
            Read the file again
          </Button>
        ) : (
          dataset.is_owner && (
            <Link to={`/datasets/${dataset.id}/import`} className={linkButton()}>
              Import options
            </Link>
          )
        )
      }
    >
      <p className="text-bad">{dataset.error_message}</p>
      <p className="mt-2">Fix the file and upload it again, or read it again with the detected settings.</p>
      <ErrorBanner error={error} />
    </EmptyState>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Search, Settings2, Share2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";

import { api } from "../api/client";
import { DataGrid, Pager, type Sort } from "../components/DataGrid";
import {
  Badge,
  Button,
  ErrorBanner,
  Field,
  IconButton,
  linkButton,
  Modal,
  PageHeader,
  Spinner,
  Tabs,
  useToast,
} from "../components/ui";
import { useSchema } from "../hooks/useDataset";
import { formatCell, formatCompact, formatInt, formatNumber, isNumeric, plural } from "../lib/format";
import type { ColumnProfile, DatasetDetail, RowsPage, SchemaTable, SemanticRole } from "../types";
import { WarningList } from "./ImportReview";

const ROLE: Record<SemanticRole, string> = {
  MEASURE: "Measure",
  DIMENSION: "Dimension",
  TIME: "Time",
  IDENTIFIER: "Identifier",
  TEXT: "Free text",
};
const TYPE: Record<string, string> = {
  INTEGER: "whole number",
  DECIMAL: "decimal",
  TEXT: "text",
  DATE: "date",
  DATETIME: "date and time",
  BOOLEAN: "yes / no",
};

export function OverviewPage() {
  const dataset = useOutletContext<DatasetDetail>();
  const schema = useSchema(dataset.id);
  const [tab, setTab] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const tables = schema.data?.tables ?? [];
  const table = tables.find((t) => t.table_name === tab) ?? tables[0];
  const summary = `${plural(dataset.total_rows, "row")} in ${plural(dataset.table_count, "table")}, from ${dataset.original_filename}`;
  return (
    <>
      <PageHeader
        title={dataset.name}
        sub={dataset.description ? `${dataset.description} (${summary})` : summary}
        actions={
          dataset.is_owner && (
            <>
              <Button onClick={() => setEditing(true)}>
                <Share2 size={16} aria-hidden /> Details and sharing
              </Button>
              <Link to={`/datasets/${dataset.id}/import`} className={linkButton()}>
                <Settings2 size={16} aria-hidden /> Import settings
              </Link>
            </>
          )
        }
      />
      <div className="space-y-6">
        {dataset.warnings.length > 0 && <WarningList warnings={dataset.warnings} withTable={tables.length > 1} />}
        <ErrorBanner error={schema.error} onRetry={() => void schema.refetch()} />
        {schema.isPending && <Spinner />}
        {tables.length > 1 && table && (
          <Tabs
            label="Tables"
            value={table.table_name}
            onChange={setTab}
            items={tables.map((t) => [
              t.table_name,
              <span key="label">
                {t.source_name} <span className="text-sm text-muted tabular">{formatInt(t.row_count)}</span>
              </span>,
            ])}
          />
        )}
        {table && (
          <div key={table.id} className="space-y-6">
            <section aria-labelledby="columns-title">
              <h2 id="columns-title" className="mb-3 text-lg font-semibold">
                Columns
              </h2>
              <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
                {table.columns.map((c) => (
                  <ColumnCard key={c.id} dataset={dataset} column={c} rows={table.row_count} />
                ))}
              </ul>
              {table.excluded_columns.length > 0 && (
                <p className="mt-3 text-sm text-muted">Not imported: {table.excluded_columns.join(", ")}</p>
              )}
            </section>
            <Browser datasetId={dataset.id} table={table} />
          </div>
        )}
      </div>
      {editing && <DetailsDialog dataset={dataset} onClose={() => setEditing(false)} />}
    </>
  );
}

function ColumnCard({ dataset, column: c, rows }: { dataset: DatasetDetail; column: ColumnProfile; rows: number }) {
  const [editing, setEditing] = useState(false);
  const share = rows ? c.null_count / rows : 0;
  const numeric = isNumeric(c.data_type);
  const show = (v: string | number | null) =>
    v === null ? "none" : numeric ? formatNumber(Number(v)) : formatCell(v, c.data_type);
  const stats: [string, string][] = numeric
    ? [
        ["Lowest", show(c.min_value)],
        ["Highest", show(c.max_value)],
        ["Mean", show(c.mean)],
        ["Median", show(c.median)],
      ]
    : c.histogram.length
      ? [
          ["From", show(c.min_value)],
          ["To", show(c.max_value)],
        ]
      : [];
  stats.push(["Distinct", formatInt(c.distinct_count)]);
  stats.push([
    "Empty",
    c.null_count ? `${formatInt(c.null_count)} (${share < 0.001 ? "<0.1" : (share * 100).toFixed(1)}%)` : "0",
  ]);
  return (
    <li className="panel flex flex-col gap-3 p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="truncate font-semibold" title={c.source_name}>
            {c.source_name}
          </h3>
          <p className="truncate text-sm text-muted">
            <code className="font-mono">{c.column_name}</code>, {TYPE[c.data_type]}
            {c.unit ? ` (${c.unit})` : ""}
          </p>
        </div>
        <Badge tone={c.semantic_role === "MEASURE" ? "brand" : "neutral"}>{ROLE[c.semantic_role]}</Badge>
      </div>
      {c.histogram.length > 0 ? <MiniHistogram column={c} /> : <TopValues column={c} rows={rows} />}
      <dl className="mt-auto grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
        {stats.map(([name, value]) => (
          <div key={name} className="flex min-w-0 justify-between gap-2">
            <dt className="text-muted">{name}</dt>
            <dd className="truncate tabular" title={value}>
              {value}
            </dd>
          </div>
        ))}
      </dl>
      {c.description && <p className="text-sm">{c.description}</p>}
      {dataset.is_owner && (
        <button
          type="button"
          onClick={() => setEditing(true)}
          className="flex min-h-9 items-center gap-1.5 self-start text-sm text-brand hover:underline"
        >
          <Pencil size={13} aria-hidden /> {c.description ? "Edit" : "Describe"}
          <span className="sr-only"> {c.source_name}</span>
        </button>
      )}
      {editing && <ColumnDialog datasetId={dataset.id} column={c} onClose={() => setEditing(false)} />}
    </li>
  );
}

function MiniHistogram({ column: c }: { column: ColumnProfile }) {
  const peak = Math.max(...c.histogram.map((b) => b.count));
  const edge = (v: string | number) => (typeof v === "number" ? formatCompact(v) : v);
  return (
    <div role="img" aria-label={`Distribution of ${c.source_name}`} className="flex h-14 items-end gap-px">
      {c.histogram.map((b, i) => (
        <div
          key={i}
          title={`${edge(b.from)} to ${edge(b.to)}: ${plural(b.count, "row")}`}
          className="flex h-full flex-1 items-end hover:bg-wash"
        >
          <div
            className="w-full rounded-t-[2px] bg-brand/75"
            style={{ height: b.count ? `${Math.max(3, (b.count / peak) * 100)}%` : 0 }}
          />
        </div>
      ))}
    </div>
  );
}

function TopValues({ column: c, rows }: { column: ColumnProfile; rows: number }) {
  const top = c.top_values.slice(0, 4);
  if (!top.length) return <p className="text-sm text-muted">No values</p>;
  const peak = top[0]!.count;
  return (
    <ul className="space-y-1 text-sm" aria-label={`Most frequent values of ${c.source_name}`}>
      {top.map((t, i) => {
        const share = t.count / Math.max(1, rows);
        return (
          <li
            key={i}
            className="relative flex justify-between gap-2 px-1.5 py-0.5"
            title={`${String(t.value)}: ${plural(t.count, "row")}`}
          >
            <span
              aria-hidden
              className="absolute inset-y-0 left-0 rounded-[2px] bg-brand-soft"
              style={{ width: `${(t.count / peak) * 100}%` }}
            />
            <span className="relative truncate">{formatCell(t.value, c.data_type)}</span>
            <span className="relative tabular text-muted">{(share * 100).toFixed(share < 0.01 ? 2 : 0)}%</span>
          </li>
        );
      })}
    </ul>
  );
}

function ColumnDialog({
  datasetId,
  column,
  onClose,
}: {
  datasetId: number;
  column: ColumnProfile;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({ description: column.description ?? "", semantic_role: column.semantic_role });
  const save = useMutation({
    mutationFn: () => api.patch(`/datasets/${datasetId}/columns/${column.id}`, form),
    onSuccess: () => {
      toast("Column saved");
      void client.invalidateQueries({ queryKey: ["schema", datasetId] });
      onClose();
    },
  });
  const allowed = (role: SemanticRole) =>
    role === "MEASURE" ? isNumeric(column.data_type) : role === "TIME" ? column.data_type.startsWith("DATE") : true;
  return (
    <Modal title={column.source_name} onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <ErrorBanner error={save.error} />
        <Field label="Description" hint="The AI model reads this, for example “net of returns, in euros”.">
          {(id) => (
            <textarea
              id={id}
              className="input min-h-20"
              maxLength={500}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
          )}
        </Field>
        <Field label="Role" hint="Measures are summed and checked for anomalies; dimensions group them.">
          {(id) => (
            <select
              id={id}
              className="input"
              value={form.semantic_role}
              onChange={(e) => setForm({ ...form, semantic_role: e.target.value as SemanticRole })}
            >
              {(Object.keys(ROLE) as SemanticRole[]).filter(allowed).map((r) => (
                <option key={r} value={r}>
                  {ROLE[r]}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Button type="submit" variant="primary" busy={save.isPending}>
          Save column
        </Button>
      </form>
    </Modal>
  );
}

function DetailsDialog({ dataset, onClose }: { dataset: DatasetDetail; onClose: () => void }) {
  const client = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({
    name: dataset.name,
    description: dataset.description ?? "",
    visibility: dataset.visibility,
  });
  const save = useMutation({
    mutationFn: () => api.patch<DatasetDetail>(`/datasets/${dataset.id}`, form),
    onSuccess: (d) => {
      client.setQueryData(["dataset", dataset.id], d);
      void client.invalidateQueries({ queryKey: ["datasets"] });
      toast("Dataset saved");
      onClose();
    },
  });
  return (
    <Modal title="Details and sharing" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <ErrorBanner error={save.error} />
        <Field label="Name">
          {(id) => (
            <input
              id={id}
              className="input"
              required
              maxLength={120}
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          )}
        </Field>
        <Field label="Description">
          {(id) => (
            <textarea
              id={id}
              className="input min-h-20"
              maxLength={500}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
          )}
        </Field>
        <Field
          label="Who can use it"
          hint="Others can ask questions and scan for anomalies, but not change or delete it."
        >
          {(id) => (
            <select
              id={id}
              className="input"
              value={form.visibility}
              onChange={(e) => setForm({ ...form, visibility: e.target.value as "PRIVATE" | "ALL" })}
            >
              <option value="PRIVATE">Only me</option>
              <option value="ALL">Everyone with an account</option>
            </select>
          )}
        </Field>
        <Button type="submit" variant="primary" busy={save.isPending}>
          Save dataset
        </Button>
      </form>
    </Modal>
  );
}

function Browser({ datasetId, table }: { datasetId: number; table: SchemaTable }) {
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState<Sort>({ column: "_row_id", direction: "asc" });
  const first = table.columns.find((c) => c.data_type === "TEXT") ?? table.columns[0];
  const [draft, setDraft] = useState({ column: first?.column_name ?? "", value: "" });
  const [filter, setFilter] = useState(draft);
  const params = new URLSearchParams({
    page: String(page),
    page_size: "100",
    sort: sort.column,
    direction: sort.direction,
  });
  if (filter.value) {
    params.set("filter_column", filter.column);
    params.set("filter_value", filter.value);
  }
  const query = useQuery({
    queryKey: ["rows", datasetId, table.id, params.toString()],
    queryFn: () => api.get<RowsPage>(`/datasets/${datasetId}/tables/${table.id}/rows?${params}`),
    placeholderData: (previous) => previous,
  });
  return (
    <section aria-labelledby="browser-title">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <h2 id="browser-title" className="text-lg font-semibold">
          Data
        </h2>
        <form
          role="search"
          className="flex w-full gap-2 sm:w-auto"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            setPage(1);
            setFilter(draft);
          }}
        >
          <select
            aria-label="Column to filter"
            className="input min-w-0 flex-1 sm:w-44"
            value={draft.column}
            onChange={(e) => setDraft({ ...draft, column: e.target.value })}
          >
            {table.columns.map((c) => (
              <option key={c.id} value={c.column_name}>
                {c.source_name}
              </option>
            ))}
          </select>
          <input
            aria-label="Text to find"
            type="search"
            placeholder="contains"
            className="input min-w-0 flex-1 sm:w-44"
            value={draft.value}
            onChange={(e) => setDraft({ ...draft, value: e.target.value })}
          />
          <IconButton type="submit" label="Filter rows" className="border border-[#b4c0ba] bg-white">
            <Search size={16} />
          </IconButton>
        </form>
      </div>
      <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />
      {query.data && (
        <>
          <DataGrid
            caption={`Rows of ${table.source_name}`}
            columns={query.data.columns}
            rows={query.data.rows}
            sort={sort}
            onSort={(column) => {
              setPage(1);
              setSort({
                column,
                direction: sort.column === column && sort.direction === "asc" ? "desc" : "asc",
              });
            }}
          />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-muted">
              {plural(query.data.total, "row")}
              {filter.value && ` with “${filter.value}”`}. Source row is the row number in your file.
            </p>
            <Pager page={page} pages={Math.ceil(query.data.total / query.data.page_size)} onPage={setPage} />
          </div>
        </>
      )}
    </section>
  );
}

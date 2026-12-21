import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { Ban, CircleHelp, Download } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { api, BASE } from "../api/client";
import { formatInt, formatWhen, plural } from "../lib/format";
import { compareCells } from "../lib/sort";
import type { Question, RowsPage } from "../types";
import { AnswerActions } from "./AnswerActions";
import { ChartPanel } from "./ChartPanel";
import { DataGrid, Pager, type Sort } from "./DataGrid";
import { SqlBlock } from "./SqlBlock";
import { Button, cx, ErrorBanner, linkButton } from "./ui";

const STEPS: [label: string, stages: string[]][] = [
  ["Writing SQL", ["GENERATING_SQL", "REPAIRING_SQL"]],
  ["Running the query", ["EXECUTING"]],
  ["Summarising", ["SUMMARISING"]],
];
const SCAN_STEPS: typeof STEPS = [
  ["Choosing what to check", ["PLANNING_SCAN"]],
  ["Scanning for anomalies", ["SCANNING"]],
];

function StageIndicator({ question }: { question: Question }) {
  const [seconds, setSeconds] = useState(0);
  const cancel = useMutation({ mutationFn: () => api.post(`/questions/${question.question_id}/cancel`) });
  useEffect(() => {
    const started = Math.min(Date.parse(question.created_at) || Date.now(), Date.now());
    const tick = () => setSeconds(Math.round((Date.now() - started) / 1000));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [question.created_at]);
  const steps = SCAN_STEPS.some(([, stages]) => stages.includes(question.stage ?? "")) ? SCAN_STEPS : STEPS;
  const at = steps.findIndex(([, stages]) => stages.includes(question.stage ?? "GENERATING_SQL"));
  const label = question.stage === "REPAIRING_SQL" ? "Correcting the SQL" : steps[Math.max(at, 0)]![0];
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <div className="flex gap-1.5" aria-hidden>
        {steps.map(([name], i) => (
          <span
            key={name}
            className={cx(
              "h-1.5 w-8 rounded-full",
              i < at ? "bg-brand" : i === at ? "animate-pulse bg-brand" : "bg-line",
            )}
          />
        ))}
      </div>
      <p role="status" className="text-muted">
        {label}…
      </p>
      <span className="text-sm text-muted tabular" aria-hidden>
        {seconds} s
      </span>
      <Button size="sm" className="ml-auto" busy={cancel.isPending || cancel.isSuccess} onClick={() => cancel.mutate()}>
        Cancel
      </Button>
      {seconds >= 45 && question.stage !== "SUMMARISING" && (
        <p className="w-full text-sm text-muted">
          The model runs on this computer. The first question after a pause takes longer, because the model has to load.
        </p>
      )}
      <ErrorBanner error={cancel.error} />
    </div>
  );
}

/** Rows arrive with the answer. Further pages, and sorting a partly loaded result, come from the server. */
export function ResultTable({ question }: { question: Question }) {
  const [sort, setSort] = useState<Sort | null>(null);
  const [page, setPage] = useState(1);
  const total = question.row_count ?? question.rows.length;
  const size = Math.max(question.rows.length, 1);
  const complete = question.rows.length >= total;
  const remote = !complete && (page > 1 || sort !== null);
  const pageSize = Math.min(size, 500);
  const query = useQuery({
    queryKey: ["result", question.question_id, question.sql, page, pageSize, sort],
    queryFn: () =>
      api.get<RowsPage>(
        `/questions/${question.question_id}/rows?` +
          new URLSearchParams({
            page: String(page),
            page_size: String(pageSize),
            ...(sort ? { sort: sort.column, direction: sort.direction } : {}),
          }).toString(),
      ),
    enabled: remote,
    placeholderData: keepPreviousData,
  });
  const rows = useMemo(() => {
    if (remote) return query.data?.rows ?? question.rows;
    if (!sort) return question.rows;
    const i = question.columns.findIndex((c) => c.name === sort.column);
    const sign = sort.direction === "asc" ? 1 : -1;
    return [...question.rows].sort((a, b) => compareCells(a[i]!, b[i]!, question.columns[i]!.type, sign));
  }, [remote, query.data, question.rows, question.columns, sort]);

  if (question.rows_missing)
    return <ErrorBanner error="The stored result is missing. Ask the question again to rebuild it." />;
  if (total === 0)
    return <p className="rounded-[0.45rem] bg-wash px-4 py-3">The query ran, but no rows match the question.</p>;
  const onSort = (column: string) => {
    setPage(1);
    setSort((old) =>
      old?.column !== column
        ? { column, direction: "asc" }
        : old.direction === "asc"
          ? { column, direction: "desc" }
          : null,
    );
  };
  return (
    <div className="space-y-2">
      <DataGrid caption="Result" columns={question.columns} rows={rows} sort={sort} onSort={onSort} maxHeight={400} />
      <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted">
        <span>
          {question.truncated
            ? `The result was cut off. Showing the first ${formatInt(total)} rows.`
            : complete
              ? plural(total, "row")
              : `Showing ${formatInt(rows.length)} of ${formatInt(total)} rows`}
        </span>
        {!complete && <Pager page={page} pages={Math.ceil(total / pageSize)} onPage={setPage} />}
      </div>
    </div>
  );
}

function seconds(ms: number | undefined): string | null {
  return ms === undefined ? null : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

function StatusLine({ question: q }: { question: Question }) {
  const parts = [
    formatWhen(q.created_at),
    seconds(q.timings.total_ms) &&
      `${{ CANCELLED: "cancelled after", FAILED: "stopped after" }[q.status as string] ?? "answered in"} ${seconds(q.timings.total_ms)}`,
    !q.sql_edited && q.sql && q.model_name && `SQL by ${q.model_name}`,
  ].filter(Boolean);
  return <p className="text-sm text-muted">{parts.join(", ")}</p>;
}

export function AnswerCard({
  question: q,
  busy,
  onAnswer,
}: {
  question: Question;
  busy: boolean;
  onAnswer: (option: string) => void;
}) {
  const hasResult = q.columns.length > 0 && (q.status === "ANSWERED" || q.stage === "SUMMARISING");
  return (
    <article id={`q-${q.question_id}`} aria-label={q.text} className="panel scroll-mt-20 space-y-4 p-4 md:p-5">
      <h2 className="text-lg leading-snug font-semibold break-words">{q.text}</h2>

      {q.status === "RUNNING" && <StageIndicator question={q} />}

      {q.status === "NEEDS_CLARIFICATION" && (
        <div className="space-y-3">
          <p className="flex gap-2">
            <CircleHelp size={20} className="mt-0.5 shrink-0 text-brand" aria-hidden /> {q.clarification_question}
          </p>
          {q.options.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {q.options.map((option) => (
                <Button
                  key={option}
                  disabled={busy}
                  onClick={() => onAnswer(option)}
                  className="max-w-full !whitespace-normal"
                >
                  {option}
                </Button>
              ))}
            </div>
          )}
          <p className="text-sm text-muted">Choose an option, or type your own answer below.</p>
        </div>
      )}

      {q.status === "REFUSED" && (
        <p className="flex gap-2">
          <Ban size={20} className="mt-0.5 shrink-0 text-muted" aria-hidden /> {q.refusal_reason}
        </p>
      )}
      {q.status === "FAILED" && <ErrorBanner error={q.error?.message ?? "The question could not be answered."} />}
      {q.status === "CANCELLED" && <p className="text-muted">You cancelled this question.</p>}

      {hasResult && (
        <>
          {q.answer_text && (
            <section aria-label="Summary">
              <h3 className="text-sm font-medium text-muted">Summary</h3>
              <p className="max-w-prose whitespace-pre-line">{q.answer_text}</p>
            </section>
          )}
          <ChartPanel question={q} />
          {!(q.chart?.type === "kpi" && q.columns.length === 1) && (
            <ResultTable key={`${q.sql}:${q.row_count}`} question={q} />
          )}
          {q.assumptions.length > 0 && (
            <section>
              <h3 className="text-sm font-medium text-muted">Assumptions</h3>
              <ul className="list-disc pl-5">
                {q.assumptions.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}

      <SqlBlock question={q} />
      {q.status !== "RUNNING" && (
        <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
          <StatusLine question={q} />
          {q.anomaly_run_id !== null && (q.row_count ?? 0) > 0 && (
            <Link className={linkButton()} to={`/datasets/${q.dataset_id}/anomalies?run=${q.anomaly_run_id}`}>
              Review these findings
            </Link>
          )}
          <div className="flex flex-wrap items-center gap-2">
            {q.status === "ANSWERED" && <AnswerActions question={q} />}
            {q.status === "ANSWERED" && !q.rows_missing && (
              <a className={linkButton()} href={`${BASE}/questions/${q.question_id}/export.csv`} download>
                <Download size={16} aria-hidden /> CSV
              </a>
            )}
          </div>
        </footer>
      )}
    </article>
  );
}

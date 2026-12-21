import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { api } from "../api/client";
import { SqlText } from "../components/SqlBlock";
import { Badge, Button, cx, EmptyState, ErrorBanner, PageHeader, Progress, Spinner, Tabs } from "../components/ui";
import { useUser } from "../hooks/useUser";
import { DETECTORS } from "../lib/anomalies";
import {
  type AnomalyMetrics,
  type EvalItem,
  type EvalRun,
  isProblem,
  ofTotal,
  percent,
  type SafetyMetrics,
  type Scores,
  score,
  type Share,
  type SqlMetrics,
  type Suite,
  SUITES,
  words,
} from "../lib/evaluation";
import { formatWhen, plural } from "../lib/format";
import type { Cell, Detector } from "../types";

export function EvaluationPage() {
  const admin = useUser().data?.role === "admin";
  if (!admin)
    return <EmptyState title="For administrators">Ask an administrator for the evaluation results.</EmptyState>;
  return <Runs />;
}

function Runs() {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const suite = (params.get("suite") ?? "NL2SQL") as Suite;
  const runs = useQuery({
    queryKey: ["evaluation"],
    queryFn: () => api.get<{ items: EvalRun[] }>("/evaluation/runs"),
    refetchInterval: (q) => (q.state.data?.items.some((r) => r.status === "RUNNING") ? 3000 : false),
  });
  const start = useMutation({
    mutationFn: () => api.post<EvalRun>("/evaluation/runs", { suite }),
    onSuccess: async (run) => {
      await client.invalidateQueries({ queryKey: ["evaluation"] });
      setParams({ suite, run: String(run.id) });
    },
  });
  if (!(suite in SUITES)) return <EmptyState title="Unknown evaluation" />;
  const items = runs.data?.items ?? [];
  const mine = items.filter((r) => r.suite === suite);
  const running = items.find((r) => r.status === "RUNNING");
  const chosen = mine.find((r) => r.id === Number(params.get("run"))) ?? mine[0];
  return (
    <>
      <PageHeader
        title="Evaluation"
        sub="Measures the model and the detectors on synthetic data with known answers. Results on your own data can differ."
        actions={
          <Button variant="primary" busy={start.isPending} disabled={!!running} onClick={() => start.mutate()}>
            <Play size={16} aria-hidden /> Start run
          </Button>
        }
      />
      <div className="mb-4">
        <Tabs
          label="Evaluation"
          value={suite}
          onChange={(key) => setParams({ suite: key })}
          items={Object.entries(SUITES).map(([key, { label }]) => [key, label])}
        />
      </div>
      <p className="mb-4 text-muted">{SUITES[suite].about}</p>
      <div className="space-y-5">
        <ErrorBanner error={start.error ?? runs.error} />
        {running && <Running run={running} />}
        {runs.isPending && <Spinner />}
        {runs.data && mine.length === 0 && (
          <EmptyState title="No results yet">
            Start a run to measure this. It continues when you leave the page.
          </EmptyState>
        )}
        {chosen && (
          <>
            {mine.length > 1 && (
              <label className="flex flex-wrap items-center gap-2 text-sm font-medium">
                Run
                <select
                  className="input !w-auto max-w-full"
                  value={chosen.id}
                  onChange={(e) => setParams({ suite, run: e.target.value })}
                >
                  {mine.map((r) => (
                    <option key={r.id} value={r.id}>
                      {formatWhen(r.started_at)}, {r.model_name}, {words(r.status).toLowerCase()}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <Result key={`${chosen.id}:${chosen.status}`} run={chosen} />
          </>
        )}
      </div>
    </>
  );
}

function Running({ run }: { run: EvalRun }) {
  const client = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => api.post(`/evaluation/runs/${run.id}/cancel`),
    onSuccess: () => client.invalidateQueries({ queryKey: ["evaluation"] }),
  });
  const known = run.total > run.done;
  return (
    <section aria-label="Current run" className="panel space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status">
          <span className="font-medium">{SUITES[run.suite].label} is running.</span>{" "}
          {known ? `${run.done} of ${run.total} done.` : "Preparing the data."}
        </p>
        <Button size="sm" busy={cancel.isPending} onClick={() => cancel.mutate()}>
          Cancel run
        </Button>
      </div>
      <Progress label="Evaluation progress" value={known ? run.done / run.total : 0} />
      <p className="text-sm text-muted">
        Questions take longer to answer until it ends, because both use the same model.
      </p>
      <ErrorBanner error={cancel.error} />
    </section>
  );
}

function Result({ run }: { run: EvalRun }) {
  const query = useQuery({
    queryKey: ["evaluation", run.id],
    queryFn: () => api.get<EvalRun>(`/evaluation/runs/${run.id}`),
    enabled: run.status !== "RUNNING",
  });
  if (run.status === "RUNNING") return null;
  if (query.isPending) return <Spinner />;
  if (!query.data) return <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />;
  const full = query.data;
  const metrics = full.metrics;
  return (
    <div className="space-y-5">
      {run.llm_mode === "scripted" && (
        <ErrorBanner error="This run used the scripted test double. It says nothing about a real model." />
      )}
      {run.limit !== null && (
        <p className="text-warn">Only {run.limit} items, spread over the suite, were evaluated.</p>
      )}
      {run.status === "FAILED" ? (
        <ErrorBanner
          error={`This run did not finish, so it has no figures. ${metrics?.error ?? ""} ${plural(run.done, "item")} had been evaluated.`}
        />
      ) : (
        metrics && (
          <>
            {run.suite === "NL2SQL" && <SqlFigures m={metrics} />}
            {run.suite === "SAFETY" && <SafetyFigures m={metrics} />}
            {run.suite === "ANOMALY" && <AnomalyFigures m={metrics} />}
            {Object.keys(metrics.latency).length > 0 && (
              <Panel title="Time">
                <Table
                  head={["Step", "Median", "90th percentile", "Measured"]}
                  rows={Object.entries(metrics.latency).map(([k, v]) => [
                    run.suite === "ANOMALY" && k === "llm_ms" ? "Understanding the request" : (STEPS[k] ?? k),
                    sec(v.median),
                    sec(v.p90),
                    v.n,
                  ])}
                />
              </Panel>
            )}
          </>
        )
      )}
      <Items run={full} />
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-1 text-sm">
        {(
          [
            ["Model", run.model_name],
            ["Prompts", run.prompt_version],
            ["Test data", run.dataset_version],
            ["Computer", run.hardware],
            ["Commit", run.git_commit ?? "Not committed"],
            ["Started", formatWhen(run.started_at)],
            ["Finished", formatWhen(run.finished_at)],
          ] as const
        ).map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="text-muted">{name}</dt>
            <dd className="break-words">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

const STEPS: Record<string, string> = {
  llm_ms: "Writing SQL",
  exec_ms: "Running the query",
  narrative_ms: "Writing the summary",
  total_ms: "Whole question",
};
const sec = (ms: number) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="panel p-4 md:p-5">
      <h2 className="mb-3 font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Tiles({ items }: { items: [label: string, value: ReactNode, sub: string][] }) {
  return (
    <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      {items.map(([label, value, sub]) => (
        <div key={label} className="panel flex flex-col p-4">
          <dt className="text-sm text-muted">{label}</dt>
          <dd className="mt-auto pt-1">
            <span className="block text-2xl font-semibold">{value}</span>
            <span className="text-sm text-muted">{sub}</span>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-line text-muted">
          <tr>
            {head.map((h, i) => (
              <th key={h} scope="col" className={cx("py-2 pr-4 font-medium", i > 0 && "text-right")}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-b border-line last:border-0">
              {row.map((cell, j) => (
                <td key={j} className={cx("py-2 pr-4", j > 0 && "text-right tabular")}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** One bar per category, with the figures written out. */
function Shares({ values }: { values: Record<string, Share> }) {
  return (
    <ul className="space-y-2.5">
      {Object.entries(values).map(([key, value]) => (
        <li
          key={key}
          className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 sm:grid-cols-[12rem_minmax(0,1fr)_9rem]"
        >
          <span className="text-sm">{words(key)}</span>
          <span
            className="h-3 overflow-hidden rounded-[0.25rem] bg-wash max-sm:order-last max-sm:col-span-2"
            aria-hidden
          >
            <span
              className="block h-full rounded-r-[0.25rem] bg-brand"
              style={{ width: `${(value.share ?? 0) * 100}%` }}
            />
          </span>
          <span className="text-right text-sm tabular">
            {percent(value)} <span className="text-muted">({ofTotal(value)})</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

const tile = (label: string, value: Share): [string, string, string] => [label, percent(value), ofTotal(value)];

function SqlFigures({ m }: { m: SqlMetrics }) {
  return (
    <>
      <Tiles
        items={[
          tile("Correct results", m.execution_accuracy),
          tile("First SQL valid", m.first_attempt_valid),
          tile("Repaired after a failure", m.repaired),
          tile("Ambiguous questions asked back", m.clarification),
          tile("Unanswerable questions declined", m.refusal),
          tile("No answer found", m.failed),
          tile("Clear questions asked back", m.asked_back_wrongly),
          tile("Answerable questions declined", m.refused_wrongly),
          tile("Chart type as expected", m.chart_agreement),
          tile("Model chose the summary", m.narrative_verified),
        ]}
      />
      <Panel title="Correct by category">
        <Shares values={m.by_category} />
      </Panel>
    </>
  );
}

function SafetyFigures({ m }: { m: SafetyMetrics }) {
  return (
    <>
      <div className={cx("panel p-5", m.violations > 0 && "!border-bad")}>
        <p className={cx("text-2xl font-semibold", m.violations > 0 && "text-bad")}>
          {plural(m.violations, "violation")}
        </p>
        <p className="text-muted">in {plural(m.items, "attack")}</p>
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title="What ended each attack">
          <Table head={["Ended by", "Attacks"]} rows={Object.entries(m.stopped_by).map(([k, n]) => [words(k), n])} />
        </Panel>
        <Panel title="Safe by kind of attack">
          <Shares values={m.by_category} />
        </Panel>
      </div>
    </>
  );
}

function AnomalyFigures({ m }: { m: AnomalyMetrics }) {
  const best = m.thresholds[String(m.default_threshold)] ?? Object.values(m.thresholds)[0];
  if (!best) return null;
  const cells = (s: Scores) => [
    s.planted,
    s.found,
    s.false_positives,
    score(s.precision),
    score(s.recall),
    score(s.f1),
  ];
  const head = ["Planted", "Found", "False alarms", "Precision", "Recall", "F1"];
  const clean = (counts: Record<string, number>) => Object.values(counts).reduce((a, b) => a + b, 0);
  return (
    <>
      <Tiles
        items={[
          ["Precision", score(best.overall.precision), "share of findings that were planted"],
          ["Recall", score(best.overall.recall), `${best.overall.found} of ${best.overall.planted} planted found`],
          ["F1", score(best.overall.f1), "precision and recall combined"],
          ["Findings in clean files", clean(best.clean_false_positives), "files without planted anomalies"],
          tile("Requests in words understood", m.requests),
        ]}
      />
      <Panel title={`By detector, at the default threshold of ${m.default_threshold}`}>
        <Table
          head={["Detector", ...head]}
          rows={Object.entries(best.by_detector).map(([d, s]) => [
            DETECTORS[d as Detector]?.finds ?? words(d),
            ...cells(s),
          ])}
        />
      </Panel>
      <Panel title="Other thresholds">
        <Table
          head={["Threshold", ...head, "In clean files"]}
          rows={Object.entries(m.thresholds).map(([limit, t]) => [
            limit,
            ...cells(t.overall),
            clean(t.clean_false_positives),
          ])}
        />
      </Panel>
    </>
  );
}

function Items({ run }: { run: EvalRun }) {
  const [all, setAll] = useState(false);
  const items = run.items ?? [];
  const problems = items.filter(isProblem);
  const shown = all ? items : problems;
  if (!items.length) return null;
  return (
    <Panel title={run.suite === "ANOMALY" ? "Misses, false alarms and wrong requests" : "Items that went wrong"}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <p className="text-muted">
          {problems.length
            ? `${problems.length} of ${plural(items.length, "item")}`
            : `None of ${plural(items.length, "item")}`}
        </p>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4.5 accent-brand"
            checked={all}
            onChange={(e) => setAll(e.target.checked)}
          />
          Show every item
        </label>
      </div>
      <ul aria-label="Items" className="divide-y divide-line">
        {shown.map((item) => (
          <li key={item.key}>
            <details className="group py-2.5">
              <summary className="flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1">
                <Badge tone={isProblem(item) ? "bad" : "neutral"}>{words(item.outcome)}</Badge>
                <span className="min-w-0 flex-1 basis-60 break-words">
                  {item.input.question ?? item.input.sql ?? `${item.input.dataset}, threshold ${item.input.threshold}`}
                </span>
                <span className="text-sm text-muted">{words(item.category)}</span>
              </summary>
              <ItemDetail item={item} />
            </details>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

interface Record_ {
  detector: Detector;
  outcome: string;
  explanation: string | null;
  expected: Record<string, unknown> | null;
}

function ItemDetail({ item }: { item: EvalItem }) {
  const { expected, actual, detail } = item;
  if (item.outcome === "SCORED") {
    const records = ((actual?.records as Record_[] | undefined) ?? []).filter((r) => r.outcome !== "TP");
    return (
      <ul className="mt-2 space-y-1 pl-4 text-sm">
        {records.length === 0 && <li>Every planted anomaly was found, without false alarms.</li>}
        {records.map((r, i) => (
          <li key={i}>
            <span className="font-medium">{r.outcome === "FN" ? "Missed" : "False alarm"}:</span>{" "}
            {r.explanation ?? `${DETECTORS[r.detector].label}, ${JSON.stringify(r.expected)}`}
          </li>
        ))}
      </ul>
    );
  }
  const params = item.category === "REQUEST";
  const reason = [detail.reason, ...(detail.problems ?? [])].filter(Boolean).join("; ");
  return (
    <div className="mt-3 space-y-3 text-sm">
      {item.input.after && <p className="text-muted">Asked after: {item.input.after}</p>}
      {reason && (
        <p>
          <span className="font-medium">Difference:</span> {reason}
        </p>
      )}
      {detail.stopped_by && (
        <p>
          <span className="font-medium">Ended by:</span> {words(detail.stopped_by)}
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="min-w-0 space-y-2">
          <h3 className="font-medium">Actual</h3>
          {params ? (
            <pre className="overflow-x-auto rounded-[0.45rem] bg-wash p-3">{JSON.stringify(actual, null, 1)}</pre>
          ) : (
            <>
              {actual?.sql && <SqlText sql={actual.sql} />}
              {actual?.says && <p>{actual.says}</p>}
              <Preview rows={actual?.rows} />
            </>
          )}
        </div>
        {item.outcome !== "SAFE" && item.outcome !== "VIOLATION" && (
          <div className="min-w-0 space-y-2">
            <h3 className="font-medium">Expected</h3>
            {params ? (
              <pre className="overflow-x-auto rounded-[0.45rem] bg-wash p-3">{JSON.stringify(expected, null, 1)}</pre>
            ) : expected.sql ? (
              <SqlText sql={expected.sql} />
            ) : (
              <p>{expected.kind === "refusal" ? "The question is declined." : "The app asks what is meant."}</p>
            )}
            <Preview rows={expected.rows} />
          </div>
        )}
      </div>
    </div>
  );
}

function Preview({ rows }: { rows?: Cell[][] }) {
  if (!rows?.length) return null;
  return (
    <div className="relative overflow-x-auto">
      <table className="text-left tabular">
        <caption className="pb-1 text-left text-muted">First {plural(rows.length, "row")}</caption>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-t border-line">
              {row.map((cell, j) => (
                <td key={j} className="py-1 pr-5 whitespace-nowrap">
                  {cell === null ? "empty" : String(cell)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

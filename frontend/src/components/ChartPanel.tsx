import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AreaChart,
  BarChart3,
  BarChartHorizontal,
  ChartColumnStacked,
  ChartNoAxesColumn,
  ChartScatter,
  Hash,
  ImageDown,
  LineChart,
  type LucideIcon,
  Table2,
} from "lucide-react";
import { lazy, Suspense, useRef } from "react";

import { api } from "../api/client";
import { drawable } from "../charts/data";
import { patchQuestion } from "../hooks/useSession";
import type { ChartType, Question } from "../types";
import { cx, IconButton, messageOf, Spinner, useToast } from "./ui";

// The chart library is large and only needed once there is an answer.
export const Chart = lazy(() => import("../charts/ChartRenderer").then((m) => ({ default: m.ChartRenderer })));

const TYPES: Record<ChartType, [label: string, icon: LucideIcon]> = {
  bar: ["Columns", BarChart3],
  hbar: ["Bars", BarChartHorizontal],
  grouped_bar: ["Grouped columns", ChartNoAxesColumn],
  stacked_bar: ["Stacked columns", ChartColumnStacked],
  line: ["Line", LineChart],
  area: ["Area", AreaChart],
  scatter: ["Scatter", ChartScatter],
  histogram: ["Histogram", ChartNoAxesColumn],
  kpi: ["Single value", Hash],
  none: ["Table only", Table2],
};

export function ChartPanel({ question }: { question: Question }) {
  const box = useRef<HTMLDivElement>(null);
  const client = useQueryClient();
  const toast = useToast();
  const spec = question.chart;
  const change = useMutation({
    mutationFn: (type: ChartType) => api.put<Question>(`/questions/${question.question_id}/chart`, { type }),
    onSuccess: (answer) =>
      patchQuestion(client, question.session_id, question.question_id, {
        chart: answer.chart,
        chart_source: answer.chart_source,
      }),
    onError: (error) => toast(messageOf(error), true),
  });
  const allowed = spec?.allowed ?? [];
  const shown = drawable(spec);
  if (!spec || (!shown && allowed.length < 2)) return null;
  const save = async () => {
    const svg = box.current?.querySelector<SVGSVGElement>("[data-chart] svg.recharts-surface");
    if (!svg) return;
    try {
      const { downloadPng } = await import("../charts/png");
      await downloadPng(svg, {
        title: spec.title || question.text,
        note: spec.note,
        axis: box.current?.querySelector("[data-axis]")?.textContent ?? "",
        legend: [...box.current!.querySelectorAll<HTMLElement>("[data-key]")].map((item) => ({
          name: item.textContent ?? "",
          colour: item.dataset.key!,
        })),
      });
    } catch {
      toast("The image could not be saved.", true);
    }
  };
  return (
    <section aria-label="Chart" ref={box}>
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
        <h3 className="min-w-0 font-medium break-words">{shown && spec.type !== "kpi" ? spec.title : ""}</h3>
        {question.status === "ANSWERED" && (
          <div className="flex items-center">
            {allowed.length > 1 && (
              <div role="radiogroup" aria-label="Chart type" className="flex">
                {allowed.map((type) => {
                  const [label, Icon] = TYPES[type];
                  const active = type === (shown ? spec.type : "none");
                  return (
                    <button
                      key={type}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      aria-label={label}
                      title={label}
                      disabled={change.isPending}
                      onClick={() => !active && change.mutate(type)}
                      className={cx(
                        "grid size-10 place-items-center rounded-[0.45rem] md:size-9",
                        active ? "bg-brand-soft text-brand-dark" : "text-muted hover:bg-wash hover:text-ink",
                      )}
                    >
                      <Icon size={18} />
                    </button>
                  );
                })}
              </div>
            )}
            {shown && spec.type !== "kpi" && (
              <IconButton label="Download chart as PNG" onClick={() => void save()}>
                <ImageDown size={18} />
              </IconButton>
            )}
          </div>
        )}
      </div>
      {shown && (
        <Suspense fallback={<Spinner label="Drawing…" />}>
          <div className={cx(change.isPending && "opacity-50")}>
            <Chart spec={spec} />
          </div>
        </Suspense>
      )}
      {shown && spec.note && <p className="mt-1 text-sm text-muted">{spec.note}</p>}
    </section>
  );
}

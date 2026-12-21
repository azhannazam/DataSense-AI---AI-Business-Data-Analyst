import { useEffect, useMemo, useRef, useState } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  LabelList,
  Line,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { ChartSpec } from "../types";
import { arrange, formatValue, formatX, lowest, type Drawing, type Point } from "./data";

const INK = "#16231f";
const MUTED = "#56655f";
const LINE = "#d9e0db";
const ANOMALY = "#e8a33d";
const TICK = { fill: MUTED, fontSize: 12 };

interface TipRow {
  name: string;
  value: string;
  colour: string;
}

function Tip({ heading, rows }: { heading: string; rows: TipRow[] }) {
  return (
    <div className="max-w-64 rounded-[0.45rem] border border-line bg-white px-3 py-2 text-sm shadow-md">
      <p className="mb-1 break-words text-muted">{heading}</p>
      {rows.map((r) => (
        <p key={r.name} className="flex items-center gap-2">
          <span className="h-0.5 w-3 shrink-0 rounded" style={{ background: r.colour }} aria-hidden />
          <span className="font-semibold tabular">{r.value}</span>
          <span className="truncate text-muted">{r.name}</span>
        </p>
      ))}
    </div>
  );
}

/** The width the chart really gets, so that labels are tilted only when they would collide. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  useEffect(() => {
    if (!ref.current) return;
    const watcher = new ResizeObserver(([entry]) => entry!.contentRect.width && setWidth(entry!.contentRect.width));
    watcher.observe(ref.current);
    return () => watcher.disconnect();
  }, []);
  return [ref, width] as const;
}

/** Names of the series and of the value axis. Ordinary page text above the plot, so it wraps instead of covering it. */
function Key({ series, title, square }: { series: Drawing["series"]; title: string; square: boolean }) {
  return (
    <div className="text-sm">
      {series.length > 1 && (
        <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 py-1">
          {series.map((s) => (
            <li key={s.key} data-key={s.colour} className="flex max-w-full items-center gap-1.5">
              <span
                className={square ? "size-3 shrink-0 rounded-[2px]" : "h-0.5 w-4 shrink-0 rounded"}
                style={{ background: s.colour }}
                aria-hidden
              />
              <span className="truncate">{s.name}</span>
            </li>
          ))}
        </ul>
      )}
      {title && (
        <p data-axis className="truncate text-xs text-muted">
          {title}
        </p>
      )}
    </div>
  );
}

const CHARACTER = 6.8; // average width at 12 px

/** Draws any chart spec. The result table next to it is the text alternative. */
export function ChartRenderer({ spec, height = 320 }: { spec: ChartSpec; height?: number }) {
  if (spec.type === "kpi") return <Kpi spec={spec} />;
  if (spec.type === "scatter") return <ScatterPlot spec={spec} height={height} />;
  return <Cartesian spec={spec} height={height} />;
}

function Kpi({ spec }: { spec: ChartSpec }) {
  const measure = spec.y![0]!;
  return (
    <div>
      <p className="text-5xl font-semibold tracking-tight break-words">
        {formatValue(Number(spec.value), measure.format)}
      </p>
      <p className="mt-1 text-muted">{[measure.title, spec.label].filter(Boolean).join(", ")}</p>
    </div>
  );
}

function Cartesian({ spec, height }: { spec: ChartSpec; height: number }) {
  const drawing = useMemo(() => withBand(arrange(spec), spec), [spec]);
  const { points, series } = drawing;
  const axis = spec.x!;
  const horizontal = spec.type === "hbar";
  const stacked = spec.type === "stacked_bar";
  const bars = ["bar", "hbar", "grouped_bar", "stacked_bar", "histogram"].includes(spec.type);
  const style = series[0]!.format;
  const tick = (v: number) => formatValue(v, style, true);
  const [box, width] = useWidth();
  const label = (v: string | number) => formatX(v, axis, true, horizontal && width > 600 ? 32 : 16);
  const longest = Math.max(...points.map((p) => label(p.x).length), 1) * CHARACTER;
  const labelled = bars && series.length === 1 && points.length <= 12 && spec.type !== "histogram";
  // On a phone, crowded columns keep a readable width and the chart scrolls inside its own box.
  const slots = points.length * (spec.type === "grouped_bar" ? Math.max(1, series.length * 0.6) : 1);
  const minWidth = bars && !horizontal ? Math.min(1400, slots * (labelled ? 46 : 24) + 80) : 0;
  const tilt = bars && !horizontal && longest + 6 > (Math.max(width, minWidth) - 92) / points.length;
  const axisHeight = (tilt ? Math.ceil(longest * 0.6) + 14 : 22) + 18; // the second part is the axis title
  const tall = horizontal ? Math.max(180, points.length * 30 + 50) : height;
  // Without this an axis for nothing but zeros runs up to 4.
  const highest = points.every((p) => series.every((s) => !p[s.key])) ? 1 : ("auto" as const);
  const yTitle = series.length === 1 ? series[0]!.name : spec.series ? spec.y![0]!.title : "";

  const category = {
    dataKey: "x",
    tickFormatter: label,
    tick: TICK,
    tickLine: false,
    axisLine: { stroke: "#b4c0ba" },
  } as const;
  const value = { tickFormatter: tick, tick: TICK, tickLine: false, axisLine: false } as const;
  const description = `${spec.title}. ${points.length} points. The values are in the table below.`;

  return (
    <div ref={box}>
      <Key series={series} title={horizontal ? "" : yTitle} square={bars || spec.type === "area"} />
      <div className="overflow-x-auto" role="img" aria-label={description}>
        <div style={{ minWidth }} data-chart>
          <ResponsiveContainer width="100%" height={tall}>
            <ComposedChart
              data={points}
              layout={horizontal ? "vertical" : "horizontal"}
              margin={{ top: 22, right: horizontal ? 64 : 20, bottom: 4, left: 8 }}
              stackOffset="sign"
              barCategoryGap="22%"
              barGap={2}
              accessibilityLayer
            >
              <CartesianGrid stroke={LINE} vertical={horizontal} horizontal={!horizontal} />
              {horizontal ? (
                <>
                  <XAxis type="number" {...value} domain={[(low: number) => Math.min(0, low), highest]} />
                  <YAxis type="category" {...category} width={Math.min(250, Math.ceil(longest) + 16)} interval={0} />
                </>
              ) : (
                <>
                  <XAxis
                    {...category}
                    height={axisHeight}
                    angle={tilt ? -35 : 0}
                    textAnchor={tilt ? "end" : "middle"}
                    interval={bars && points.length <= 31 ? 0 : "preserveStartEnd"}
                    minTickGap={bars ? 2 : 24}
                    label={{
                      value: axis.title,
                      position: "insideBottom",
                      offset: 0,
                      fill: MUTED,
                      fontSize: 12,
                    }}
                  />
                  <YAxis
                    {...value}
                    width={64}
                    domain={
                      bars || spec.type === "area"
                        ? [(low: number) => Math.min(0, low), highest]
                        : [spec.band ? "auto" : lowest(drawing), "auto"]
                    }
                  />
                </>
              )}
              <Tooltip
                cursor={bars ? { fill: "#eaf0ec" } : { stroke: "#8a9a94", strokeWidth: 1 }}
                isAnimationActive={false}
                content={({ active, payload }) => {
                  const point = active ? (payload?.[0]?.payload as Point | undefined) : undefined;
                  if (!point) return null;
                  const rows = series
                    .filter((s) => point[s.key] !== null && point[s.key] !== undefined)
                    .map((s) => ({
                      name: s.name,
                      colour: s.colour,
                      value: formatValue(Number(point[s.key]), s.format),
                    }));
                  if (Array.isArray(point.band))
                    rows.push({
                      name: "expected",
                      colour: "#b4c0ba",
                      value: range(point.band as unknown as number[], style),
                    });
                  return <Tip heading={formatX(point.x, axis)} rows={rows} />;
                }}
              />
              {spec.band && (
                <Area
                  dataKey="band"
                  name="Expected range"
                  stroke="none"
                  fill="#b4c0ba"
                  fillOpacity={0.35}
                  isAnimationActive={false}
                  legendType="none"
                />
              )}
              {series.map((s, i) =>
                bars ? (
                  <Bar
                    key={s.key}
                    dataKey={s.key}
                    name={s.name}
                    fill={s.colour}
                    stackId={stacked ? "all" : undefined}
                    stroke={stacked ? "#ffffff" : undefined}
                    strokeWidth={stacked ? 1 : 0}
                    maxBarSize={spec.type === "histogram" ? 60 : 24}
                    radius={stacked && i < series.length - 1 ? 0 : horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]}
                    isAnimationActive={false}
                  >
                    {spec.highlight &&
                      points.map((p) => (
                        <Cell key={p.x} fill={spec.highlight!.includes(String(p.x)) ? ANOMALY : s.colour} />
                      ))}
                    {labelled && (
                      <LabelList
                        dataKey={s.key}
                        position={horizontal ? "right" : "top"}
                        fill={INK}
                        fontSize={12}
                        formatter={(v: unknown) => (v === null || v === undefined ? "" : tick(Number(v)))}
                      />
                    )}
                  </Bar>
                ) : spec.type === "area" ? (
                  <Area
                    key={s.key}
                    dataKey={s.key}
                    name={s.name}
                    stroke={s.colour}
                    strokeWidth={2}
                    fill={s.colour}
                    fillOpacity={0.1}
                    isAnimationActive={false}
                  />
                ) : (
                  <Line
                    key={s.key}
                    dataKey={s.key}
                    name={s.name}
                    stroke={s.colour}
                    strokeWidth={2}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    dot={({ cx, cy, index }: { cx?: number; cy?: number; index?: number }) => {
                      // A value between two gaps has no line, so it always needs its dot.
                      const at = index ?? 0;
                      const alone = points[at - 1]?.[s.key] == null && points[at + 1]?.[s.key] == null;
                      return cy != null && (points.length <= 24 || alone) ? (
                        <circle key={at} cx={cx} cy={cy} r={4} fill={s.colour} stroke="#fff" strokeWidth={2} />
                      ) : (
                        <g key={at} />
                      );
                    }}
                    activeDot={{ r: 5, stroke: "#fff", strokeWidth: 2 }}
                    isAnimationActive={false}
                  />
                ),
              )}
              {spec.annotations?.map((a) => {
                const point = points.find((p) => String(p.x).startsWith(a.x));
                if (!point) return null;
                return (
                  <ReferenceDot
                    key={a.x}
                    x={point.x}
                    y={Number(point.s0)}
                    r={6}
                    fill={ANOMALY}
                    stroke={INK}
                    strokeWidth={1.5}
                    label={
                      a.label && spec.annotations!.length <= 4
                        ? { value: a.label, position: "top", fill: INK, fontSize: 12, fontWeight: 600 }
                        : undefined
                    }
                  />
                );
              })}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}

const range = (band: number[], style: Drawing["series"][0]["format"]) =>
  `${formatValue(band[0]!, style)} to ${formatValue(band[1]!, style)}`;

function withBand(drawing: Drawing, spec: ChartSpec): Drawing {
  if (!spec.band) return drawing;
  const expected = new Map(spec.band.map((b) => [b.x, [b.low, b.high]]));
  return {
    ...drawing,
    points: drawing.points.map((p) => ({ ...p, band: (expected.get(String(p.x)) ?? null) as unknown as null })),
  };
}

function ScatterPlot({ spec, height }: { spec: ChartSpec; height: number }) {
  const { points, series } = useMemo(() => arrange(spec), [spec]);
  const axis = spec.x!;
  const y = series[0]!;
  const flagged = spec.flagged?.map(([x, value]) => ({ x, s0: value, flagged: true }));
  const values = [...points, ...(flagged ?? [])].map((p) => Number(p.s0));
  const [least, most] = [Math.min(...values), Math.max(...values)];
  // A lower limit at the very bottom says nothing and would cover the axis.
  const limits = (["high", "low"] as const).filter((side) => {
    const limit = spec.range?.[side];
    return limit != null && (side === "high" || limit - least > 0.08 * (most - least));
  });
  return (
    <div
      role="img"
      aria-label={`${spec.title}. ${points.length} points. The values are in the table below.`}
      data-chart
    >
      <ResponsiveContainer width="100%" height={height}>
        <ScatterChart margin={{ top: 22, right: 20, bottom: 22, left: 8 }}>
          <CartesianGrid stroke={LINE} />
          <XAxis
            type="number"
            dataKey="x"
            domain={["auto", "auto"]}
            tickFormatter={(v: number) => formatX(v, axis, true)}
            tick={TICK}
            tickLine={false}
            axisLine={{ stroke: "#b4c0ba" }}
            label={{ value: axis.title, position: "insideBottom", offset: -14, fill: MUTED, fontSize: 12 }}
          />
          <YAxis
            type="number"
            dataKey="s0"
            domain={["auto", "auto"]}
            width={64}
            tickFormatter={(v: number) => formatValue(v, y.format, true)}
            tick={TICK}
            tickLine={false}
            axisLine={false}
            label={{ value: y.name, position: "top", offset: 10, fill: MUTED, fontSize: 12, textAnchor: "start" }}
          />
          <Tooltip
            isAnimationActive={false}
            cursor={{ stroke: "#8a9a94", strokeWidth: 1 }}
            content={({ active, payload }) => {
              const p = active ? (payload?.[0]?.payload as Point | undefined) : undefined;
              if (!p) return null;
              const heading = `${axis.title}: ${formatX(p.x, axis)}`;
              return (
                <Tip
                  heading={heading}
                  rows={[
                    {
                      name: y.name,
                      colour: "flagged" in p ? ANOMALY : y.colour,
                      value: formatValue(Number(p.s0), y.format),
                    },
                  ]}
                />
              );
            }}
          />
          <Scatter
            data={points}
            fill={y.colour}
            fillOpacity={points.length > 300 ? 0.35 : 0.7}
            isAnimationActive={false}
          />
          {limits.map((side) => (
            <ReferenceLine
              key={side}
              y={spec.range![side]!}
              stroke={MUTED}
              strokeDasharray="5 4"
              ifOverflow="extendDomain"
              label={{
                value: `Expected ${side === "high" ? "at most" : "at least"} ${formatValue(spec.range![side]!, y.format)}`,
                position: side === "high" ? "insideBottomRight" : "insideTopRight",
                fill: MUTED,
                fontSize: 12,
              }}
            />
          ))}
          {flagged && (
            <Scatter
              data={flagged}
              shape={(p: { cx?: number; cy?: number }) => (
                <circle data-flagged cx={p.cx} cy={p.cy} r={6} fill={ANOMALY} stroke={INK} strokeWidth={1.5} />
              )}
              isAnimationActive={false}
            />
          )}
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}

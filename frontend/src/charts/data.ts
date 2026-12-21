import { formatNumber } from "../lib/format";
import type { Cell, ChartAxis, ChartSpec, NumberStyle } from "../types";

/** Validated for colour-blind separation and contrast on white. Assigned in order, never cycled. Amber is
 *  absent on purpose: it marks anomalies. */
export const SERIES = ["#00805f", "#3b6fc4", "#c24d86", "#8a9a1f", "#6a55b5", "#1fa3b5", "#d0583f", "#a03aa0"];

export type Point = { x: string | number } & Record<string, string | number | null>;
export interface Drawing {
  points: Point[];
  /** Data key `s0`, `s1`… so that names from the data can never clash with keys. */
  series: { key: string; name: string; colour: string; format: NumberStyle }[];
}

const TYPES = new Set([
  "bar",
  "hbar",
  "grouped_bar",
  "stacked_bar",
  "line",
  "area",
  "scatter",
  "histogram",
  "kpi",
  "none",
]);

/** Type guard for specs read from the server: an unknown or incomplete spec is shown as a table only. */
export function drawable(spec: ChartSpec | null | undefined): spec is ChartSpec {
  if (!spec || !TYPES.has(spec.type) || spec.type === "none") return false;
  if (!spec.y?.length) return false;
  if (spec.type === "kpi") return spec.value !== undefined && spec.value !== null;
  const fields = [spec.x?.field, spec.series?.field, ...spec.y.map((m) => m.field)].filter((f) => f !== undefined);
  return !!spec.x && !!spec.data?.rows.length && fields.every((f) => spec.data!.columns.includes(f));
}

const number = (value: Cell): number | null => (value === null || value === "" ? null : Number(value));
const text = (value: Cell): string => (value === null ? "(empty)" : String(value));

/** Turns rows into one point per x value with one key per series. */
export function arrange(spec: ChartSpec): Drawing {
  const { columns, rows } = spec.data!;
  const at = (name: string) => columns.indexOf(name);
  const xi = at(spec.x!.field);
  const measures = spec.y!;
  const numericX = spec.x!.kind === "number";
  const xOf = (row: Cell[]) => (numericX ? (number(row[xi]!) ?? 0) : text(row[xi]!));
  const points = new Map<string | number, Point>();
  let series: Drawing["series"];
  if (spec.series) {
    const si = at(spec.series.field);
    const yi = at(measures[0]!.field);
    const names = [...new Set(rows.map((r) => text(r[si]!)))].sort();
    series = names.map((name, i) => ({ key: `s${i}`, name, colour: SERIES[i]!, format: measures[0]!.format }));
    for (const row of rows) {
      const x = xOf(row);
      const point = points.get(x) ?? ({ x } as Point);
      point[`s${names.indexOf(text(row[si]!))}`] = number(row[yi]!);
      points.set(x, point);
    }
  } else {
    series = measures.map((m, i) => ({ key: `s${i}`, name: m.title, colour: SERIES[i]!, format: m.format }));
    const list = rows.map((row) => {
      const point = { x: xOf(row) } as Point;
      measures.forEach((m, i) => (point[`s${i}`] = number(row[at(m.field)]!)));
      return point;
    });
    return { points: numericX ? list : order(list, spec, series), series }; // the backend guarantees unique x values
  }
  return { points: order([...points.values()], spec, series), series };
}

function order(points: Point[], spec: ChartSpec, series: Drawing["series"]): Point[] {
  const total = (p: Point) => series.reduce((sum, s) => sum + (Number(p[s.key]) || 0), 0);
  if (spec.sort === "y_desc") return points.sort((a, b) => total(b) - total(a));
  if (spec.sort === "y_asc") return points.sort((a, b) => total(a) - total(b));
  if (spec.sort !== "x_asc") return points;
  const calendar = spec.x!.order;
  if (calendar) return points.sort((a, b) => calendar.indexOf(String(a.x)) - calendar.indexOf(String(b.x)));
  return points.sort((a, b) => {
    const [x, y] = [Number(a.x), Number(b.x)];
    if (!Number.isNaN(x) && !Number.isNaN(y)) return x - y;
    return String(a.x) < String(b.x) ? -1 : 1;
  });
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Dates are read as written. Going through Date would shift them by the viewer's time zone. */
export function formatX(value: string | number, axis: ChartAxis, short = false, longest = 16): string {
  if (axis.kind === "number") return formatValue(Number(value), axis.format ?? "number:2", short);
  const clean = String(value);
  if (axis.kind !== "time") return short && clean.length > longest ? `${clean.slice(0, longest - 1)}…` : clean;
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}:\d{2}))?/.exec(clean);
  if (!match) return clean;
  const [, year, month, day, time] = match;
  const name = MONTHS[Number(month) - 1];
  if (axis.unit === "year") return year!;
  if (axis.unit === "quarter") return `Q${Math.ceil(Number(month) / 3)} ${year}`;
  if (axis.unit === "month") return `${name} ${year}`;
  const clock = time && time !== "00:00" ? ` ${time}` : "";
  return short ? `${Number(day)} ${name}${clock}` : `${Number(day)} ${name} ${year}${clock}`;
}

/** Start of a line chart's value axis: zero, unless the values sit so far from it that the changes would vanish. */
export function lowest({ points, series }: Drawing): number | "auto" {
  const values = points.flatMap((p) => series.map((s) => p[s.key])).filter((v) => v != null) as number[];
  const [least, most] = [Math.min(...values), Math.max(...values)];
  return least >= 0 && least <= 0.75 * most ? 0 : "auto";
}

const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const money = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** `short` is for axis ticks; tooltips and labels show the full number. */
export function formatValue(value: number, style: NumberStyle, short = false): string {
  if (style === "percent:1" || style === "percentvalue:1") {
    const percent = style === "percent:1" ? value * 100 : value;
    // Small ticks keep a decimal: 0.5%, 1%, 1.5% would otherwise read 1%, 1%, 2%.
    return short ? `${Number(percent.toFixed(Math.abs(percent) < 10 ? 1 : 0))}%` : `${percent.toFixed(1)}%`;
  }
  if (short) return Math.abs(value) >= 10_000 ? compact.format(value) : formatNumber(value);
  if (style === "number:0" || Number.isInteger(value)) return whole.format(value);
  return Math.abs(value) < 0.1 ? formatNumber(value) : money.format(value);
}

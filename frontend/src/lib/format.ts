export const formatInt = (n: number) => n.toLocaleString("en-US");

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}

export function formatWhen(iso: string | null): string {
  if (!iso) return "never";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export const plural = (n: number, one: string, many = `${one}s`) => `${formatInt(n)} ${n === 1 ? one : many}`;

const decimals = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const precise = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 3 });
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

/** At most two decimals, except for small fractions, which would otherwise all read 0. */
export function formatNumber(value: number): string {
  if (value !== 0 && Math.abs(value) < 0.1) return precise.format(value);
  return decimals.format(value);
}

export const formatCompact = (value: number) =>
  Math.abs(value) >= 10_000 ? compact.format(value) : formatNumber(value);

export const isNumeric = (type: string) => type === "INTEGER" || type === "DECIMAL";

/** Display text for a table cell. Decimals arrive as strings so that no precision is lost in transit. */
export function formatCell(value: string | number | boolean | null, type: string): string {
  if (value === null) return "";
  if (type === "BOOLEAN") return value === true ? "Yes" : value === false ? "No" : String(value);
  if (isNumeric(type)) {
    const number = Number(value);
    if (!Number.isFinite(number)) return String(value);
    return type === "DECIMAL" && Math.abs(number) >= 0.1
      ? number.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : formatNumber(number);
  }
  if (type === "DATE") return String(value).slice(0, 10);
  if (type === "DATETIME")
    return String(value)
      .replace("T", " ")
      .replace(/ 00:00:00$/, "");
  return String(value);
}

const WORDS =
  "select|from|where|group|by|order|having|limit|offset|with|as|join|left|right|inner|full|outer|cross|on|using|union|all|except|intersect|and|or|not|in|is|null|like|ilike|between|case|when|then|else|end|distinct|over|partition|rows|range|preceding|following|current|row|unbounded|interval|date|cast|filter|qualify|asc|desc|nulls|first|last|exists|true|false";
const TOKEN = new RegExp(
  `('(?:[^']|'')*')|("(?:[^"]|"")*")|(--[^\\n]*)|\\b(\\d+(?:\\.\\d+)?)\\b|\\b(${WORDS})\\b`,
  "gi",
);

export type SqlToken = { text: string; kind: "plain" | "string" | "name" | "comment" | "number" | "keyword" };

/** Splits SQL for highlighting. Joining the parts always gives back the original text. */
export function tokens(sql: string): SqlToken[] {
  const out: SqlToken[] = [];
  let end = 0;
  for (const m of sql.matchAll(TOKEN)) {
    if (m.index > end) out.push({ text: sql.slice(end, m.index), kind: "plain" });
    const kind = m[1] ? "string" : m[2] ? "name" : m[3] ? "comment" : m[4] ? "number" : "keyword";
    out.push({ text: m[0], kind });
    end = m.index + m[0].length;
  }
  if (end < sql.length) out.push({ text: sql.slice(end), kind: "plain" });
  return out;
}

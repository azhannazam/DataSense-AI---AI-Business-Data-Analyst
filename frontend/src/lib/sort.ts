import type { Cell } from "../types";
import { isNumeric } from "./format";

/** Orders two cells of one column. Empty cells stay last in both directions. */
export function compareCells(a: Cell, b: Cell, type: string, sign: 1 | -1): number {
  if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;
  if (isNumeric(type)) return sign * (Number(a) - Number(b));
  const [x, y] = [String(a), String(b)];
  return sign * (x < y ? -1 : x > y ? 1 : 0);
}

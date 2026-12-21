import { type ColumnDef, flexRender, getCoreRowModel, useReactTable } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, ArrowUp } from "lucide-react";
import { useMemo, useRef } from "react";

import { formatCell, isNumeric } from "../lib/format";
import type { Cell, GridColumn } from "../types";
import { cx } from "./ui";

export interface Sort {
  column: string;
  direction: "asc" | "desc";
}

/** Virtualised table that scrolls inside its own container, in both directions. */
export function DataGrid({
  columns,
  rows,
  sort,
  onSort,
  maxHeight = 420,
  caption,
}: {
  columns: GridColumn[];
  rows: Cell[][];
  sort?: Sort | null;
  onSort?: (column: string) => void;
  maxHeight?: number;
  caption: string;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const defs = useMemo<ColumnDef<Cell[]>[]>(
    () =>
      columns.map((c, i) => ({
        id: `${i}:${c.name}`,
        header: c.title ?? c.name,
        accessorFn: (row) => row[i],
        cell: (ctx) => formatCell(ctx.getValue() as Cell, c.type),
      })),
    [columns],
  );
  const table = useReactTable({ data: rows, columns: defs, getCoreRowModel: getCoreRowModel() });
  const model = table.getRowModel().rows;
  const virtual = useVirtualizer({
    count: model.length,
    getScrollElement: () => scroller.current,
    estimateSize: () => 37,
    overscan: 12,
    initialRect: { width: 800, height: maxHeight },
  });
  const items = virtual.getVirtualItems();
  const before = items[0]?.start ?? 0;
  const after = virtual.getTotalSize() - (items.at(-1)?.end ?? 0);

  return (
    <div
      ref={scroller}
      tabIndex={0}
      role="region"
      aria-label={caption}
      className="relative overflow-auto rounded-[0.45rem] border border-line"
      style={{ maxHeight }}
    >
      <table className="w-full border-separate border-spacing-0 text-left text-sm" aria-rowcount={rows.length + 1}>
        <thead>
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id}>
              {group.headers.map((header, i) => {
                const column = columns[i]!;
                const active = sort?.column === column.name;
                const right = isNumeric(column.type);
                const label = flexRender(header.column.columnDef.header, header.getContext());
                return (
                  <th
                    key={header.id}
                    scope="col"
                    aria-sort={active ? (sort.direction === "asc" ? "ascending" : "descending") : undefined}
                    className={cx(
                      "sticky top-0 z-10 border-b border-line bg-wash font-medium whitespace-nowrap",
                      right && "text-right",
                    )}
                  >
                    {onSort ? (
                      <button
                        type="button"
                        onClick={() => onSort(column.name)}
                        className={cx(
                          "flex w-full items-center gap-1 px-3 py-2 hover:text-brand",
                          right && "justify-end",
                        )}
                      >
                        {label}
                        {active &&
                          (sort.direction === "asc" ? (
                            <ArrowUp size={14} aria-hidden />
                          ) : (
                            <ArrowDown size={14} aria-hidden />
                          ))}
                      </button>
                    ) : (
                      <span className="block px-3 py-2">{label}</span>
                    )}
                  </th>
                );
              })}
            </tr>
          ))}
        </thead>
        <tbody>
          {before > 0 && (
            <tr aria-hidden>
              <td colSpan={columns.length} style={{ height: before }} />
            </tr>
          )}
          {items.map((item) => {
            const row = model[item.index]!;
            return (
              <tr key={row.id} aria-rowindex={item.index + 2} className="hover:bg-paper">
                {row.getVisibleCells().map((cell, i) => {
                  const empty = cell.getValue() === null;
                  const text = String(cell.getValue() ?? "");
                  return (
                    <td
                      key={cell.id}
                      title={text.length > 30 ? text : undefined}
                      className={cx(
                        "h-[37px] max-w-80 truncate border-b border-line/70 px-3",
                        isNumeric(columns[i]!.type) && "text-right tabular",
                      )}
                    >
                      {empty ? (
                        <span className="text-muted/70">empty</span>
                      ) : (
                        flexRender(cell.column.columnDef.cell, cell.getContext())
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
          {after > 0 && (
            <tr aria-hidden>
              <td colSpan={columns.length} style={{ height: after }} />
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (page: number) => void }) {
  if (pages <= 1) return null;
  const button =
    "min-h-10 rounded-[0.45rem] border border-[#b4c0ba] bg-white px-3 text-sm font-medium hover:bg-wash disabled:opacity-50";
  return (
    <div className="flex items-center gap-3">
      <button type="button" className={button} disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Previous
      </button>
      <span className="text-sm text-muted tabular">
        Page {page.toLocaleString()} of {pages.toLocaleString()}
      </span>
      <button type="button" className={button} disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Next
      </button>
    </div>
  );
}

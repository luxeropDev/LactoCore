"use client";

import { type ColumnDef, flexRender, getCoreRowModel, type RowSelectionState, useReactTable } from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import { cx } from "@/lib/format";
import { Empty, ErrorState, Skeleton } from "./States";
import { useI18n, t } from "@/i18n";

export type Col<T> = ColumnDef<T, unknown> & { meta?: { sortKey?: string; align?: "right" | "center"; width?: number | string; className?: string } };

export function DataTable<T>({
  columns,
  data,
  loading,
  error,
  retry,
  onRowClick,
  sort,
  onSort,
  dense,
  empty,
  selection,
  onSelectionChange,
  getRowId,
  footer,
  minWidth = 760,
}: {
  columns: Col<T>[];
  data: T[] | undefined;
  loading?: boolean;
  error?: { status?: number; message: string } | null;
  retry?: () => void;
  onRowClick?: (row: T) => void;
  sort?: { key: string; order: "asc" | "desc" };
  onSort?: (key: string) => void;
  dense?: boolean;
  empty?: React.ReactNode;
  selection?: RowSelectionState;
  onSelectionChange?: (s: RowSelectionState) => void;
  getRowId?: (row: T) => string;
  footer?: React.ReactNode;
  minWidth?: number;
}) {
  const { t } = useI18n();
  const table = useReactTable({
    data: data || [],
    columns,
    getCoreRowModel: getCoreRowModel(),
    manualSorting: true,
    manualPagination: true,
    enableRowSelection: !!onSelectionChange,
    state: { rowSelection: selection || {} },
    onRowSelectionChange: (u) => onSelectionChange?.(typeof u === "function" ? u(selection || {}) : u),
    getRowId: getRowId as never,
  });

  if (error) return <ErrorState error={error} retry={retry} />;
  const showSkeleton = loading && !data;
  return (
    <div>
      <div className="scroll-thin overflow-x-auto">
        <table className={cx("table", dense && "dense")} style={{ minWidth }}>
          <thead>
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => {
                  const meta = (h.column.columnDef as Col<T>).meta;
                  const sk = meta?.sortKey;
                  const active = sk && sort?.key === sk;
                  return (
                    <th key={h.id} style={{ width: meta?.width, textAlign: meta?.align }} className={meta?.className}>
                      {sk && onSort ? (
                        <button className={cx("inline-flex items-center gap-1 hover:text-ink", active && "text-ink")} onClick={() => onSort(sk)}>
                          {flexRender(h.column.columnDef.header, h.getContext())}
                          {active ? sort?.order === "asc" ? <ArrowUp size={12} /> : <ArrowDown size={12} /> : <ChevronsUpDown size={12} className="opacity-50" />}
                        </button>
                      ) : (
                        flexRender(h.column.columnDef.header, h.getContext())
                      )}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody className={cx(loading && data && "opacity-60 transition-opacity")}>
            {showSkeleton
              ? Array.from({ length: 8 }).map((_, i) => (
                  <tr key={i}>
                    {columns.map((_c, j) => (
                      <td key={j}>
                        <Skeleton className="h-3.5 w-[70%]" />
                      </td>
                    ))}
                  </tr>
                ))
              : table.getRowModel().rows.map((row) => (
                  <tr
                    key={row.id}
                    onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                    tabIndex={onRowClick ? 0 : undefined}
                    onKeyDown={
                      onRowClick
                        ? (e) => {
                            if ((e.key === "Enter" || e.key === " ") && e.target === e.currentTarget) {
                              e.preventDefault();
                              onRowClick(row.original);
                            }
                          }
                        : undefined
                    }
                    className={cx(onRowClick && "cursor-pointer focus-visible:bg-hover focus-visible:outline-none", row.getIsSelected() && "bg-accent-soft")}
                  >
                    {row.getVisibleCells().map((cell) => {
                      const meta = (cell.column.columnDef as Col<T>).meta;
                      return (
                        <td key={cell.id} style={{ textAlign: meta?.align }} className={meta?.className}>
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </td>
                      );
                    })}
                  </tr>
                ))}
          </tbody>
        </table>
      </div>
      {!showSkeleton && data && data.length === 0 && (empty || <Empty title={t("Нет записей")} text={t("Измените фильтры или период.")} />)}
      {footer}
    </div>
  );
}

export function selectColumn<T>(): Col<T> {
  return {
    id: "_select",
    meta: { width: 36 },
    header: ({ table }) => (
      <input
        type="checkbox"
        aria-label={t("Выбрать все")}
        className="size-3.5 accent-[var(--accent)]"
        checked={table.getIsAllRowsSelected()}
        onChange={table.getToggleAllRowsSelectedHandler()}
      />
    ),
    cell: ({ row }) => (
      <input
        type="checkbox"
        aria-label={t("Выбрать")}
        className="size-3.5 accent-[var(--accent)]"
        checked={row.getIsSelected()}
        onClick={(e) => e.stopPropagation()}
        onChange={row.getToggleSelectedHandler()}
      />
    ),
  };
}

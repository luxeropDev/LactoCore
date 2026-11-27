"use client";

import { Area, AreaChart, Bar, BarChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmtMonth, fmtNum } from "@/lib/format";

/** Validated categorical order (see dataviz validator): green, blue, amber. Red is reserved for critical status. */
export const SERIES = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)"];

type TipRow = { name: string; value: number | null; color?: string; unit?: string; digits?: number };
function TipBox({ title, rows }: { title: string; rows: TipRow[] }) {
  return (
    <div className="rounded-xl border border-line bg-surface px-3 py-2 text-[12px] shadow-md">
      <div className="mb-1 font-semibold text-ink">{title}</div>
      {rows.map((r) => (
        <div key={r.name} className="flex items-center gap-2 text-ink-2">
          {r.color && <span className="size-2 rounded-full" style={{ background: r.color }} />}
          <span>{r.name}</span>
          <span className="tnum ml-auto pl-3 font-medium text-ink">
            {fmtNum(r.value, r.digits ?? 0)}
            {r.unit ? ` ${r.unit}` : ""}
          </span>
        </div>
      ))}
    </div>
  );
}

/** Single-measure trend (one axis, one series). Straight segments between real measurements — no smoothing/interpolation. */
export function TrendChart({
  data,
  dataKey,
  label,
  unit,
  digits = 1,
  height = 220,
  color = "var(--chart-1)",
  reference,
  area = true,
  xKey = "month",
}: {
  data: Record<string, unknown>[];
  dataKey: string;
  label: string;
  unit?: string;
  digits?: number;
  height?: number;
  color?: string;
  reference?: { y: number; label: string };
  area?: boolean;
  xKey?: string;
}) {
  const id = `g-${dataKey}`;
  const Chart = area ? AreaChart : LineChart;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <Chart data={data} margin={{ top: 8, right: 8, left: -8, bottom: 0 }}>
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.16} />
            <stop offset="100%" stopColor={color} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
        <XAxis dataKey={xKey} tickFormatter={xKey === "month" ? fmtMonth : undefined} tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis tickLine={false} axisLine={false} width={44} domain={["auto", "auto"]} tickFormatter={(v) => fmtNum(v, 0)} />
        <Tooltip
          cursor={{ stroke: "var(--line-strong)", strokeWidth: 1 }}
          content={({ active, payload, label: l }) => {
            if (!active || !payload?.length) return null;
            const row = payload[0].payload as Record<string, number>;
            const rows: TipRow[] = [{ name: label, value: payload[0].value as number, color, unit, digits }];
            if (row.tests != null) rows.push({ name: "Контрольных доек", value: row.tests, digits: 0 });
            return <TipBox title={xKey === "month" ? fmtMonth(String(l)) : String(l)} rows={rows} />;
          }}
        />
        {reference && <ReferenceLine y={reference.y} stroke="var(--crit)" strokeDasharray="4 4" label={{ value: reference.label, position: "insideTopRight", fill: "var(--ink-3)", fontSize: 11 }} />}
        {area ? (
          <Area type="linear" dataKey={dataKey} stroke={color} strokeWidth={2} fill={`url(#${id})`} dot={data.length <= 24 ? { r: 2.5, fill: color, strokeWidth: 0 } : false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)" }} connectNulls={false} />
        ) : (
          <Line type="linear" dataKey={dataKey} stroke={color} strokeWidth={2} dot={data.length <= 24 ? { r: 2.5, fill: color, strokeWidth: 0 } : false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)" }} connectNulls={false} />
        )}
      </Chart>
    </ResponsiveContainer>
  );
}

/** Vertical bars, one or more series (stacked when `stacked`). */
export function Bars({
  data,
  xKey,
  series,
  height = 220,
  stacked,
  xFormat,
  unit,
}: {
  data: Record<string, unknown>[];
  xKey: string;
  series: { key: string; label: string; color?: string }[];
  height?: number;
  stacked?: boolean;
  xFormat?: (v: string) => string;
  unit?: string;
}) {
  return (
    <div>
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={data} margin={{ top: 8, right: 4, left: -12, bottom: 0 }} barCategoryGap="22%">
          <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey={xKey} tickLine={false} axisLine={false} tickFormatter={xFormat} minTickGap={12} />
          <YAxis tickLine={false} axisLine={false} width={40} allowDecimals={false} />
          <Tooltip
            cursor={{ fill: "var(--surface-hover)" }}
            content={({ active, payload, label }) =>
              active && payload?.length ? (
                <TipBox
                  title={xFormat ? xFormat(String(label)) : String(label)}
                  rows={payload.map((p, i) => ({ name: series[i]?.label ?? String(p.name), value: p.value as number, color: series[i]?.color || SERIES[i], unit }))}
                />
              ) : null
            }
          />
          {series.map((s, i) => (
            <Bar
              key={s.key}
              dataKey={s.key}
              stackId={stacked ? "a" : undefined}
              fill={s.color || SERIES[i]}
              stroke="var(--surface)"
              strokeWidth={stacked ? 2 : 0}
              radius={stacked ? (i === series.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]) : [4, 4, 0, 0]}
              maxBarSize={36}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
      {series.length > 1 && <Legend items={series.map((s, i) => ({ label: s.label, color: s.color || SERIES[i] }))} />}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-ink-2">
      {items.map((i) => (
        <span key={i.label} className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-[3px]" style={{ background: i.color }} />
          {i.label}
        </span>
      ))}
    </div>
  );
}

/** Horizontal bar list in HTML — crisp, accessible, labelled; ideal for category counts. */
export function BarList({
  items,
  max,
  onClick,
  color = "var(--chart-1)",
  unit,
}: {
  items: { label: string; value: number; hint?: string; key?: string | number }[];
  max?: number;
  onClick?: (key: string | number | undefined) => void;
  color?: string;
  unit?: string;
}) {
  const m = max ?? Math.max(1, ...items.map((i) => i.value));
  return (
    <ul className="space-y-1">
      {items.map((i) => (
        <li key={i.label}>
          <button
            type="button"
            disabled={!onClick}
            onClick={() => onClick?.(i.key)}
            title={`${i.label}: ${i.value}${unit ? " " + unit : ""}`}
            className="group grid w-full grid-cols-[minmax(120px,40%)_1fr_auto] items-center gap-3 rounded-lg px-1.5 py-1 text-left text-[13px] enabled:hover:bg-hover"
          >
            <span className="truncate text-ink-2 group-enabled:group-hover:text-ink">{i.label}</span>
            <span className="h-2 overflow-hidden rounded-full bg-sunken">
              <span className="block h-full rounded-full transition-[width] duration-500" style={{ width: `${(100 * i.value) / m}%`, background: color }} />
            </span>
            <span className="tnum w-12 text-right font-medium">{fmtNum(i.value)}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Small inline sparkline for passport cards. */
export function Spark({ data, dataKey, height = 40, color = "var(--chart-1)" }: { data: Record<string, unknown>[]; dataKey: string; height?: number; color?: string }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 4, right: 2, left: 2, bottom: 4 }}>
        <Line type="monotone" dataKey={dataKey} stroke={color} strokeWidth={1.75} dot={false} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

"use client";

import { Brain, Info } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { CartesianGrid, ComposedChart, ErrorBar, Line, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from "recharts";
import { Pill } from "@/components/ui/Badges";
import { Empty, ErrorState, Skeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDate, fmtNum } from "@/lib/format";

type Contribution = { feature: string; label: string; value: number | null; reference: number | null; contribution: number; direction: "up" | "down" };
type Explanation = { method: string; output: string; base_value: number; contributions: Contribution[]; warning?: string };
type Pred = { id: number; model: string; version: number | null; as_of: string; target_date: string | null; value: number; lower: number | null; upper: number | null; flagged: boolean; explanation: Explanation; data_origin: string | null };
type ModelInfo = { title: string; deployed: boolean; model?: { version: number; data_origin: string | null; threshold: { score: number; rule: string } | null; metrics: Record<string, any> | null }; latest?: Pred | null }; // eslint-disable-line @typescript-eslint/no-explicit-any
type Resp = {
  models: Record<"yield_forecast" | "udder_risk" | "milk_anomaly", ModelInfo>;
  forecast_history: { as_of: string; target_date: string; forecast: number; lower: number | null; upper: number | null; actual: number | null }[];
  milk: { date: string; milk_kg: number }[];
  findings: { id: number; code: string; title: string; description: string; status: string; severity: string; detected_at: string }[];
};

export function MLTab({ id }: { id: string }) {
  const { data, error, reload } = useApi<Resp>(`/api/ml/animals/${id}`);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Skeleton className="h-[360px]" />;
  const any = Object.values(data.models).some((m) => m.deployed);
  if (!any)
    return (
      <div className="card">
        <Empty icon={<Brain size={20} />} title="Модели не развёрнуты" text="ML-результаты появятся после обучения и проверки моделей на странице «ML-платформа». Прогнозы без обученной модели не показываются." action={<Link href="/ml" className="btn btn-secondary btn-sm">Открыть ML-платформу</Link>} />
      </div>
    );
  const synthetic = Object.values(data.models).some((m) => m.model?.data_origin && m.model.data_origin !== "real");
  return (
    <div className="space-y-4">
      {synthetic && (
        <div className="flex items-start gap-2 rounded-xl bg-warn-soft px-4 py-2.5 text-[12.5px] text-warn">
          <Info size={15} className="mt-0.5 shrink-0" /> Модели обучены на демонстрационных (синтетических) данных — результаты иллюстрируют работу системы.
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
        <Forecast m={data.models.yield_forecast} />
        <Risk m={data.models.udder_risk} />
        <Anomaly m={data.models.milk_anomaly} />
      </div>
      {data.models.yield_forecast.deployed && <ForecastChart data={data} />}
      {data.findings.length > 0 && (
        <section className="card overflow-hidden">
          <div className="px-5 pt-4 pb-2 text-[13px] font-semibold">ML-находки по животному</div>
          <ul className="divide-y divide-line-soft">
            {data.findings.map((f) => (
              <li key={f.id} className="flex flex-col gap-1 px-5 py-3 text-[13px] sm:flex-row sm:items-center sm:gap-4">
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{f.title}</div>
                  <div className="text-[12.5px] text-ink-2">{f.description}</div>
                </div>
                <Pill tone={f.status === "open" ? "warn" : f.status === "resolved" ? "ok" : "neutral"}>
                  {{ open: "ждёт проверки", reviewed: "просмотрено", resolved: "подтверждено", dismissed: "не подтверждено", obsolete: "неактуально" }[f.status] || f.status}
                </Pill>
                <Link href={`/quality?code=${f.code}&animal_id=${id}`} className="btn btn-ghost btn-sm">
                  В Центр качества
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Shell({ title, sub, children }: { title: string; sub?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="card card-pad min-w-0">
      <div className="text-[13px] font-semibold">{title}</div>
      {sub && <div className="text-[11.5px] text-ink-3">{sub}</div>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

function NotDeployed({ title }: { title: string }) {
  return (
    <Shell title={title}>
      <div className="text-[13px] text-ink-3">Модель не развёрнута — результат не показывается.</div>
    </Shell>
  );
}

function Forecast({ m }: { m: ModelInfo }) {
  if (!m.deployed) return <NotDeployed title={m.title} />;
  const p = m.latest;
  return (
    <Shell title={m.title} sub={`v${m.model?.version} · MAE на тесте ${fmtNum(m.model?.metrics?.test?.mae, 2)} кг`}>
      {!p ? (
        <div className="text-[13px] text-ink-3">Нет недавней контрольной дойки (60 дней) — прогноз не строится.</div>
      ) : (
        <>
          <div className="tnum text-[28px] leading-none font-semibold">
            {fmtNum(p.value, 1)} <span className="text-[14px] font-normal text-ink-3">кг</span>
          </div>
          <div className="tnum mt-1 text-[12.5px] text-ink-2">
            на {fmtDate(p.target_date)}
            {p.lower != null && p.upper != null ? ` · P10–P90: ${fmtNum(p.lower, 1)}–${fmtNum(p.upper, 1)} кг` : " · диапазон не показывается (не прошёл проверку покрытия)"}
          </div>
          <div className="text-[11.5px] text-ink-3">по данным на {fmtDate(p.as_of)} · ожидание при неизменных условиях, не гарантия</div>
          <Contributions e={p.explanation} unit="кг" />
        </>
      )}
    </Shell>
  );
}

function Risk({ m }: { m: ModelInfo }) {
  if (!m.deployed) return <NotDeployed title={m.title} />;
  const p = m.latest;
  return (
    <Shell title={m.title} sub={`v${m.model?.version} · ранжирование для осмотра, не диагноз`}>
      {!p ? (
        <div className="text-[13px] text-ink-3">Нет недавней контрольной дойки — индекс не рассчитан.</div>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <span className="tnum text-[28px] leading-none font-semibold">{fmtNum(p.value, 3)}</span>
            {p.flagged ? <Pill tone="warn">в верхних 5% — рекомендован осмотр</Pill> : <Pill>ниже порога</Pill>}
          </div>
          <div className="text-[11.5px] text-ink-3">
            порог {m.model?.threshold?.score} ({m.model?.threshold?.rule}); значение не является вероятностью болезни
          </div>
          <Contributions e={p.explanation} unit="лог." />
          {p.flagged && <Feedback id={p.id} />}
        </>
      )}
    </Shell>
  );
}

function Anomaly({ m }: { m: ModelInfo }) {
  if (!m.deployed) return <NotDeployed title={m.title} />;
  const p = m.latest;
  return (
    <Shell title={m.title} sub={`v${m.model?.version} · Isolation Forest, без учителя`}>
      {!p ? (
        <div className="text-[13px] text-ink-3">Нет контрольных доек за последние 90 дней данных.</div>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <span className="tnum text-[28px] leading-none font-semibold">{fmtNum(p.value, 3)}</span>
            {p.flagged ? <Pill tone="warn">отклонение — проверить</Pill> : <Pill tone="ok">в пределах обычного</Pill>}
          </div>
          <div className="text-[11.5px] text-ink-3">последняя дойка {fmtDate(p.as_of)} · порог {fmtNum(m.model?.threshold?.score, 3)}</div>
          <Contributions e={p.explanation} unit="" />
          {p.flagged && <Feedback id={p.id} />}
        </>
      )}
    </Shell>
  );
}

function Contributions({ e, unit }: { e: Explanation; unit: string }) {
  const items = e.contributions.slice(0, 6);
  const max = Math.max(...items.map((c) => Math.abs(c.contribution)), 1e-9);
  return (
    <details className="mt-3" open>
      <summary className="cursor-pointer text-[12px] font-medium text-ink-2">Почему такая оценка</summary>
      {e.warning && <div className="mt-2 rounded-lg bg-warn-soft px-2.5 py-1.5 text-[11.5px] text-warn">{e.warning}</div>}
      <ul className="mt-2 space-y-1.5">
        {items.map((c) => (
          <li key={c.feature} className="text-[12px]">
            <div className="flex items-baseline justify-between gap-2">
              <span className="min-w-0 leading-snug text-ink-2">{c.label}</span>
              <span className="tnum shrink-0 text-right font-medium">
                {c.value == null ? "нет данных" : fmtNum(c.value, Math.abs(c.value) < 10 ? 2 : 1)}
                {c.reference != null && <span className="font-normal text-ink-3"> / обычно {fmtNum(c.reference, Math.abs(c.reference) < 10 ? 2 : 1)}</span>}
              </span>
            </div>
            <div className="mt-0.5 flex h-1.5 items-center">
              <div className="flex w-1/2 justify-end">{c.contribution < 0 && <span className="block h-1.5 rounded-l bg-ok" style={{ width: `${(100 * -c.contribution) / max}%` }} />}</div>
              <div className="h-3 w-px bg-line-strong" />
              <div className="w-1/2">{c.contribution > 0 && <span className="block h-1.5 rounded-r bg-warn" style={{ width: `${(100 * c.contribution) / max}%` }} />}</div>
            </div>
          </li>
        ))}
      </ul>
      <div className="mt-1.5 text-[10.5px] text-ink-3">
        {e.method}; справа — повышает, слева — снижает оценку{unit ? ` (${e.output})` : ""}. Это влияние на модель, а не причина.
      </div>
    </details>
  );
}

function Feedback({ id }: { id: number }) {
  const { can } = useAuth();
  const toast = useToast();
  const [done, setDone] = useState<string | null>(null);
  if (!can("quality:resolve") || !can("ml:read")) return null;
  const send = async (verdict: string) => {
    try {
      await api(`/api/ml/predictions/${id}/feedback`, { body: { verdict } });
      setDone(verdict);
      toast({ kind: "success", title: "Оценка сохранена", text: "Она будет учтена в статистике модели и при переобучении." });
    } catch (e) {
      toast({ kind: "error", title: "Не сохранено", text: (e as ApiError).message });
    }
  };
  if (done) return <div className="mt-3 text-[12px] text-ok">Спасибо — оценка учтена.</div>;
  return (
    <div className="mt-3 flex flex-wrap gap-1.5">
      <span className="w-full text-[11.5px] text-ink-3">Результат проверки специалистом:</span>
      <button className="btn btn-secondary btn-sm" onClick={() => send("confirmed")}>
        Подтверждено
      </button>
      <button className="btn btn-secondary btn-sm" onClick={() => send("false_positive")}>
        Не подтверждено
      </button>
      <button className="btn btn-ghost btn-sm" onClick={() => send("data_error")}>
        Ошибка данных
      </button>
    </div>
  );
}

function ForecastChart({ data }: { data: Resp }) {
  const rows = new Map<string, { date: string; actual?: number; forecast?: number; err?: [number, number] }>();
  for (const m of data.milk) rows.set(m.date, { ...(rows.get(m.date) || { date: m.date }), actual: m.milk_kg });
  for (const f of data.forecast_history) {
    const r = rows.get(f.target_date) || { date: f.target_date };
    r.forecast = f.forecast;
    if (f.lower != null && f.upper != null) r.err = [f.forecast - f.lower, f.upper - f.forecast];
    rows.set(f.target_date, r);
  }
  const series = [...rows.values()].sort((a, b) => a.date.localeCompare(b.date));
  return (
    <section className="card card-pad">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[13px] font-semibold">Удой: факт и прогноз модели</div>
        <div className="flex items-center gap-3 text-[11.5px] text-ink-3">
          <span className="flex items-center gap-1.5">
            <span className="h-0.5 w-4 rounded bg-[var(--chart-1)]" /> факт
          </span>
          <span className="flex items-center gap-1.5">
            <span className="size-2 rounded-full bg-[var(--chart-2)]" /> прогноз (P10–P90)
          </span>
        </div>
      </div>
      <div className="mt-3 h-[220px]">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={series} margin={{ top: 8, right: 8, left: -8, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
            <XAxis dataKey="date" tickFormatter={(d) => fmtDate(d, { short: true })} tickLine={false} axisLine={false} minTickGap={28} tickMargin={8} />
            <YAxis tickLine={false} axisLine={false} width={40} domain={["auto", "auto"]} tickCount={4} />
            <Tooltip
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const r = payload[0].payload as { date: string; actual?: number; forecast?: number; err?: [number, number] };
                return (
                  <div className="tooltip-surface px-3 py-2 text-[12px]">
                    <div className="font-semibold">{fmtDate(r.date)}</div>
                    {r.actual != null && <div className="tnum">Факт: {fmtNum(r.actual, 1)} кг</div>}
                    {r.forecast != null && <div className="tnum">Прогноз: {fmtNum(r.forecast, 1)} кг</div>}
                  </div>
                );
              }}
            />
            <Line type="monotone" dataKey="actual" stroke="var(--chart-1)" strokeWidth={2} dot={{ r: 2 }} connectNulls />
            <Scatter dataKey="forecast" fill="var(--chart-2)">
              <ErrorBar dataKey="err" width={4} stroke="var(--chart-2)" direction="y" />
            </Scatter>
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className={cx("mt-1 text-[11.5px] text-ink-3")}>Каждая точка прогноза построена по данным на дату предыдущего контроля; сравнение с фактом показывает реальную ошибку модели по животному.</div>
    </section>
  );
}

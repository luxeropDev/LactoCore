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
import { useI18n } from "@/i18n";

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

/**
 * ML tab of the passport. Values here are MODEL OUTPUTS, not measurements: they come from ml_predictions rows written by
 * the *deployed* version of each model (backend/app/ml/service.py; GET /api/ml/animals/{id}). Each card names the model and
 * version; nothing is shown when no model passed the quality gate. Forecast = expected next control-milking yield (P10–P90
 * band only if the interval passed the coverage check); risk index = ranking for an udder check, not a probability of disease;
 * anomaly score = unsupervised Isolation Forest score. Facts (actual yields) are drawn separately for comparison.
 */
export function MLTab({ id }: { id: string }) {
  const { t } = useI18n();
  const { data, error, reload } = useApi<Resp>(`/api/ml/animals/${id}`);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Skeleton className="h-[360px]" />;
  const any = Object.values(data.models).some((m) => m.deployed);
  if (!any)
    return (
      <div className="card">
        <Empty icon={<Brain size={20} />} title={t("Модели не развёрнуты")} text={t("ML-результаты появятся после обучения и проверки моделей на странице «ML-платформа». Прогнозы без обученной модели не показываются.")} action={<Link href="/ml" className="btn btn-secondary btn-sm">{t("Открыть ML-платформу")}</Link>} />
      </div>
    );
  const synthetic = Object.values(data.models).some((m) => m.model?.data_origin && m.model.data_origin !== "real");
  return (
    <div className="space-y-4">
      {synthetic && (
        <div className="flex items-start gap-2 rounded-xl bg-warn-soft px-4 py-2.5 text-[12.5px] text-warn">
          <Info size={15} className="mt-0.5 shrink-0" />{" "}{t("Модели обучены на демонстрационных (синтетических) данных — результаты иллюстрируют работу системы.")}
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
          <div className="px-5 pt-4 pb-2 text-[13px] font-semibold">{t("ML-находки по животному")}</div>
          <ul className="divide-y divide-line-soft">
            {data.findings.map((f) => (
              <li key={f.id} className="flex flex-col gap-1 px-5 py-3 text-[13px] sm:flex-row sm:items-center sm:gap-4">
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{f.title}</div>
                  <div className="text-[12.5px] text-ink-2">{f.description}</div>
                </div>
                <Pill tone={f.status === "open" ? "warn" : f.status === "resolved" ? "ok" : "neutral"}>
                  {{ open: t("ждёт проверки"), reviewed: t("просмотрено"), resolved: t("подтверждено"), dismissed: t("не подтверждено"), obsolete: t("неактуально") }[f.status] || f.status}
                </Pill>
                <Link href={`/quality?code=${f.code}&animal_id=${id}`} className="btn btn-ghost btn-sm">
                  {t("В Центр качества")}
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
  const { t } = useI18n();
  return (
    <Shell title={title}>
      <div className="text-[13px] text-ink-3">{t("Модель не развёрнута — результат не показывается.")}</div>
    </Shell>
  );
}

function Forecast({ m }: { m: ModelInfo }) {
  const { t } = useI18n();
  if (!m.deployed) return <NotDeployed title={m.title} />;
  const p = m.latest;
  return (
    <Shell title={m.title} sub={t("v{version} · MAE на тесте {mae} кг", { version: m.model?.version, mae: fmtNum(m.model?.metrics?.test?.mae, 2) })}>
      {!p ? (
        <div className="text-[13px] text-ink-3">{t("Нет недавней контрольной дойки (60 дней) — прогноз не строится.")}</div>
      ) : (
        <>
          <div className="tnum text-[28px] leading-none font-semibold">
            {fmtNum(p.value, 1)} <span className="text-[14px] font-normal text-ink-3">{t("кг")}</span>
          </div>
          <div className="tnum mt-1 text-[12.5px] text-ink-2">
            {t("на {target_date}", { target_date: fmtDate(p.target_date) })}
            {p.lower != null && p.upper != null ? t(" · P10–P90: {lower}–{upper} кг", { lower: fmtNum(p.lower, 1), upper: fmtNum(p.upper, 1) }) : t(" · диапазон не показывается (не прошёл проверку покрытия)")}
          </div>
          <div className="text-[11.5px] text-ink-3">{t("по данным на {as_of} · ожидание при неизменных условиях, не гарантия", { as_of: fmtDate(p.as_of) })}</div>
          <Contributions e={p.explanation} unit={t("кг")} />
        </>
      )}
    </Shell>
  );
}

function Risk({ m }: { m: ModelInfo }) {
  const { t } = useI18n();
  if (!m.deployed) return <NotDeployed title={m.title} />;
  const p = m.latest;
  return (
    <Shell title={m.title} sub={t("v{version} · ранжирование для осмотра, не диагноз", { version: m.model?.version })}>
      {!p ? (
        <div className="text-[13px] text-ink-3">{t("Нет недавней контрольной дойки — индекс не рассчитан.")}</div>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <span className="tnum text-[28px] leading-none font-semibold">{fmtNum(p.value, 3)}</span>
            {p.flagged ? <Pill tone="warn">{t("в верхних 5% — рекомендован осмотр")}</Pill> : <Pill>{t("ниже порога")}</Pill>}
          </div>
          <div className="text-[11.5px] text-ink-3">
            {t("порог {score} ({rule}); значение не является вероятностью болезни", { score: m.model?.threshold?.score, rule: m.model?.threshold?.rule })}
          </div>
          <Contributions e={p.explanation} unit={t("лог.")} />
          {p.flagged && <Feedback id={p.id} />}
        </>
      )}
    </Shell>
  );
}

function Anomaly({ m }: { m: ModelInfo }) {
  const { t } = useI18n();
  if (!m.deployed) return <NotDeployed title={m.title} />;
  const p = m.latest;
  return (
    <Shell title={m.title} sub={t("v{version} · Isolation Forest, без учителя", { version: m.model?.version })}>
      {!p ? (
        <div className="text-[13px] text-ink-3">{t("Нет контрольных доек за последние 90 дней данных.")}</div>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <span className="tnum text-[28px] leading-none font-semibold">{fmtNum(p.value, 3)}</span>
            {p.flagged ? <Pill tone="warn">{t("отклонение — проверить")}</Pill> : <Pill tone="ok">{t("в пределах обычного")}</Pill>}
          </div>
          <div className="text-[11.5px] text-ink-3">{t("последняя дойка {as_of} · порог {score}", { as_of: fmtDate(p.as_of), score: fmtNum(m.model?.threshold?.score, 3) })}</div>
          <Contributions e={p.explanation} unit="" />
          {p.flagged && <Feedback id={p.id} />}
        </>
      )}
    </Shell>
  );
}

function Contributions({ e, unit }: { e: Explanation; unit: string }) {
  const { t } = useI18n();
  const items = e.contributions.slice(0, 6);
  const max = Math.max(...items.map((c) => Math.abs(c.contribution)), 1e-9);
  return (
    <details className="mt-3" open>
      <summary className="cursor-pointer text-[12px] font-medium text-ink-2">{t("Почему такая оценка")}</summary>
      {e.warning && <div className="mt-2 rounded-lg bg-warn-soft px-2.5 py-1.5 text-[11.5px] text-warn">{e.warning}</div>}
      <ul className="mt-2 space-y-1.5">
        {items.map((c) => (
          <li key={c.feature} className="text-[12px]">
            <div className="flex items-baseline justify-between gap-2">
              <span className="min-w-0 leading-snug text-ink-2">{c.label}</span>
              <span className="tnum shrink-0 text-right font-medium">
                {c.value == null ? t("нет данных") : fmtNum(c.value, Math.abs(c.value) < 10 ? 2 : 1)}
                {c.reference != null && <span className="font-normal text-ink-3">{" "}{t("/ обычно {reference}", { reference: fmtNum(c.reference, Math.abs(c.reference) < 10 ? 2 : 1) })}</span>}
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
        {t("{method}; справа — повышает, слева — снижает оценку", { method: e.method })}{unit ? ` (${e.output})` : ""}{t(". Это влияние на модель, а не причина.")}
      </div>
    </details>
  );
}

function Feedback({ id }: { id: number }) {
  const { t } = useI18n();
  const { can } = useAuth();
  const toast = useToast();
  const [done, setDone] = useState<string | null>(null);
  if (!can("quality:resolve") || !can("ml:read")) return null;
  const send = async (verdict: string) => {
    try {
      await api(`/api/ml/predictions/${id}/feedback`, { body: { verdict } });
      setDone(verdict);
      toast({ kind: "success", title: t("Оценка сохранена"), text: t("Она будет учтена в статистике модели и при переобучении.") });
    } catch (e) {
      toast({ kind: "error", title: t("Не сохранено"), text: (e as ApiError).message });
    }
  };
  if (done) return <div className="mt-3 text-[12px] text-ok">{t("Спасибо — оценка учтена.")}</div>;
  return (
    <div className="mt-3 flex flex-wrap gap-1.5">
      <span className="w-full text-[11.5px] text-ink-3">{t("Результат проверки специалистом:")}</span>
      <button className="btn btn-secondary btn-sm" onClick={() => send("confirmed")}>
        {t("Подтверждено")}
      </button>
      <button className="btn btn-secondary btn-sm" onClick={() => send("false_positive")}>
        {t("Не подтверждено")}
      </button>
      <button className="btn btn-ghost btn-sm" onClick={() => send("data_error")}>
        {t("Ошибка данных")}
      </button>
    </div>
  );
}

function ForecastChart({ data }: { data: Resp }) {
  const { t } = useI18n();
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
        <div className="text-[13px] font-semibold">{t("Удой: факт и прогноз модели")}</div>
        <div className="flex items-center gap-3 text-[11.5px] text-ink-3">
          <span className="flex items-center gap-1.5">
            <span className="h-0.5 w-4 rounded bg-[var(--chart-1)]" />{" "}{t("факт")}
          </span>
          <span className="flex items-center gap-1.5">
            <span className="size-2 rounded-full bg-[var(--chart-2)]" />{" "}{t("прогноз (P10–P90)")}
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
                    {r.actual != null && <div className="tnum">{t("Факт: {actual} кг", { actual: fmtNum(r.actual, 1) })}</div>}
                    {r.forecast != null && <div className="tnum">{t("Прогноз: {forecast} кг", { forecast: fmtNum(r.forecast, 1) })}</div>}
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
      <div className={cx("mt-1 text-[11.5px] text-ink-3")}>{t("Каждая точка прогноза построена по данным на дату предыдущего контроля; сравнение с фактом показывает реальную ошибку модели по животному.")}</div>
    </section>
  );
}

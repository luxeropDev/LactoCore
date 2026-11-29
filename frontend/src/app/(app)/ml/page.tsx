"use client";

import { AlertTriangle, Brain, Check, Cpu, Database, Play, RefreshCw, RotateCcw, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Pill } from "@/components/ui/Badges";
import { Dialog, Field } from "@/components/ui/Dialog";
import { Empty, ErrorState, PageHeader, Skeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { invalidate, useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDate, fmtDateTime, fmtNum } from "@/lib/format";

type Check_ = { check: string; passed: boolean; value: number | string | null };
type Importance = { feature: string; label: string; mean_abs_shap: number; mean_shap: number; gain_share: number | null };
type MLModelT = {
  id: number;
  name: string;
  title: string;
  version: number;
  task: string;
  algorithm: string;
  status: string;
  data_origin: string | null;
  metrics: Record<string, any> | null; // eslint-disable-line @typescript-eslint/no-explicit-any
  threshold: { score: number; rule: string } | null;
  gate: { passed: boolean; checks: Check_[]; note?: string } | null;
  limitations: string[] | null;
  error: string | null;
  trained_at: string | null;
  deployed_at: string | null;
  deployed_by: string | null;
  trained_by: string | null;
  dataset: { rows?: number; animals?: number; period?: Record<string, string>; splits?: Record<string, number>; fingerprint?: string; labels?: Record<string, number>; diagnostics?: Record<string, unknown> } | null;
  global_explanation?: { importance: Importance[]; explanation_method?: string } | null;
  feature_schema?: { name: string; label: string; missing_share: number }[];
  params?: Record<string, unknown>;
  dependencies?: Record<string, string>;
  artifact_sha256?: string;
  predictions?: number;
  flagged?: number;
  feedback?: Record<string, number | null>;
  last_inference?: string | null;
};
type Job = { id: number; kind: string; status: string; progress: number; stage: string | null; error: string | null; created_at: string; finished_at: string | null; created_by: string | null; result: unknown };
type Overview = {
  models: Record<string, { name: string; title: string; deployed: MLModelT | null; latest: MLModelT | null; versions: MLModelT[] }>;
  diagnostics: {
    milk: { valid_rows: number; invalid_rows: number; unlinked_rows: number; animals: number; period: { from: string | null; to: string | null }; completeness: Record<string, number | null> };
    labels: { mastitis_records: number; vet_records: number; note: string };
    origin: Record<string, number>;
    is_synthetic: boolean;
    requirements: Record<string, string>;
  };
  open_findings: Record<string, number>;
  jobs: Job[];
  external_services: boolean;
  runtime: Record<string, string>;
};

const STATUS: Record<string, { label: string; tone: "ok" | "warn" | "crit" | "info" | "neutral" | "accent" }> = {
  training: { label: "Обучается", tone: "info" },
  evaluated: { label: "Не прошла проверку", tone: "warn" },
  ready: { label: "Готова", tone: "accent" },
  deployed: { label: "В работе", tone: "ok" },
  archived: { label: "В архиве", tone: "neutral" },
  failed: { label: "Не обучена", tone: "crit" },
};
const ORIGIN: Record<string, string> = { real: "реальные данные", synthetic_demo: "СИНТЕТИЧЕСКИЕ демо-данные", mixed: "смешанные (демо + реальные)", empty: "нет данных" };

export default function MLPage() {
  const { can } = useAuth();
  const { data, error, reload } = useApi<Overview>("/api/ml/overview", { keepPrevious: true });
  const [train, setTrain] = useState(false);
  const running = data?.jobs.some((j) => j.status === "queued" || j.status === "running");
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => {
      invalidate("/api/ml");
      reload();
    }, 3000);
    return () => clearInterval(t);
  }, [running, reload]);
  if (error) return <ErrorState error={error} retry={reload} />;
  const manage = can("ml:manage");
  return (
    <div className="anim-fade-up">
      <PageHeader
        eyebrow="Аналитика"
        title="ML-платформа"
        description="Локальные модели на табличных данных фермы: прогноз удоя, ранний сигнал для осмотра и поиск аномалий. Обучение и расчёт — на CPU сервера, без внешних сервисов и LLM. Модель сообщает об отклонении; решение принимает специалист."
        actions={
          manage && (
            <>
              <button
                className="btn btn-secondary"
                disabled={!!running}
                onClick={async () => {
                  await api("/api/ml/infer", { method: "POST" });
                  reload();
                }}
              >
                <RefreshCw size={15} /> Пересчитать
              </button>
              <button className="btn btn-primary" disabled={!!running} onClick={() => setTrain(true)}>
                <Play size={15} /> Обучить
              </button>
            </>
          )
        }
      />
      {!data ? (
        <Skeleton className="h-96" />
      ) : (
        <>
          <DataCard d={data.diagnostics} runtime={data.runtime} />
          {data.jobs.length > 0 && <Jobs jobs={data.jobs} />}
          <div className="mt-4 space-y-4">
            {Object.values(data.models).map((m) => (
              <ModelCard key={m.name} entry={m} manage={manage} findings={data.open_findings} onChange={reload} />
            ))}
          </div>
        </>
      )}
      <TrainDialog open={train} onClose={() => setTrain(false)} onDone={reload} />
    </div>
  );
}

function DataCard({ d, runtime }: { d: Overview["diagnostics"]; runtime: Record<string, string> }) {
  const c = d.milk.completeness;
  return (
    <section className="card card-pad">
      <div className="flex flex-wrap items-center gap-2">
        <Database size={16} className="text-ink-3" />
        <h2 className="section-title">Данные для обучения</h2>
        {d.is_synthetic ? <Pill tone="warn">синтетический демо-набор</Pill> : d.origin.real_import ? <Pill tone="ok">реальные данные фермы</Pill> : null}
        <span className="ml-auto flex items-center gap-1.5 text-[12px] text-ink-3">
          <Cpu size={13} /> CPU · LightGBM {runtime.lightgbm} · scikit-learn {runtime["scikit-learn"]} · внешних API: нет
        </span>
      </div>
      {d.is_synthetic && (
        <div className="mt-3 rounded-xl bg-warn-soft px-3 py-2 text-[12.5px] text-warn">
          Сейчас в базе только демонстрационные синтетические данные. Метрики ниже показывают, что конвейер работает, но не характеризуют качество на реальной ферме.
          После загрузки реальной книги модели нужно переобучить.
        </div>
      )}
      <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 text-[13px] sm:grid-cols-4">
        <Item k="Контрольных доек (валидных)" v={fmtNum(d.milk.valid_rows)} />
        <Item k="Животных с дойками" v={fmtNum(d.milk.animals)} />
        <Item k="Период" v={`${fmtDate(d.milk.period.from)} – ${fmtDate(d.milk.period.to)}`} />
        <Item k="Исключено (недопустимые / не связаны)" v={`${d.milk.invalid_rows} / ${d.milk.unlinked_rows}`} />
        <Item k="Записей «мастит» (метки)" v={fmtNum(d.labels.mastitis_records)} />
        <Item k="Полнота: жир / белок" v={`${pct(c.fat)} / ${pct(c.protein)}`} />
        <Item k="Полнота: СОМК / дни лактации" v={`${pct(c.scc)} / ${pct(c.days_in_milk)}`} />
        <Item k="Источник" v={Object.entries(d.origin).map(([k, n]) => `${{ synthetic_demo: "демо", real_import: "импорт", manual_entry: "ручной ввод" }[k] || k}: ${fmtNum(n)}`).join(", ") || "—"} />
      </dl>
    </section>
  );
}

const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);
function Item({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div>
      <dt className="text-[11.5px] text-ink-3">{k}</dt>
      <dd className="tnum font-medium">{v}</dd>
    </div>
  );
}

function Jobs({ jobs }: { jobs: Job[] }) {
  return (
    <section className="card mt-4 overflow-hidden">
      <div className="px-5 pt-4 pb-2 text-[13px] font-semibold">Фоновые задачи ML</div>
      <ul className="divide-y divide-line-soft text-[13px]">
        {jobs.slice(0, 4).map((j) => (
          <li key={j.id} className="flex items-center gap-3 px-5 py-2.5">
            <Pill tone={j.status === "done" ? "ok" : j.status === "failed" ? "crit" : "info"} dot>
              {{ queued: "в очереди", running: "выполняется", done: "готово", failed: "ошибка", cancelled: "отменено" }[j.status] || j.status}
            </Pill>
            <span className="font-medium">{j.kind === "ml.train" ? "Обучение" : "Расчёт прогнозов"}</span>
            <span className="truncate text-ink-3">{j.error || j.stage}</span>
            {j.status === "running" && (
              <div className="track ml-auto h-1.5 w-28">
                <div className="bar-fill h-full" style={{ width: `${j.progress}%` }} />
              </div>
            )}
            <span className="tnum ml-auto shrink-0 text-[12px] text-ink-3">{fmtDateTime(j.finished_at || j.created_at)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function ModelCard({ entry, manage, findings, onChange }: { entry: Overview["models"][string]; manage: boolean; findings: Record<string, number>; onChange: () => void }) {
  const focus = entry.deployed || entry.latest;
  const detail = useApi<MLModelT>(focus ? `/api/ml/models/${focus.id}` : null).data;
  const [act, setAct] = useState<{ m: MLModelT; kind: "deploy" | "archive" } | null>(null);
  const findingCode = entry.name === "milk_anomaly" ? "ML_MILK_ANOMALY" : entry.name === "udder_risk" ? "ML_UDDER_RISK" : null;
  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b border-line-soft px-5 py-4">
        <Brain size={17} className="text-ink-3" />
        <h2 className="text-[15px] font-semibold">{entry.title}</h2>
        {focus && (
          <Pill tone={STATUS[focus.status]?.tone}>
            v{focus.version} · {STATUS[focus.status]?.label}
          </Pill>
        )}
        {focus?.data_origin && focus.data_origin !== "real" && <Pill tone="warn">{ORIGIN[focus.data_origin]}</Pill>}
        {findingCode && findings[findingCode] ? (
          <Link href="/quality?category=ml" className="ml-auto text-[13px] font-medium text-accent hover:underline">
            {findings[findingCode]} находок ждут проверки →
          </Link>
        ) : null}
      </div>
      {!focus ? (
        <Empty title="Модель ещё не обучалась" text="Нажмите «Обучить». Если данных недостаточно, модель получит статус «Не обучена» с объяснением — прогнозы при этом не показываются." />
      ) : focus.status === "failed" ? (
        <div className="px-5 py-4 text-[13.5px]">
          <div className="flex items-start gap-2 text-crit">
            <AlertTriangle size={16} className="mt-0.5 shrink-0" /> {focus.error}
          </div>
          <div className="mt-2 text-[12.5px] text-ink-3">Результаты этой модели не выдаются. Требования к данным: см. описание модели.</div>
        </div>
      ) : (
        <div className="grid gap-5 px-5 py-4 lg:grid-cols-[1.15fr_1fr]">
          <div className="space-y-4">
            <div className="text-[12.5px] text-ink-2">
              {focus.algorithm} · обучена {fmtDateTime(focus.trained_at)} · {fmtNum(focus.dataset?.rows)} строк, {fmtNum(focus.dataset?.animals)} животных ·{" "}
              период {fmtDate(focus.dataset?.period?.start)} – {fmtDate(focus.dataset?.period?.end)}, тест после {fmtDate(focus.dataset?.period?.valid_end)}
            </div>
            <Metrics m={focus} />
            <Gate gate={focus.gate} />
          </div>
          <div className="space-y-4">
            <ImportanceChart items={detail?.global_explanation?.importance?.slice(0, 8)} method={detail?.global_explanation?.explanation_method} />
            {focus.limitations && (
              <div>
                <div className="eyebrow mb-1.5">Ограничения</div>
                <ul className="list-disc space-y-1 pl-4 text-[12.5px] text-ink-2">
                  {focus.limitations.map((l, i) => (
                    <li key={i}>{l}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      )}
      {entry.versions.length > 0 && (
        <details className="border-t border-line-soft px-5 py-3 text-[13px]">
          <summary className="cursor-pointer font-medium text-ink-2">Версии ({entry.versions.length}) · развёртывание и откат</summary>
          <div className="mt-2 overflow-x-auto">
            <table className="table dense">
              <thead>
                <tr>
                  <th>Версия</th>
                  <th>Статус</th>
                  <th>Проверка</th>
                  <th>Данные</th>
                  <th>Результатов</th>
                  <th>Отзывы</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {entry.versions.map((v) => (
                  <tr key={v.id}>
                    <td className="tnum">v{v.version}</td>
                    <td>
                      <Pill tone={STATUS[v.status]?.tone}>{STATUS[v.status]?.label}</Pill>
                    </td>
                    <td>{v.gate ? v.gate.passed ? <Check size={15} className="text-ok" /> : <X size={15} className="text-crit" /> : "—"}</td>
                    <td className="text-ink-2">{ORIGIN[v.data_origin || ""] || "—"}</td>
                    <td className="tnum">
                      {fmtNum(v.predictions)}
                      {v.flagged ? <span className="text-ink-3"> · {v.flagged} сигн.</span> : null}
                    </td>
                    <td className="tnum text-ink-2">
                      {v.feedback?.total ? `${v.feedback.total}${v.feedback.precision_reviewed != null ? ` · подтв. ${Math.round(Number(v.feedback.precision_reviewed) * 100)}%` : ""}` : "—"}
                    </td>
                    <td className="text-right">
                      {manage && (v.status === "ready" || (v.status === "archived" && v.gate?.passed)) && (
                        <button className="btn btn-secondary btn-sm" onClick={() => setAct({ m: v, kind: "deploy" })}>
                          {v.status === "archived" ? (
                            <>
                              <RotateCcw size={13} /> Откатить
                            </>
                          ) : (
                            "Развернуть"
                          )}
                        </button>
                      )}
                      {manage && v.status === "deployed" && (
                        <button className="btn btn-ghost btn-sm" onClick={() => setAct({ m: v, kind: "archive" })}>
                          Снять
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      <ActionDialog act={act} onClose={() => setAct(null)} onDone={onChange} />
    </section>
  );
}

function Metric({ label, value, base, hint, good }: { label: string; value: React.ReactNode; base?: React.ReactNode; hint?: string; good?: boolean }) {
  return (
    <div className="rounded-xl bg-surface-2 px-3 py-2.5">
      <div className="text-[11.5px] text-ink-3">{label}</div>
      <div className={cx("tnum text-[18px] font-semibold", good === true && "text-ok", good === false && "text-warn")}>{value}</div>
      {base != null && <div className="tnum text-[11.5px] text-ink-3">{base}</div>}
      {hint && <div className="text-[11px] text-ink-3">{hint}</div>}
    </div>
  );
}

function Metrics({ m }: { m: MLModelT }) {
  const x = m.metrics || {};
  if (m.name === "yield_forecast")
    return (
      <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">
        <Metric label="MAE на тесте, кг" value={fmtNum(x.test?.mae, 2)} base={`наивный: ${fmtNum(x.baseline_naive_last?.mae, 2)}`} good={x.test?.mae < x.baseline_naive_last?.mae} />
        <Metric label="RMSE, кг" value={fmtNum(x.test?.rmse, 2)} base={`с поправкой на лактацию: ${fmtNum(x.baseline_curve_adjusted?.mae, 2)} MAE`} />
        <Metric label="R²" value={fmtNum(x.test?.r2, 3)} base={`n = ${fmtNum(x.test?.n)}`} />
        <Metric
          label="Покрытие P10–P90"
          value={x.interval ? `${Math.round(x.interval.coverage_test * 100)}%` : "—"}
          base={x.interval?.reliable ? "диапазон показывается" : "диапазон скрыт"}
          good={x.interval?.reliable}
          hint="цель ≈ 80%"
        />
        {x.interval?.pinball_loss && (
          <Metric
            label="Pinball loss P10/P90"
            value={fmtNum(x.interval.pinball_loss.model, 3)}
            base={`базовый интервал: ${fmtNum(x.interval.pinball_loss.baseline_naive_residual_quantiles, 3)} · покрытие ${Math.round((x.interval.baseline_coverage_test || 0) * 100)}%`}
            good={x.interval.pinball_loss.model <= x.interval.pinball_loss.baseline_naive_residual_quantiles}
          />
        )}
        {x.interval?.quantile_crossing_share != null && (
          <Metric label="Пересечение квантилей" value={`${fmtNum(x.interval.quantile_crossing_share * 100, 1)}%`} base="P10 > прогноза или прогноз > P90 до упорядочивания" />
        )}
        {x.segments?.horizon?.length > 0 && (
          <div className="col-span-2 rounded-xl border border-line px-3 py-2 text-[12px] text-ink-2">
            <div className="mb-1 font-medium text-ink">Ошибка по горизонту прогноза (MAE, кг)</div>
            {(x.segments.horizon as { segment: string; n: number; mae: number; baseline_mae: number; coverage: number }[]).map((h) => (
              <div key={h.segment} className="tnum">
                {h.segment}: {fmtNum(h.mae, 2)} (наивный {fmtNum(h.baseline_mae, 2)}) · покрытие {Math.round(h.coverage * 100)}% · n={h.n}
              </div>
            ))}
          </div>
        )}
        {x.point_forecast && <div className="col-span-2 self-center text-[11.5px] text-ink-3 xl:col-span-2">Точечный прогноз: {x.point_forecast}.</div>}
      </div>
    );
  if (m.name === "udder_risk")
    return (
      <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">
        <Metric label="ROC-AUC на тесте" value={fmtNum(x.test?.roc_auc, 3)} base={`только СОМК: ${fmtNum(x.baseline_scc_only?.roc_auc, 3)}`} />
        <Metric label="Против «стадии лактации»" value={fmtNum(x.baseline_stage_only?.roc_auc, 3)} base="AUC базовой модели" />
        <Metric label="PR-AUC" value={fmtNum(x.test?.pr_auc, 3)} base={`доля случаев ${fmtNum((x.test?.prevalence || 0) * 100, 1)}%`} />
        <Metric label="Точность в топ-5%" value={x.test ? `${Math.round(x.test.precision_at_threshold * 100)}%` : "—"} base={`лифт ×${fmtNum(x.test?.lift_at_threshold, 1)}`} />
        {x.baseline_vet_history && (
          <Metric
            label="Против «истории ветзаписей»"
            value={fmtNum(x.baseline_vet_history.roc_auc, 3)}
            base="AUC без показателей молока"
            good={x.test?.roc_auc - x.baseline_vet_history.roc_auc >= 0.02}
          />
        )}
        {x.label_source && <div className="col-span-2 self-center text-[11.5px] text-ink-3 xl:col-span-3">Метки: {x.label_source}.</div>}
      </div>
    );
  const inj = x.synthetic_injection;
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        <Metric label="Срабатываний на отложенных строках" value={x.holdout_flag_rate != null ? `${fmtNum(x.holdout_flag_rate * 100, 2)}%` : "—"} base="ожидается ≈ 1% (порог 99-й перцентиль)" />
        <Metric label="Точность объяснения (R²)" value={fmtNum(x.surrogate_fidelity_r2, 3)} base="суррогат TreeSHAP vs оценка IF" />
        <Metric label="Найдено синтетических" value={inj ? `${Math.round(inj.mean_recall * 100)}%` : "—"} base="SYNTHETIC-проверка" />
        {x.surrogate_agreement && (
          <Metric
            label="Суррогат на отмеченных строках"
            value={x.surrogate_agreement.surrogate_recall_on_flagged != null ? `${Math.round(x.surrogate_agreement.surrogate_recall_on_flagged * 100)}%` : "—"}
            base={`совпадение с детектором · n=${x.surrogate_agreement.flagged_by_detector}${x.explanation_reliable === false ? " · объяснения приблизительные" : ""}`}
            good={x.explanation_reliable}
          />
        )}
      </div>
      {inj && (
        <div className="rounded-xl border border-dashed border-warn/40 px-3 py-2 text-[12px] text-ink-2">
          <span className="font-semibold text-warn">SYNTHETIC:</span> {Object.entries(inj.recall_by_type as Record<string, number>).map(([k, v]) => `${{ yield_drop: "падение удоя", yield_spike: "скачок удоя", scc_spike: "скачок СОМК", fat_protein_swap: "перепутаны жир/белок" }[k] || k} ${Math.round(v * 100)}%`).join(" · ")}. Это искусственно внесённые отклонения, а не реальные случаи.
        </div>
      )}
    </div>
  );
}

function Gate({ gate }: { gate: MLModelT["gate"] }) {
  if (!gate) return null;
  return (
    <div>
      <div className="eyebrow mb-1.5">Проверка перед развёртыванием {gate.passed ? "— пройдена" : "— не пройдена"}</div>
      <ul className="space-y-1 text-[12.5px]">
        {gate.checks.map((c, i) => (
          <li key={i} className="flex items-start gap-2">
            {c.passed ? <Check size={14} className="mt-0.5 shrink-0 text-ok" /> : <X size={14} className="mt-0.5 shrink-0 text-crit" />}
            <span className="text-ink-2">
              {c.check}: <span className="tnum font-medium text-ink">{typeof c.value === "number" ? fmtNum(c.value, c.value % 1 ? 3 : 0) : c.value}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ImportanceChart({ items, method, title = "Что влияет на модель (среднее |SHAP|)" }: { items?: Importance[]; method?: string; title?: string }) {
  if (!items) return <Skeleton className="h-40" />;
  const max = Math.max(...items.map((i) => i.mean_abs_shap), 1e-9);
  return (
    <div>
      <div className="eyebrow mb-2">{title}</div>
      <ul className="space-y-1.5">
        {items.map((i) => (
          <li key={i.feature} className="grid grid-cols-[minmax(0,1fr)_96px] items-center gap-3 text-[12.5px]">
            <span className="truncate text-ink-2" title={i.label}>
              {i.label}
            </span>
            <span className="track h-2">
              <span className="bar-fill block h-full" style={{ width: `${(100 * i.mean_abs_shap) / max}%` }} />
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-2 text-[11px] text-ink-3">{method || "TreeSHAP (LightGBM)"}. Показывает влияние на оценку модели, а не причинно-следственную связь.</div>
    </div>
  );
}

function TrainDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [models, setModels] = useState<string[]>(["yield_forecast", "udder_risk", "milk_anomaly"]);
  const [deploy, setDeploy] = useState(false);
  const [busy, setBusy] = useState(false);
  const all = { yield_forecast: "Прогноз удоя", udder_risk: "Индекс риска для осмотра", milk_anomaly: "Аномалии контрольных доек" };
  const submit = async () => {
    setBusy(true);
    try {
      await api("/api/ml/train", { body: { models, deploy_if_passed: deploy } });
      toast({ kind: "success", title: "Обучение запущено", text: "Выполняется в фоне на сервере. Страница обновится сама." });
      onClose();
      onDone();
    } catch (e) {
      toast({ kind: "error", title: "Не запущено", text: (e as ApiError).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Обучение моделей"
      description="Временное разделение train/valid/test, сравнение с базовыми методами, проверка качества. Модель, не прошедшая проверку, не может быть развёрнута."
      footer={
        <>
          <button className="btn btn-secondary" onClick={onClose}>
            Отмена
          </button>
          <button className="btn btn-primary" disabled={busy || !models.length} onClick={submit}>
            Запустить
          </button>
        </>
      }
    >
      <div className="space-y-2">
        {Object.entries(all).map(([k, v]) => (
          <label key={k} className="flex items-center gap-2 text-[13.5px]">
            <input type="checkbox" className="accent-[var(--accent)]" checked={models.includes(k)} onChange={(e) => setModels(e.target.checked ? [...models, k] : models.filter((x) => x !== k))} /> {v}
          </label>
        ))}
        <label className="mt-3 flex items-start gap-2 border-t border-line pt-3 text-[13px] text-ink-2">
          <input type="checkbox" className="mt-0.5 accent-[var(--accent)]" checked={deploy} onChange={(e) => setDeploy(e.target.checked)} /> Сразу развернуть модели, прошедшие проверку, и пересчитать
          прогнозы
        </label>
      </div>
    </Dialog>
  );
}

function ActionDialog({ act, onClose, onDone }: { act: { m: MLModelT; kind: "deploy" | "archive" } | null; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  if (!act) return null;
  const submit = async () => {
    setBusy(true);
    try {
      await api(`/api/ml/models/${act.m.id}/${act.kind}`, { body: { note } });
      toast({ kind: "success", title: act.kind === "deploy" ? `v${act.m.version} развёрнута` : "Модель снята" });
      invalidate("/api/ml");
      onClose();
      onDone();
    } catch (e) {
      toast({ kind: "error", title: "Не выполнено", text: (e as ApiError).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title={act.kind === "deploy" ? `Развернуть ${act.m.title} v${act.m.version}` : `Снять ${act.m.title} v${act.m.version}`}
      description={act.kind === "deploy" ? "Текущая версия уйдёт в архив; к ней можно будет откатиться." : "Прогнозы модели перестанут обновляться."}
      footer={
        <>
          <button className="btn btn-secondary" onClick={onClose}>
            Отмена
          </button>
          <button className="btn btn-primary" disabled={busy || note.trim().length < 3} onClick={submit}>
            Подтвердить
          </button>
        </>
      }
    >
      <Field label="Основание решения *" hint="Запишется в журнал аудита">
        <input className="input" value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
    </Dialog>
  );
}

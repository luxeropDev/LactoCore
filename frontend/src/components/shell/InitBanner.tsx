"use client";

import { Info, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";

type Job = { status: string; progress: number; stage: string | null; error: string | null } | null;
type Ready = {
  status: "ready" | "initializing" | "degraded" | "unavailable";
  problems?: string[];
  data?: { has_animals: boolean; initial_import: Job };
  ml?: { state: string; last_training: Job };
};

const PROBLEMS: Record<string, string> = {
  migrations_pending: "миграции базы данных не применены",
  initial_import_failed: "первичный импорт завершился ошибкой (см. журнал worker)",
  no_worker_for_queued_jobs: "фоновый worker не запущен — задачи ждут в очереди",
};

/** Slim status line while the first import / ML training run in the background worker. Polls only while not ready. */
export function InitBanner() {
  const [r, setR] = useState<Ready | null>(null);
  useEffect(() => {
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    let wasImporting = false;
    const tick = async () => {
      try {
        const res = await fetch("/api/health/ready", { cache: "no-store" });
        const d = (await res.json()) as Ready;
        if (stop) return;
        setR(d);
        const imp = d.data?.initial_import;
        const importing = !!imp && (imp.status === "queued" || imp.status === "running");
        if (wasImporting && !importing && d.data?.has_animals) window.location.reload(); // first data just arrived
        wasImporting = importing;
        if (d.status !== "ready") timer = setTimeout(tick, 8000);
      } catch {
        if (!stop) timer = setTimeout(tick, 15000);
      }
    };
    tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, []);
  if (!r || r.status === "ready") return null;
  const imp = r.data?.initial_import;
  const importing = imp && (imp.status === "queued" || imp.status === "running");
  const training = r.ml?.state === "training" ? r.ml.last_training : null;
  let text: string;
  if (r.status === "degraded" || r.status === "unavailable") {
    text = `Требуется внимание администратора: ${(r.problems || []).map((p) => PROBLEMS[p] || p).join("; ") || "сервер недоступен"}.`;
  } else if (importing) {
    text = `Идёт первичная загрузка данных${imp.progress ? ` — ${imp.progress}%` : ""}${imp.stage ? ` · ${imp.stage}` : ""}. Разделы заполнятся автоматически.`;
  } else if (training) {
    text = `ML-модели обучаются в фоне${training.progress ? ` — ${training.progress}%` : ""}. До завершения прогнозы не показываются; остальные разделы работают.`;
  } else return null;
  const warn = r.status !== "initializing";
  return (
    <div role="status" className={`flex items-center gap-2 border-b border-line-soft px-4 py-2 text-[12.5px] sm:px-6 lg:px-8 ${warn ? "bg-warn-soft text-warn" : "bg-surface-2 text-ink-2"}`}>
      {warn ? <Info size={14} className="shrink-0" /> : <Loader2 size={14} className="shrink-0 animate-spin" />}
      <span className="min-w-0">{text}</span>
    </div>
  );
}

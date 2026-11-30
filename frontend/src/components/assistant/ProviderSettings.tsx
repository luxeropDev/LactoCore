"use client";

import { AlertTriangle, Cpu, Globe, PlugZap, RotateCcw, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Pill } from "@/components/ui/Badges";
import { Field } from "@/components/ui/Dialog";
import { Skeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { cx, fmtDateTime } from "@/lib/format";
import { useI18n, msg } from "@/i18n";

type Provider = {
  enabled: boolean;
  mode: "local" | "hybrid" | "external";
  active_mode: "local" | "hybrid" | "external";
  provider_type: string;
  base_url: string;
  model: string;
  key_configured: boolean;
  key_hint: string | null;
  timeout_s: number;
  share: { question: boolean; aggregates: boolean; records: boolean };
  consent: { by: string; at: string | null } | null;
  updated_by: string | null;
  updated_at: string | null;
  last_test: { ok: boolean; at: string; latency_ms: number | null; error: string | null } | null;
  source: "settings" | "environment" | "none";
  share_categories: Record<string, string>;
  secrets_key_configured: boolean;
  allowed_private_hosts: string[];
};

const MODES = [
  { value: "local", label: msg("Локальный"), text: msg("Всё на сервере фермы. Внешние сервисы не вызываются. Режим по умолчанию.") },
  { value: "hybrid", label: msg("Гибридный"), text: msg("Локальный разбор главный; внешняя модель помогает только с непонятыми вопросами и может переформулировать ответ.") },
  { value: "external", label: msg("Внешний"), text: msg("Внешняя модель разбирает каждый вопрос и формулирует ответы. Данные, права, запросы и ML — всё равно локально.") },
] as const;

export function ProviderSettings({ canEdit, summary }: { canEdit: boolean; summary: { mode: string; provider_model: string | null; note: string } }) {
  const { t } = useI18n();
  const toast = useToast();
  const p = useApi<Provider>(canEdit ? "/api/ai/provider" : null);
  const [f, setF] = useState({ enabled: false, mode: "local" as Provider["mode"], base_url: "", model: "", api_key: "", timeout_s: 20, share_question: false, share_aggregates: false, share_records: false, consent: false });
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (p.data)
      setF({ enabled: p.data.enabled, mode: p.data.mode, base_url: p.data.base_url, model: p.data.model, api_key: "", timeout_s: p.data.timeout_s,
             share_question: !!p.data.share.question, share_aggregates: !!p.data.share.aggregates, share_records: !!p.data.share.records, consent: false });
  }, [p.data]);

  if (!canEdit)
    return (
      <div className="card card-pad max-w-3xl space-y-2 text-[13.5px]">
        <div className="flex items-center gap-2">
          {t("Режим ассистента:")}
          <Pill tone={summary.mode === "local" ? "neutral" : "warn"}>{summary.mode === "local" ? t("Локальный") : `${summary.mode} · ${summary.provider_model}`}</Pill>
        </div>
        <p className="text-ink-2">{summary.note}</p>
        <p className="text-ink-3">{t("Настраивает руководитель.")}</p>
      </div>
    );
  if (!p.data) return <Skeleton className="h-64 max-w-3xl" />;
  const d = p.data;
  const sends = f.enabled && f.mode !== "local";

  const save = async () => {
    setBusy("save");
    setErr(null);
    try {
      await api("/api/ai/provider", { method: "PUT", body: { ...f, api_key: f.api_key || null, provider_type: "openai_compatible" } });
      toast({ kind: "success", title: t("Настройки ассистента сохранены") });
      p.reload();
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusy(null);
    }
  };
  const test = async () => {
    setBusy("test");
    try {
      const r = await api<{ ok: boolean; latency_ms: number | null; error: string | null }>("/api/ai/provider/test", { method: "POST" });
      toast({ kind: r.ok ? "success" : "error", title: r.ok ? t("Соединение есть · {latency_ms} мс", { latency_ms: r.latency_ms }) : t("Соединение не установлено"), text: r.ok ? undefined : r.error ?? undefined });
      p.reload();
    } catch (e) {
      toast({ kind: "error", title: t("Ошибка"), text: (e as ApiError).message });
    } finally {
      setBusy(null);
    }
  };
  const reset = async () => {
    setBusy("reset");
    try {
      await api("/api/ai/provider", { method: "DELETE" });
      toast({ kind: "success", title: t("Полностью локальный режим"), text: t("Настройки провайдера и ключ удалены") });
      p.reload();
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="grid max-w-5xl gap-4 lg:grid-cols-[1fr_320px]">
      <div className="card card-pad space-y-4 text-[13.5px]">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-ink-2">{t("Активный режим:")}</span>
          <Pill tone={d.active_mode === "local" ? "neutral" : "warn"}>
            {d.active_mode === "local" ? <Cpu size={11} className="mr-1 inline" /> : <Globe size={11} className="mr-1 inline" />}
            {t(MODES.find((m) => m.value === d.active_mode)?.label ?? "")}
            {d.active_mode !== "local" && ` · ${d.model}`}
          </Pill>
          {d.source === "environment" && <Pill tone="info">{t("задано переменными окружения")}</Pill>}
        </div>

        <fieldset>
          <legend className="mb-1.5 text-[12.5px] text-ink-3">{t("Режим работы")}</legend>
          <div className="grid gap-2 sm:grid-cols-3">
            {MODES.map((m) => (
              <label key={m.value} className={cx("cursor-pointer rounded-xl border px-3 py-2.5", f.mode === m.value ? "border-accent bg-accent-soft" : "border-line hover:border-line-strong")}>
                <input type="radio" name="mode" className="sr-only" checked={f.mode === m.value} onChange={() => setF({ ...f, mode: m.value, enabled: m.value !== "local" })} />
                <div className="font-medium">{t(m.label)}</div>
                <div className="mt-0.5 text-[12px] text-ink-3">{t(m.text)}</div>
              </label>
            ))}
          </div>
        </fieldset>

        <div className={cx("space-y-3", f.mode === "local" && "opacity-60")}>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t("Адрес API (OpenAI-совместимый)")} hint={t("Только HTTPS и публичные адреса. Внутренние хосты — через AI_PROVIDER_ALLOWED_HOSTS.")}>
              <input className="input" value={f.base_url} placeholder="https://api.openai.com/v1" onChange={(e) => setF({ ...f, base_url: e.target.value })} />
            </Field>
            <Field label={t("Модель")}>
              <input className="input" value={f.model} placeholder="gpt-4o-mini" onChange={(e) => setF({ ...f, model: e.target.value })} />
            </Field>
            <Field label={t("Ключ API")} hint={d.key_configured ? t("Сохранён ({key_hint}). Оставьте пустым, чтобы не менять.", { key_hint: d.key_hint }) : d.secrets_key_configured ? t("Хранится только в зашифрованном виде.") : t("Нельзя сохранить: не задан AI_SECRETS_KEY на сервере.")}>
              <input className="input" type="password" autoComplete="off" value={f.api_key} placeholder={d.key_configured ? "••••••••" : "sk-…"} onChange={(e) => setF({ ...f, api_key: e.target.value })} />
            </Field>
            <Field label={t("Тайм-аут, с")}>
              <input className="input w-28" type="number" min={2} max={60} value={f.timeout_s} onChange={(e) => setF({ ...f, timeout_s: Number(e.target.value) })} />
            </Field>
          </div>

          <fieldset className="rounded-xl border border-line p-3">
            <legend className="px-1 text-[12.5px] text-ink-3">{t("Что разрешено передавать провайдеру")}</legend>
            {(["question", "aggregates", "records"] as const).map((k) => (
              <label key={k} className="flex items-start gap-2 py-1">
                <input type="checkbox" className="mt-1" checked={f[`share_${k}`]} onChange={(e) => setF({ ...f, [`share_${k}`]: e.target.checked })} />
                <span>{d.share_categories[k]}</span>
              </label>
            ))}
            <p className="mt-1 text-[12px] text-ink-3">
              {t("Никогда не передаются: пароли, ключи, пользователи, журнал аудита, SQL и схема базы. Ответ внешней модели принимается только если все числа в нём есть в проверенных данных.")}
            </p>
          </fieldset>

          {sends && (
            <label className="flex items-start gap-2 rounded-xl bg-warn-soft px-3 py-2.5 text-[13px]">
              <input type="checkbox" className="mt-1" checked={f.consent} onChange={(e) => setF({ ...f, consent: e.target.checked })} />
              <span>
                <AlertTriangle size={13} className="mr-1 inline text-warn" />
                {t("Я понимаю, что выбранные категории данных фермы будут отправляться внешнему провайдеру ({url}) и обрабатываться по его правилам.", { url: f.base_url || t("адрес не указан") })}
              </span>
            </label>
          )}
        </div>
        {err && <div className="text-[13px] text-crit">{err}</div>}
        <div className="flex flex-wrap gap-2">
          <button className="btn btn-primary" onClick={save} disabled={!!busy}>
            <Save size={14} />{" "}{t("Сохранить")}
          </button>
          <button className="btn btn-secondary" onClick={test} disabled={!!busy || !d.base_url}>
            <PlugZap size={14} />{" "}{t("Проверить соединение")}
          </button>
          <button className="btn btn-ghost" onClick={reset} disabled={!!busy || d.source === "none"}>
            <RotateCcw size={14} />{" "}{t("Сбросить (только локально)")}
          </button>
        </div>
      </div>
      <div className="space-y-4 text-[12.5px]">
        <div className="card card-pad space-y-1.5">
          <h3 className="section-title">{t("Состояние")}</h3>
          <div>{t("Ключ:")}{" "}{d.key_configured ? t("задан ({key_hint})", { key_hint: d.key_hint }) : t("не задан")}</div>
          <div>{t("Шифрование ключа:")}{" "}{d.secrets_key_configured ? t("AI_SECRETS_KEY задан") : t("не настроено")}</div>
          {d.last_test && (
            <div className={d.last_test.ok ? "text-ok" : "text-crit"}>
              {t("Проверка {at}:", { at: fmtDateTime(d.last_test.at) })}{" "}{d.last_test.ok ? t("успешно, {latency_ms} мс", { latency_ms: d.last_test.latency_ms }) : d.last_test.error}
            </div>
          )}
          {d.consent?.at && <div className="text-ink-3">{t("Согласие: {by}, {at}", { by: d.consent.by, at: fmtDateTime(d.consent.at) })}</div>}
          {d.updated_at && <div className="text-ink-3">{t("Изменено: {updated_by}, {updated_at}", { updated_by: d.updated_by, updated_at: fmtDateTime(d.updated_at) })}</div>}
        </div>
        <div className="card card-pad space-y-1.5 text-ink-2">
          <h3 className="section-title">{t("Гарантии")}</h3>
          <p>{t("Права доступа, запросы к базе, ML-модели и проверки качества всегда выполняются локально.")}</p>
          <p>{t("Провайдер может только выбрать тему вопроса из разрешённого списка или переформулировать проверенный ответ.")}</p>
          <p>{t("При ошибке или тайм-ауте провайдера ассистент отвечает локально.")}</p>
        </div>
      </div>
    </div>
  );
}

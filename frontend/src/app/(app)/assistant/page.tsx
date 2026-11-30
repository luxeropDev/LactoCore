"use client";

import { ArrowUp, Cpu, Eraser, Globe, Layers, MessageSquarePlus, Trash2, Wheat } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { AssistantMessage } from "@/components/assistant/AssistantMessage";
import type { Answer, ConversationRow, ConversationView, Msg, Status } from "@/components/assistant/types";
import { Pill } from "@/components/ui/Badges";
import { useApi } from "@/hooks/useApi";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cx, fmtDate, fmtDateTime } from "@/lib/format";

let seq = 0;
const nid = () => `m${++seq}`;

function ModeBadge({ s }: { s: Status | null }) {
  if (!s) return null;
  if (s.mode.active === "local")
    return (
      <Pill tone="neutral" title="Разбор вопроса, запросы к базе и формулировка ответа выполняются на сервере фермы. Данные не покидают систему.">
        <Cpu size={11} className="mr-1 inline" /> Локальный режим
      </Pill>
    );
  const shared = Object.entries(s.mode.share || {})
    .filter(([, v]) => v)
    .map(([k]) => ({ question: "вопрос", aggregates: "агрегаты", records: "записи животных" })[k as "question"]);
  return (
    <Pill tone="warn" title={`Внешнему провайдеру передаются: ${shared.join(", ")}. Данные и права проверяются локально.`}>
      <Globe size={11} className="mr-1 inline" /> {s.mode.active === "hybrid" ? "Гибридный" : "Внешний"} режим · {s.mode.provider_model}
    </Pill>
  );
}

export default function AssistantPage() {
  const { user } = useAuth();
  const statusApi = useApi<Status>("/api/ai/status");
  const status = statusApi.data ?? null;
  const convs = useApi<ConversationRow[]>("/api/ai/conversations");
  const [cid, setCid] = useState<string | null>(null);
  const [ctx, setCtx] = useState<ConversationView["context"] | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadingConv, setLoadingConv] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [msgs.length, busy]);

  const openConversation = useCallback(async (id: string) => {
    setLoadingConv(true);
    try {
      const v = await api<ConversationView>(`/api/ai/conversations/${id}`);
      setCid(v.id);
      setCtx(v.context);
      setMsgs(v.messages.map((m) => ({ id: `s${m.id}`, role: m.role, text: m.content, answer: m.role === "assistant" && m.payload ? (m.payload as Answer) : undefined })));
    } catch (e) {
      setMsgs([{ id: nid(), role: "assistant", text: "", error: (e as ApiError).message }]);
    } finally {
      setLoadingConv(false);
    }
  }, []);

  const newConversation = () => {
    setCid(null);
    setCtx(null);
    setMsgs([]);
    input.current?.focus();
  };

  const ask = async (text: string, skill?: string) => {
    const t = text.trim();
    if (!t || busy) return;
    setQ("");
    setMsgs((m) => [...m, { id: nid(), role: "user", text: skill ? `${t} → вариант выбран` : t }]);
    setBusy(true);
    try {
      const a = await api<Answer>("/api/ai/query", { body: { question: t, conversation_id: cid, skill } });
      setMsgs((m) => [...m, { id: nid(), role: "assistant", text: a.text, answer: a }]);
      if (!cid) convs.reload();
      setCid(a.conversation_id);
      setCtx(a.status === "ok" ? { active: true, skill: a.nlu.skill_title ?? null, subject: null, animal: null, period: a.period ?? null, group: null } : ctx);
    } catch (e) {
      const err = e as ApiError;
      setMsgs((m) => [...m, { id: nid(), role: "assistant", text: "", error: err.status === 429 ? err.message : `Не удалось получить ответ: ${err.message}` }]);
    } finally {
      setBusy(false);
      input.current?.focus();
    }
  };

  const clear = async () => {
    if (!cid) return newConversation();
    await api(`/api/ai/conversations/${cid}/clear`, { method: "POST" });
    setMsgs([]);
    setCtx(null);
    convs.reload();
  };
  const remove = async (id: string) => {
    await api(`/api/ai/conversations/${id}`, { method: "DELETE" });
    if (id === cid) newConversation();
    convs.reload();
  };

  const suggestions = status?.suggestions ?? [];
  return (
    <div className="anim-fade-up grid gap-4 lg:grid-cols-[250px_minmax(0,1fr)] xl:grid-cols-[250px_minmax(0,1fr)_280px]">
      {/* conversations */}
      <aside className="card hidden flex-col overflow-hidden lg:flex lg:h-[calc(100vh-150px)]" aria-label="Диалоги">
        <div className="border-b border-line p-3">
          <button className="btn btn-primary w-full" onClick={newConversation}>
            <MessageSquarePlus size={15} /> Новый диалог
          </button>
        </div>
        <ul className="scroll-thin flex-1 space-y-0.5 overflow-y-auto p-2 text-[13px]">
          {convs.data?.length === 0 && <li className="px-2 py-3 text-ink-3">Диалогов пока нет</li>}
          {convs.data?.map((c) => (
            <li key={c.id} className="group relative">
              <button
                onClick={() => openConversation(c.id)}
                className={cx("w-full rounded-lg px-2.5 py-2 pr-8 text-left transition-colors hover:bg-fill", c.id === cid && "bg-fill text-ink")}
              >
                <div className="line-clamp-2 text-ink-2 group-hover:text-ink">{c.title}</div>
                <div className="mt-0.5 text-[11px] text-ink-3">{c.updated_at ? fmtDateTime(c.updated_at) : ""} · {c.messages} сообщ.</div>
              </button>
              <button className="absolute top-2 right-1.5 hidden rounded p-1 text-ink-3 hover:text-crit group-hover:block" onClick={() => remove(c.id)} aria-label="Удалить диалог">
                <Trash2 size={13} />
              </button>
            </li>
          ))}
        </ul>
      </aside>

      {/* chat */}
      <section className="card flex h-[calc(100vh-150px)] min-w-0 flex-col overflow-hidden" aria-label="Ассистент">
        <header className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3">
          <span className="flex size-8 items-center justify-center rounded-lg bg-accent-soft text-accent">
            <Wheat size={16} />
          </span>
          <div className="min-w-0">
            <div className="text-[14.5px] font-semibold">Аналитик фермы</div>
            <div className="truncate text-[12px] text-ink-3">
              Вопросы о стаде на русском · только чтение · данные на {status ? fmtDate(status.data.as_of) : "…"}
              {status?.data.demo ? " (демо)" : ""}
            </div>
          </div>
          <div className="ml-auto flex items-center gap-1.5">
            <ModeBadge s={status} />
            <button className="btn btn-ghost btn-sm lg:hidden" onClick={newConversation} aria-label="Новый диалог">
              <MessageSquarePlus size={14} />
            </button>
            <button className="btn btn-ghost btn-sm" onClick={clear} disabled={!msgs.length} aria-label="Очистить диалог" title="Очистить диалог и контекст">
              <Eraser size={14} />
            </button>
          </div>
        </header>

        <div className="scroll-thin flex-1 space-y-6 overflow-y-auto px-4 py-5" aria-live="polite">
          {loadingConv && <div className="text-[13px] text-ink-3">Загружаю диалог…</div>}
          {!loadingConv && msgs.length === 0 && (
            <div className="mx-auto max-w-2xl py-4">
              <h2 className="text-[18px] font-semibold tracking-tight">Что посмотреть по ферме?</h2>
              <p className="mt-1.5 text-[13.5px] text-ink-2">
                Ассистент понимает вопросы своими словами и уточнения вроде «а у них?» или «а в прошлом месяце?». Каждый ответ — расчёт по данным
                учёта или сохранённым результатам проверенных моделей, с указанием источника, периода и размера выборки. Записи он не меняет и
                диагнозов не ставит.
              </p>
              <div className="mt-5 grid gap-2 sm:grid-cols-2">
                {suggestions.slice(0, 6).map((s) => (
                  <button key={s} onClick={() => ask(s)} className="rounded-xl border border-line bg-surface px-3.5 py-2.5 text-left text-[13px] text-ink-2 transition-colors hover:border-line-strong hover:text-ink">
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {msgs.map((m) =>
            m.role === "user" ? (
              <div key={m.id} className="flex justify-end">
                <div className="max-w-[80%] rounded-2xl rounded-br-md bg-fill px-4 py-2.5 text-[14px] text-ink">{m.text}</div>
              </div>
            ) : m.answer ? (
              <AssistantMessage key={m.id} a={m.answer} onAsk={ask} />
            ) : (
              <div key={m.id} className="text-[13.5px] text-crit">{m.error || m.text}</div>
            ),
          )}
          {busy && (
            <div className="space-y-2" aria-label="Ответ формируется">
              <div className="text-[12.5px] text-ink-3">Разбираю вопрос, проверяю запрос и считаю по данным…</div>
              <div className="h-3 w-2/3 animate-pulse rounded bg-fill" />
              <div className="h-3 w-1/2 animate-pulse rounded bg-fill" />
            </div>
          )}
          <div ref={end} />
        </div>

        <form
          className="border-t border-line p-3"
          onSubmit={(e) => {
            e.preventDefault();
            ask(q);
          }}
        >
          <div className="flex items-end gap-2 rounded-[14px] border border-line-strong bg-surface p-1.5 focus-within:border-accent">
            <textarea
              ref={input}
              rows={1}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  ask(q);
                }
              }}
              placeholder={cid ? "Уточните или задайте новый вопрос…" : "Например: сравни продуктивность групп за последние 30 дней"}
              className="max-h-32 min-h-[38px] flex-1 resize-none bg-transparent px-2.5 py-2 text-[14px] outline-none placeholder:text-ink-3"
              maxLength={500}
              aria-label="Вопрос ассистенту"
            />
            <button className="btn btn-primary btn-icon" disabled={!q.trim() || busy} aria-label="Отправить">
              <ArrowUp size={17} />
            </button>
          </div>
          <div className="mt-1.5 flex justify-between px-1 text-[11px] text-ink-3">
            <span>Enter — отправить · Shift+Enter — новая строка</span>
            <span className="tnum">{q.length}/500</span>
          </div>
        </form>
      </section>

      {/* context & capabilities */}
      <aside className="hidden space-y-4 xl:block" aria-label="Контекст">
        <div className="card card-pad text-[12.5px]">
          <h3 className="section-title flex items-center gap-1.5"><Layers size={14} /> Контекст диалога</h3>
          {ctx?.active ? (
            <dl className="mt-2 space-y-1 text-ink-2">
              {ctx.skill && <div><dt className="inline text-ink-3">Тема: </dt><dd className="inline">{ctx.skill}</dd></div>}
              {ctx.period && <div><dt className="inline text-ink-3">Период: </dt><dd className="inline">{ctx.period}</dd></div>}
              {ctx.subject && <div><dt className="inline text-ink-3">Выборка: </dt><dd className="inline">{ctx.subject}</dd></div>}
              {ctx.animal && <div><dt className="inline text-ink-3">Животное: </dt><dd className="inline">{ctx.animal}</dd></div>}
              {ctx.group && <div><dt className="inline text-ink-3">Группа: </dt><dd className="inline">{ctx.group}</dd></div>}
              <p className="pt-1 text-ink-3">Уточнения «у них», «эта корова», «тот же период» относятся к последнему ответу. Контекст хранится {status?.limits.context_ttl_minutes ?? 30} мин.</p>
            </dl>
          ) : (
            <p className="mt-2 text-ink-3">Пока пусто. После ответа здесь появится, к чему относятся уточняющие вопросы.</p>
          )}
        </div>
        {status?.models && (
          <div className="card card-pad text-[12.5px]">
            <h3 className="section-title">Модели</h3>
            <ul className="mt-2 space-y-1.5">
              {status.models.map((m) => (
                <li key={m.name} className="flex items-start justify-between gap-2">
                  <span className="text-ink-2">{m.title}</span>
                  <Pill tone={m.state === "deployed" ? "ok" : m.state === "failed_gate" ? "warn" : "neutral"}>
                    {m.state === "deployed" ? `v${m.version}` : m.state === "failed_gate" ? "не прошла проверку" : "нет"}
                  </Pill>
                </li>
              ))}
            </ul>
            <Link href="/ml" className="mt-2 inline-block text-accent hover:underline">ML-платформа →</Link>
          </div>
        )}
        <div className="card card-pad text-[12.5px] text-ink-2">
          <h3 className="section-title mb-2">Как это работает</h3>
          <ul className="list-disc space-y-1 pl-4">
            <li>Вопрос разбирается локально: классификатор намерений, правила, даты, номера животных, группы.</li>
            <li>Строится план запроса из разрешённых наборов данных; он проверяется по правам вашей роли ({user?.roles.join(", ")}) и выполняется только на чтение.</li>
            <li>ML-результаты берутся только у развёрнутых моделей, прошедших проверку качества, с версией и датой.</li>
            <li>Ответ формулируется по данным; факты, расчёты, правила и оценки моделей помечены.</li>
          </ul>
          {status && (
            <p className="mt-2 text-ink-3">
              Локальный разбор: {status.local.nlu.skills} тем, {status.local.nlu.phrases} обучающих фраз.
              {status.mode.active === "local" ? " Внешний провайдер не используется." : ""}
            </p>
          )}
        </div>
      </aside>
    </div>
  );
}

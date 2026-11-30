"use client";

import { ChevronDown, ChevronRight, HelpCircle } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { StatusPill } from "@/components/ui/Badges";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { useApi } from "@/hooks/useApi";
import { cx, fmtDate } from "@/lib/format";
import { useI18n, tData } from "@/i18n";

type ANode = {
  kind: "animal";
  id: number;
  name: string | null;
  inventory_number: string | null;
  inzh: string | null;
  birth_date: string | null;
  breed: string | null;
  status: string;
  status_label: string;
  generation: number;
  truncated?: boolean;
  mother?: GNode;
  father?: GNode;
};
type BNode = { kind: "bull"; id: number; name: string; code: string | null; country: string | null; generation: number };
type UNode = { kind: "unknown"; ref: string | null; generation: number };
type GNode = ANode | BNode | UNode;
type Resp = {
  tree: ANode;
  descendants: (Omit<ANode, "mother" | "father"> & { mother_id: number })[];
  completeness: { by_generation: { generation: number; known: number; possible: number }[]; known: number; of: number; share: number | null };
  note: string;
};

const ROLE = (g: number, side: "m" | "f") => {
  const { t } = useI18n();
  return ((g === 1 ? (side === "m" ? t("Мать") : t("Отец")) : g === 2 ? (side === "m" ? t("Бабушка") : t("Дед")) : side === "m" ? t("Прабабушка ({g})", { g }) : t("Прадед ({g})", { g })));
};

function Node({ n, role, depth }: { n: GNode | undefined; role: string; depth: number }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(depth < 2);
  if (!n || n.kind === "unknown")
    return (
      <div className="flex items-center gap-2 rounded-xl border border-dashed border-line-strong px-3 py-2 text-[12.5px] text-ink-3">
        <HelpCircle size={14} />
        <span>
          {t("{role}: неизвестно", { role })}{n?.kind === "unknown" && n.ref ? t(" (в источнике: «{ref}», не связано)", { ref: n.ref }) : ""}
        </span>
      </div>
    );
  if (n.kind === "bull")
    return (
      <div className="rounded-xl border border-line bg-surface-2 px-3 py-2 text-[13px]">
        <div className="text-[11px] text-ink-3">{t("{role} · бык", { role })}</div>
        <div className="font-medium">{n.name}</div>
        {n.country && <div className="text-[11.5px] text-ink-3">{n.country}</div>}
      </div>
    );
  const hasParents = n.mother || n.father;
  return (
    <div>
      <div className="flex items-stretch gap-1.5">
        {hasParents ? (
          <button className="btn btn-ghost btn-sm btn-icon h-auto shrink-0" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={open ? t("Свернуть предков") : t("Показать предков")}>
            {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          </button>
        ) : (
          <span className="w-[30px] shrink-0" />
        )}
        <Link href={`/animals/${n.id}`} className={cx("min-w-0 flex-1 rounded-xl border px-3 py-2 text-[13px] hover:bg-fill", depth === 0 ? "border-accent/40 bg-accent-soft" : "border-line")}>
          <div className="text-[11px] text-ink-3">{role}</div>
          <div className="flex items-center gap-2">
            <span className="tnum font-medium">№ {n.inventory_number || "—"}</span>
            <span className="truncate text-ink-2">{n.name || t("без клички")}</span>
            <span className="ml-auto">
              <StatusPill status={n.status} label={tData(n.status_label)} />
            </span>
          </div>
          <div className="tnum text-[11.5px] text-ink-3">
            {n.inzh || t("ИНЖ —")}{" "}{t("· р. {birth_date}", { birth_date: fmtDate(n.birth_date) })}
            {n.breed ? ` · ${n.breed}` : ""}
          </div>
        </Link>
      </div>
      {open && hasParents && (
        <div className="mt-1.5 ml-[15px] space-y-1.5 border-l border-line pl-4">
          <Node n={n.mother} role={ROLE(n.generation + 1, "m")} depth={depth + 1} />
          <Node n={n.father} role={ROLE(n.generation + 1, "f")} depth={depth + 1} />
          {n.truncated && <div className="text-[11.5px] text-ink-3">{t("Дальше — откройте паспорт предка")}</div>}
        </div>
      )}
    </div>
  );
}

export function GenealogyTab({ id }: { id: string }) {
  const { t } = useI18n();
  const { data, error, reload } = useApi<Resp>(`/api/animals/${id}/genealogy`);
  if (error) return <ErrorState error={error} retry={reload} />;
  if (!data) return <Skeleton className="h-[360px]" />;
  const kids = data.descendants;
  return (
    <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
      <section className="card card-pad">
        <div className="mb-3 flex items-center justify-between">
          <div className="text-[13px] font-semibold">{t("Предки (до 4 поколений)")}</div>
          <div className="text-[11.5px] text-ink-3">{data.note}</div>
        </div>
        <Node n={data.tree} role={t("Животное")} depth={0} />
      </section>
      <div className="space-y-4">
        <section className="card card-pad">
          <div className="text-[13px] font-semibold">{t("Полнота родословной")}</div>
          <div className="tnum mt-2 text-[24px] font-semibold">
            {data.completeness.known} <span className="text-[13px] font-normal text-ink-3">{t("из {of} предков в 3 поколениях", { of: data.completeness.of })}</span>
          </div>
          <ul className="mt-2 space-y-1.5 text-[12.5px]">
            {data.completeness.by_generation.map((g) => (
              <li key={g.generation} className="grid grid-cols-[110px_1fr_48px] items-center gap-2">
                <span className="text-ink-2">{g.generation === 1 ? t("Родители") : g.generation === 2 ? t("Деды/бабушки") : t("Прадеды")}</span>
                <span className="track h-1.5">
                  <span className="bar-fill block h-full" style={{ width: `${g.possible ? (100 * g.known) / g.possible : 0}%` }} />
                </span>
                <span className="tnum text-right text-ink-3">
                  {g.known}/{g.possible}
                </span>
              </li>
            ))}
          </ul>
          <div className="mt-2 text-[11.5px] text-ink-3">{t("Проверка родства перед осеменением учитывает только известные связи; неполная родословная не означает отсутствия родства.")}</div>
        </section>
        <section className="card card-pad">
          <div className="text-[13px] font-semibold">{t("Потомки в реестре ({length})", { length: kids.length })}</div>
          {kids.length === 0 ? (
            <div className="mt-2 text-[13px] text-ink-3">{t("Потомков в реестре нет.")}</div>
          ) : (
            <ul className="mt-2 space-y-1.5">
              {kids.map((k) => (
                <li key={k.id}>
                  <Link href={`/animals/${k.id}`} className={cx("flex items-center gap-2 rounded-xl border border-line px-3 py-2 text-[13px] hover:bg-fill", k.generation === 2 && "ml-5")}>
                    <span className="text-[11px] text-ink-3">{k.generation === 1 ? t("дочь/сын") : t("внук(чка)")}</span>
                    <span className="tnum font-medium">№ {k.inventory_number || "—"}</span>
                    <span className="truncate text-ink-2">{k.name || t("без клички")}</span>
                    <span className="tnum ml-auto text-[11.5px] text-ink-3">{fmtDate(k.birth_date)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

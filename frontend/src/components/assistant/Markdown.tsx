"use client";

import { Fragment } from "react";

/**
 * Minimal, safe Markdown for assistant answers: paragraphs, **bold**, _italic_, "- " lists,
 * "> " notes and pipe tables. Everything is rendered as React text nodes — no HTML injection.
 */
function inline(s: string, key: string) {
  const out: React.ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|_[^_]+_)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(s))) {
    if (m.index > last) out.push(s.slice(last, m.index));
    const t = m[0];
    out.push(t.startsWith("**") ? <strong key={`${key}-${i++}`} className="font-semibold text-ink">{t.slice(2, -2)}</strong> : <em key={`${key}-${i++}`} className="text-ink-2">{t.slice(1, -1)}</em>);
    last = m.index + t.length;
  }
  if (last < s.length) out.push(s.slice(last));
  return out;
}

export function Markdown({ text, hideTables = false }: { text: string; hideTables?: boolean }) {
  const blocks = text.split(/\n{2,}/);
  return (
    <div className="space-y-2.5 text-[14px] leading-relaxed text-ink">
      {blocks.map((b, bi) => {
        const lines = b.split("\n");
        if (lines.length > 1 && !lines[0].startsWith("- ") && lines.slice(1).every((l) => l.startsWith("- "))) {
          return (
            <div key={bi}>
              <p className="mb-1">{inline(lines[0], `${bi}h`)}</p>
              <ul className="list-disc space-y-1 pl-5 marker:text-ink-3">
                {lines.slice(1).map((l, li) => (
                  <li key={li}>{inline(l.slice(2), `${bi}-${li}`)}</li>
                ))}
              </ul>
            </div>
          );
        }
        if (lines.every((l) => l.startsWith("- "))) {
          return (
            <ul key={bi} className="list-disc space-y-1 pl-5 marker:text-ink-3">
              {lines.map((l, li) => (
                <li key={li}>{inline(l.slice(2), `${bi}-${li}`)}</li>
              ))}
            </ul>
          );
        }
        if (lines.every((l) => l.startsWith("> "))) {
          return (
            <div key={bi} className="space-y-1 border-l-2 border-line-strong pl-3 text-[12.5px] text-ink-2">
              {lines.map((l, li) => (
                <p key={li}>{inline(l.slice(2), `${bi}-${li}`)}</p>
              ))}
            </div>
          );
        }
        const tableStart = lines.findIndex((l) => l.startsWith("| "));
        if (tableStart >= 0 && lines[tableStart + 1]?.startsWith("|---")) {
          if (hideTables) return null; // the same table (with its title) is rendered as an interactive block
          const cells = (l: string) => l.slice(1, -1).split("|").map((c) => c.trim());
          const head = cells(lines[tableStart]);
          const rows = lines.slice(tableStart + 2).filter((l) => l.startsWith("|"));
          const tail = lines.slice(tableStart + 2).filter((l) => !l.startsWith("|") && l.trim());
          return (
            <Fragment key={bi}>
              {tableStart > 0 && <p>{inline(lines.slice(0, tableStart).join(" "), `${bi}h`)}</p>}
              <div className="scroll-thin overflow-x-auto rounded-xl border border-line">
                <table className="table dense">
                  <thead>
                    <tr>{head.map((h) => <th key={h}>{h}</th>)}</tr>
                  </thead>
                  <tbody>
                    {rows.map((r, ri) => (
                      <tr key={ri}>{cells(r).map((c, ci) => <td key={ci} className="tnum">{c}</td>)}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {tail.map((t, ti) => <p key={ti} className="text-[12.5px] text-ink-3">{inline(t, `${bi}t${ti}`)}</p>)}
            </Fragment>
          );
        }
        return (
          <p key={bi}>
            {lines.map((l, li) => (
              <Fragment key={li}>
                {li > 0 && <br />}
                {inline(l, `${bi}-${li}`)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}

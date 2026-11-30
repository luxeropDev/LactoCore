#!/usr/bin/env node
/**
 * Localization consistency check (run by `npm run i18n:check` and in CI).
 *
 * Russian is the source language: message ids are the Russian strings passed to t()/msg() or used as
 * values of msgMap({...}). This script parses every .ts/.tsx file under src/ with the TypeScript compiler and
 *   1. collects all message ids,
 *   2. fails if an id has no Kazakh translation in src/i18n/locales/kk.json (missing key),
 *   3. fails if kk.json contains ids that the code no longer uses (stale key),
 *   4. fails if a translation drops or invents an {placeholder},
 *   5. fails if a Russian string literal / JSX text is rendered without going through the i18n layer.
 *      Intentional exceptions (data values sent to the API, comparisons, workbook sheet names) are recognised
 *      structurally or marked with a `// i18n-ignore` comment on the same line.
 *
 * Usage: node scripts/i18n-check.mjs [--json]   (exit code 1 on any problem)
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = join(root, "src");
const kk = JSON.parse(readFileSync(join(src, "i18n/locales/kk.json"), "utf8"));
const CYR = /[А-Яа-яЁё]/;

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.(ts|tsx)$/.test(name) && !p.includes(`${join("src", "i18n")}`)) out.push(p);
  }
  return out;
}

const ids = new Map(); // id -> first location
const raw = []; // untranslated literals
const CMP = new Set([ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken]);
const VALUE_ATTRS = new Set(["value", "key", "href", "id", "name", "type", "htmlFor", "defaultValue"]);
const VALUE_PROPS = new Set(["value", "key", "query", "q", "code", "href", "id", "field", "kind", "status", "sheet"]);

for (const file of walk(src)) {
  const text = readFileSync(file, "utf8");
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const lines = text.split("\n");
  const loc = (n) => `${relative(root, file)}:${sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1}`;
  const ignored = (n) => lines[sf.getLineAndCharacterOfPosition(n.getStart(sf)).line].includes("i18n-ignore");
  const add = (s, n) => ids.has(s) || ids.set(s, loc(n));

  const isI18nCall = (n) => ts.isCallExpression(n) && ts.isIdentifier(n.expression) && ["t", "msg", "translate"].includes(n.expression.text);
  const inMsgMap = (n) => {
    for (let p = n.parent; p; p = p.parent) {
      if (ts.isCallExpression(p) && ts.isIdentifier(p.expression) && p.expression.text === "msgMap") return true;
      if (ts.isFunctionLike(p) || ts.isSourceFile(p)) return false;
    }
    return false;
  };
  const exempt = (n) => {
    const p = n.parent;
    if (!p || ignored(n)) return true;
    if (ts.isImportDeclaration(p) || ts.isLiteralTypeNode(p) || ts.isCaseClause(p)) return true;
    if (ts.isPropertyAssignment(p) && (p.name === n || (ts.isIdentifier(p.name) && VALUE_PROPS.has(p.name.text)))) return true;
    if (ts.isBinaryExpression(p) && CMP.has(p.operatorToken.kind)) return true;
    if (ts.isElementAccessExpression(p) && p.argumentExpression === n) return true;
    if (ts.isJsxAttribute(p) && VALUE_ATTRS.has(p.name.getText(sf))) return true;
    if (ts.isCallExpression(p) && ts.isPropertyAccessExpression(p.expression) && ["includes", "startsWith", "test", "replace", "split", "warn", "log"].includes(p.expression.name.text)) return true;
    return false;
  };

  const visit = (n) => {
    if (isI18nCall(n)) {
      const a = n.arguments[n.expression.text === "translate" ? 1 : 0];
      if (a && (ts.isStringLiteral(a) || ts.isNoSubstitutionTemplateLiteral(a))) add(a.text, a);
      else if (a && ts.isCallExpression(a) && ts.isIdentifier(a.expression) && a.expression.text === "msg") visit(a);
      // the remaining arguments (vars) may still contain literals
      n.arguments.slice(1).forEach(visit);
      return;
    }
    if ((ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) && CYR.test(n.text)) {
      if (inMsgMap(n) && !(ts.isPropertyAssignment(n.parent) && n.parent.name === n)) add(n.text, n);
      else if (!exempt(n)) raw.push(`${loc(n)}  "${n.text.slice(0, 70)}"`);
      return;
    }
    if (ts.isTemplateExpression(n) && [n.head, ...n.templateSpans.map((s) => s.literal)].some((p) => CYR.test(p.text)) && !ignored(n)) {
      raw.push(`${loc(n)}  \`${n.getText(sf).slice(0, 70)}\``);
    }
    if (ts.isJsxText(n) && CYR.test(n.text) && !ignored(n)) raw.push(`${loc(n)}  <jsx> ${n.text.trim().slice(0, 70)}`);
    ts.forEachChild(n, visit);
  };
  visit(sf);
}

const placeholders = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(",");
const missing = [...ids].filter(([id]) => !kk[id]).map(([id, where]) => `${where}  ${JSON.stringify(id)}`);
const stale = Object.keys(kk).filter((id) => !ids.has(id) && !id.startsWith("@data:"));
const badVars = Object.entries(kk)
  .filter(([id, tr]) => !id.startsWith("@data:") && placeholders(id) !== placeholders(tr))
  .map(([id, tr]) => `${JSON.stringify(id)} → ${JSON.stringify(tr)}`);
const empty = Object.entries(kk).filter(([, tr]) => !String(tr).trim()).map(([id]) => id);

const report = { ids: ids.size, translated: ids.size - missing.length, missing, stale, placeholders: badVars, empty, untranslated_literals: raw };
if (process.argv.includes("--json")) console.log(JSON.stringify(report, null, 2));
else {
  console.log(`i18n: ${ids.size} message ids, ${ids.size - missing.length} translated to Kazakh (kk.json: ${Object.keys(kk).length} entries)`);
  const section = (title, list) => list.length && console.log(`\n${title} (${list.length}):\n  ` + list.slice(0, 60).join("\n  ") + (list.length > 60 ? `\n  … ${list.length - 60} more` : ""));
  section("Missing Kazakh translations", missing);
  section("Stale kk.json entries (not used in code)", stale);
  section("Placeholder mismatch", badVars);
  section("Empty translations", empty);
  section("Russian text rendered without t()/msg()", raw);
}
const failed = missing.length || stale.length || badVars.length || empty.length || raw.length;
if (failed) {
  console.error("\ni18n check FAILED");
  process.exit(1);
}
console.log("i18n check passed");

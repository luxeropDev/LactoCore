/**
 * Unit tests of the localization core (src/i18n/core.ts) — no extra dependencies:
 * the real TypeScript module is transpiled with the project's `typescript` package and evaluated in a sandbox.
 * Run: npm test   (node --test)
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import ts from "typescript";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const dir = join(root, "src/i18n");

function loadCore() {
  const src = readFileSync(join(dir, "core.ts"), "utf8");
  const { outputText } = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true } });
  const mod = { exports: {} };
  const req = (p) => (p.endsWith(".json") ? JSON.parse(readFileSync(join(dir, p), "utf8")) : createRequire(import.meta.url)(p));
  vm.runInNewContext(outputText, { module: mod, exports: mod.exports, require: req, process: { env: { NODE_ENV: "production" } }, console, Intl, Proxy, Reflect });
  return mod.exports;
}

const kk = JSON.parse(readFileSync(join(dir, "locales/kk.json"), "utf8"));
const core = loadCore();

test("Russian is the source language: ids are returned as-is", () => {
  assert.equal(core.translate("ru", "Реестр животных"), "Реестр животных");
});

test("Kazakh translation and interpolation", () => {
  assert.equal(core.translate("kk", "Реестр животных"), "Жануарлар тізілімі");
  assert.equal(core.translate("kk", "Выбрано {length}", { length: 3 }), "Таңдалды: 3");
  assert.equal(core.translate("ru", "Выбрано {length}", { length: 3 }), "Выбрано 3");
});

test("missing translation falls back to the Russian source (never empty, never throws)", () => {
  assert.equal(core.translate("kk", "Строка, которой нет в словаре"), "Строка, которой нет в словаре");
  assert.equal(core.translate("kk", "Нет {x} в словаре", { x: 1 }), "Нет 1 в словаре");
});

test("global t() and msgMap follow the current language", () => {
  const labels = core.msgMap({ active: "В стаде", sold: "Продана" });
  core.setCurrentLang("ru");
  assert.equal(core.t("Поиск"), "Поиск");
  assert.equal(labels.active, "В стаде");
  core.setCurrentLang("kk");
  assert.equal(core.t("Поиск"), "Іздеу");
  assert.equal(labels.active, "Табында");
  assert.deepEqual(Object.values(labels), ["Табында", "Сатылды"]);
  core.setCurrentLang("ru");
});

test("tData translates reference data and leaves unknown values (names, numbers) untouched", () => {
  assert.equal(core.tData("Сухостой", "kk"), "Суалу кезеңі");
  assert.equal(core.tData("Голштинская", "kk"), "Голштин");
  assert.equal(core.tData("Зорька", "kk"), "Зорька");
  assert.equal(core.tData("Сухостой", "ru"), "Сухостой");
  assert.equal(core.tData(null, "kk"), "");
});

test("language validation and locale mapping", () => {
  assert.equal(core.isLang("kk"), true);
  assert.equal(core.isLang("ru"), true);
  assert.equal(core.isLang("en"), false);
  assert.equal(core.isLang(undefined), false);
  assert.equal(core.intlLocale("kk"), "kk-KZ");
  assert.equal(core.intlLocale("ru"), "ru-RU");
  assert.equal(core.LANG_COOKIE, "lactocore_lang");
});

test("dictionary is complete and well-formed", () => {
  for (const [id, tr] of Object.entries(kk)) {
    assert.ok(String(tr).trim(), `empty translation for ${id}`);
    const ph = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(",");
    assert.equal(ph(tr), ph(id), `placeholders differ: ${id}`);
  }
  // Kazakh-specific letters must be present somewhere (guards against an accidental Russian copy of the dictionary)
  assert.match(Object.values(kk).join(" "), /[әғқңөұүһі]/);
});

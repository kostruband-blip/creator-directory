/**
 * Блокер №2: фильтр цены unknown в интерфейсе (ui-template.mjs).
 *
 * Проверяет, что priceFilter() использует точное сравнение категории
 * (pr === 'all' || card.dataset.price === pr) вместо бинарной ветки
 * free/paid, которая ошибочно включала unknown в категорию paid.
 *
 * Сценарии:
 * - all → все карточки;
 * - free → только free;
 * - freemium → только freemium;
 * - paid → только paid;
 * - unknown → только unknown (не показывает paid);
 * - paid не показывает unknown;
 * - freemium не попадает в free;
 * - карточка с отсутствующим/некорректным data-price не попадает в
 *   конкретные категории;
 * - all не теряет карточки с неизвестной категорией.
 */

import test from "node:test";
import assert from "node:assert/strict";
import { priceFilter, SCRIPT, PRICES } from "../scripts/ui-template.mjs";

const FILTERS = ["all", "free", "freemium", "paid", "unknown"];

function card(price) {
  return { dataset: { price: price === undefined ? "" : price } };
}

test("фильтр all показывает все карточки, включая неизвестные категории", () => {
  for (const p of FILTERS) {
    assert.equal(priceFilter(card(p), "all"), true);
  }
  // Отсутствующий data-price тоже показывается в all (не теряются).
  assert.equal(priceFilter(card(undefined), "all"), true);
});

test("free показывает только free", () => {
  assert.equal(priceFilter(card("free"), "free"), true);
  for (const p of ["freemium", "paid", "unknown", ""]) {
    assert.equal(priceFilter(card(p), "free"), false);
  }
});

test("freemium показывает только freemium", () => {
  assert.equal(priceFilter(card("freemium"), "freemium"), true);
  for (const p of ["free", "paid", "unknown", ""]) {
    assert.equal(priceFilter(card(p), "freemium"), false);
  }
});

test("paid показывает только paid", () => {
  assert.equal(priceFilter(card("paid"), "paid"), true);
  for (const p of ["free", "freemium", "unknown", ""]) {
    assert.equal(priceFilter(card(p), "paid"), false);
  }
});

test("unknown показывает только unknown (не paid)", () => {
  assert.equal(priceFilter(card("unknown"), "unknown"), true);
  for (const p of ["free", "freemium", "paid", ""]) {
    assert.equal(priceFilter(card(p), "unknown"), false);
  }
});

test("unknown не показывает paid и наоборот", () => {
  assert.equal(priceFilter(card("paid"), "unknown"), false);
  assert.equal(priceFilter(card("unknown"), "paid"), false);
});

test("freemium не попадает в free", () => {
  assert.equal(priceFilter(card("freemium"), "free"), false);
});

test("карточка без data-price не попадает в конкретные категории", () => {
  for (const pr of ["free", "freemium", "paid", "unknown"]) {
    assert.equal(priceFilter(card(undefined), pr), false);
    assert.equal(priceFilter(card(""), pr), false);
  }
});

test("категории фильтра и data-price совпадают", () => {
  // Все значения фильтра и data-price используют одинаковые идентификаторы.
  const keys = Object.keys(PRICES);
  for (const k of keys) {
    assert.equal(priceFilter(card(k), k), true);
  }
});

test("SCRIPT использует priceFilter без бинарной ветки free/paid", () => {
  // Браузерный код вызывает priceFilter(c,pr) — единая логика фильтра.
  assert.match(SCRIPT, /priceFilter\(c,pr\)/);
  // Старая бинарная ветка удалена: нет условия pr==='free'?....
  assert.doesNotMatch(SCRIPT, /pr==='free'\?/);
  // Точное сравнение категории включено в встраиваемую функцию.
  assert.match(SCRIPT, /dataset\.price\s*===\s*pr/);
});

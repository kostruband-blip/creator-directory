// Сквозной проброс сохранённого семантического вердикта в экспорт (без новой оценки модели).
//
// Источник истины — канонический semantic-assessments.json текущего run:
// { assessments: { <claimId>: { verdict, reason } } }. Сопоставление только по id факта.
// Единый контракт значений (парная реализация: research/semantic_verdict_contract.py):
//   канонические: "entailed", "inconclusive", "contradicted";
//   устаревший алиас на чтении: "insufficient" → "inconclusive";
//   "not_provided" — только вход «вердикта нет», в файл не пишется.
// Перед сравнением значение обрезается и приводится к нижнему регистру.
//
// - Вердикт есть и допустим → передаётся в факт как semanticAssessment.
// - "inconclusive" допустим, но не допускает публикацию (классификатор и verifyClaim его не принимают).
// - Вердикт есть, но недопустим → диагностика в stderr; в факт передаётся INVALID_MARKER (допуска нет).
// - Вердикта нет → поле не ставится; штатный fallback в классификаторе. Отсутствующий вердикт
//   НЕ превращается в "inconclusive" или "insufficient".
// - Файл принадлежит другому run_id → все факты получают INVALID_MARKER (старые вердикты не переносятся).
// - Поле на самом факте расходится с каноническим вердиктом → канонический побеждает,
//   в stderr пишутся только id факта и оба значения (без текста утверждения).

import fs from "node:fs";
import path from "node:path";

export const VALID_SEMANTIC_VERDICTS = Object.freeze(["entailed", "inconclusive", "contradicted"]);
export const LEGACY_VERDICT_ALIASES = Object.freeze({ insufficient: "inconclusive" });
export const INVALID_MARKER = "invalid_canonical_verdict";
export const NOT_PROVIDED = "not_provided";
const MAX_LOGGED_VALUE = 40;

// Каноническое значение или null (недопустимо / не строка / пусто).
export function normalizeSemanticVerdict(value) {
  if (typeof value !== "string") return null;
  const v = value.trim().toLowerCase();
  const canonical = LEGACY_VERDICT_ALIASES[v] ?? v;
  return VALID_SEMANTIC_VERDICTS.includes(canonical) ? canonical : null;
}

// Файл с run_id, отличным от каталога запуска, не принадлежит этому run. Отсутствующий run_id
// допускается (как в editorial_writer.py): старый отчёт без поля читается по прежней схеме.
export function isForeignRunFile(data, runDir) {
  if (!data || typeof data !== "object") return false;
  const rid = data.run_id;
  return rid !== undefined && rid !== null && rid !== path.basename(runDir);
}

function loggedValue(value) {
  return JSON.stringify(String(value).slice(0, MAX_LOGGED_VALUE));
}

// Читает канонический файл run. Возвращает { verdicts: Map, invalid: Map, mixedRun: boolean }.
// Ошибка чтения/разбора → пустые карты (все факты уйдут на fallback), диагностика в warn.
export function loadCanonicalVerdicts(runDir, { warn = console.error } = {}) {
  const result = { verdicts: new Map(), invalid: new Map(), mixedRun: false };
  const file = path.join(runDir, "semantic-assessments.json");
  if (!fs.existsSync(file)) return result;
  let data;
  try {
    data = JSON.parse(fs.readFileSync(file, "utf8"));
  } catch (err) {
    warn(`SEMANTIC_VERDICT_FILE_UNREADABLE run=${path.basename(runDir)} error=${err.name}`);
    return result;
  }
  if (isForeignRunFile(data, runDir)) {
    warn(`SEMANTIC_VERDICT_MIXED_RUN run=${path.basename(runDir)}`);
    result.mixedRun = true;
    return result;
  }
  const assessments = data && typeof data === "object" ? data.assessments : null;
  if (!assessments || typeof assessments !== "object") return result;
  for (const [id, entry] of Object.entries(assessments)) {
    const raw = entry && typeof entry === "object" ? entry.verdict : undefined;
    if (raw === undefined || raw === null) continue; // вердикта нет — не подменяем
    const verdict = normalizeSemanticVerdict(raw);
    if (verdict) {
      result.verdicts.set(id, verdict);
    } else {
      result.invalid.set(id, String(raw));
    }
  }
  return result;
}

// Возвращает объект с полем semanticAssessment или пустой объект (поле не ставится).
export function semanticFactFields(claimId, canonical, factField, { warn = console.error } = {}) {
  if (canonical.mixedRun) {
    warn(`SEMANTIC_VERDICT_MIXED_RUN claim=${claimId}`);
    return { semanticAssessment: INVALID_MARKER };
  }
  if (canonical.invalid.has(claimId)) {
    warn(`SEMANTIC_VERDICT_INVALID claim=${claimId} value=${loggedValue(canonical.invalid.get(claimId))}`);
    return { semanticAssessment: INVALID_MARKER };
  }
  const canonVerdict = canonical.verdicts.get(claimId);
  const factRaw = factField === undefined || factField === null ? null : String(factField);
  const factVerdict = factRaw === null ? null : normalizeSemanticVerdict(factRaw);
  if (canonVerdict === undefined) {
    // Канонического вердикта нет: берём вердикт с факта только если он допустим.
    return factVerdict ? { semanticAssessment: factVerdict } : {};
  }
  if (factRaw !== null && factVerdict !== canonVerdict) {
    warn(`SEMANTIC_VERDICT_CONFLICT claim=${claimId} canonical=${canonVerdict} fact=${loggedValue(factRaw)}`);
  }
  return { semanticAssessment: canonVerdict };
}

// Значение для verifyClaim (review-saved-publication.mjs, run-draft-pipeline.mjs).
// Чужой run или отсутствующий вердикт → "not_provided". Недопустимое значение не нормализуется
// и передаётся как есть: verifyClaim его отвергает (fail-closed, как и раньше).
export function verdictForVerifyClaim(data, runDir, claimId) {
  if (isForeignRunFile(data, runDir)) return NOT_PROVIDED;
  const raw = data?.assessments?.[claimId]?.verdict;
  if (raw === undefined || raw === null) return NOT_PROVIDED;
  const verdict = normalizeSemanticVerdict(raw);
  return verdict ?? String(raw).trim().toLowerCase();
}

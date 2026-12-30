// Сквозной проброс сохранённого семантического вердикта в экспорт (без новой оценки модели).
//
// Источник истины — канонический semantic-assessments.json текущего run:
// { assessments: { <claimId>: { verdict, reason } } }. Сопоставление только по id факта.
// Допустимые значения: "entailed", "contradicted", "insufficient".
//
// - Вердикт есть и допустим → передаётся в факт как semanticAssessment.
// - Вердикт есть, но недопустим → диагностика в stderr; в факт передаётся INVALID_MARKER,
//   который _claim_is_admissible() не принимает (безопасный fallback, допуска нет).
// - Вердикта нет → поле не ставится; _claim_is_admissible() применяет свой fallback.
//   Отсутствующий вердикт НЕ превращается в "insufficient".
// - Поле на самом факте расходится с каноническим вердиктом → канонический побеждает,
//   в stderr пишутся только id факта и оба значения (без текста утверждения).

import fs from "node:fs";
import path from "node:path";

export const VALID_SEMANTIC_VERDICTS = Object.freeze(["entailed", "contradicted", "insufficient"]);
export const INVALID_MARKER = "invalid_canonical_verdict";
const MAX_LOGGED_VALUE = 40;

function normalizeVerdict(value) {
  return typeof value === "string" ? value.trim().toLowerCase() : null;
}

function loggedValue(value) {
  return JSON.stringify(String(value).slice(0, MAX_LOGGED_VALUE));
}

// Читает канонический файл run. Возвращает { verdicts: Map, invalid: Map }.
// Ошибка чтения/разбора → пустые карты (все факты уйдут на fallback), диагностика в warn.
export function loadCanonicalVerdicts(runDir, { warn = console.error } = {}) {
  const result = { verdicts: new Map(), invalid: new Map() };
  const file = path.join(runDir, "semantic-assessments.json");
  if (!fs.existsSync(file)) return result;
  let data;
  try {
    data = JSON.parse(fs.readFileSync(file, "utf8"));
  } catch (err) {
    warn(`SEMANTIC_VERDICT_FILE_UNREADABLE run=${path.basename(runDir)} error=${err.name}`);
    return result;
  }
  const assessments = data && typeof data === "object" ? data.assessments : null;
  if (!assessments || typeof assessments !== "object") return result;
  for (const [id, entry] of Object.entries(assessments)) {
    const raw = entry && typeof entry === "object" ? entry.verdict : undefined;
    if (raw === undefined || raw === null) continue; // вердикта нет — не подменяем
    const verdict = normalizeVerdict(raw);
    if (VALID_SEMANTIC_VERDICTS.includes(verdict)) {
      result.verdicts.set(id, verdict);
    } else {
      result.invalid.set(id, String(raw));
    }
  }
  return result;
}

// Возвращает объект с полем semanticAssessment или пустой объект (поле не ставится).
export function semanticFactFields(claimId, canonical, factField, { warn = console.error } = {}) {
  if (canonical.invalid.has(claimId)) {
    warn(`SEMANTIC_VERDICT_INVALID claim=${claimId} value=${loggedValue(canonical.invalid.get(claimId))}`);
    return { semanticAssessment: INVALID_MARKER };
  }
  const canonVerdict = canonical.verdicts.get(claimId);
  const factVerdict = factField === undefined || factField === null ? null : normalizeVerdict(String(factField));
  if (canonVerdict === undefined) {
    // Канонического вердикта нет: берём вердикт с факта только если он допустим.
    return VALID_SEMANTIC_VERDICTS.includes(factVerdict) ? { semanticAssessment: factVerdict } : {};
  }
  if (factVerdict !== null && factVerdict !== canonVerdict) {
    warn(`SEMANTIC_VERDICT_CONFLICT claim=${claimId} canonical=${canonVerdict} fact=${loggedValue(factVerdict)}`);
  }
  return { semanticAssessment: canonVerdict };
}

// Отбор claims для экспорта и драфта. Вынесено в отдельный модуль, чтобы
// тестировать без запуска скриптов верхнего уровня.
//
// Единый источник доверия: `python3 -m research.source_materials <run>` →
// trusted_claim_ids. Тем же вызовом пользуется review-saved-publication.mjs,
// поэтому драфт-пайплайн, editorial_writer.py и экспорт работают на одном наборе.
import { spawnSync } from "node:child_process";
import path from "node:path";
import { defaultPython } from "./python-interpreter.mjs";

// Экспорт: факт попадает в dataset только если claim повторно проверен и
// его статус supported после повторной проверки (revalidatedIds уже содержит
// только supported-claims). Никаких условий «пока не отклонён» — это fail-open.
export function selectRevalidatedFacts({ supportedIds, claimMap, revalidatedIds }) {
  const out = [];
  for (const id of supportedIds) {
    const claim = claimMap.get(id);
    if (claim && revalidatedIds.has(claim.id)) out.push(claim);
  }
  return out;
}

// Драфт: AUTO_APPROVED строится только из supported-claims, которые входят в
// доверенный набор. Недоверенные claims сюда не попадают.
export function selectTrustedSupportedClaims(checked, trustedIds) {
  const trusted = trustedIds instanceof Set ? trustedIds : new Set(trustedIds);
  return checked
    .filter((r) => r.claim.status === "supported" && trusted.has(r.claim.id))
    .map((r) => r.claim);
}

// Возвращает:
//   null  — технический сбой проверки доверия (запуск, ненулевой exit, пустой stdout,
//           невалидный JSON, не-массив или не-строковые элементы). Вызывающий обязан
//           перевести кандидата в карантин trust_check_failed; null нельзя превращать в [].
//   []    — успешная проверка без доверенных claim (штатный путь, без trust_check_failed).
//   [...] — список доверенных ID.
export function loadTrustedClaimIds(runDir, { python = defaultPython(), project } = {}) {
  const cwd = project ?? path.resolve(import.meta.dirname, "..");
  const proc = spawnSync(python, ["-m", "research.source_materials", runDir], {
    cwd, encoding: "utf8", env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" },
  });
  if (proc.status !== 0 || typeof proc.stdout !== "string" || proc.stdout.trim() === "") return null;
  let ids;
  try {
    ids = JSON.parse(proc.stdout).trusted_claim_ids;
  } catch {
    return null;
  }
  if (!Array.isArray(ids) || !ids.every((x) => typeof x === "string")) return null;
  return ids;
}

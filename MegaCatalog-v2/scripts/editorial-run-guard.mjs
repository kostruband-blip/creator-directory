// Защита editorial.json от устаревших и чужих результатов (см. run-draft-pipeline.mjs).
//
// Состояния файла:
//   absent   — файла нет;
//   legacy   — файл есть, но ключ run_id отсутствует или равен null (создан до введения run_id):
//              переименовывается в editorial.json.stale-<ts> и регенерируется для текущего run_id;
//   ok       — run_id — непустая строка;
//   invalid  — битый JSON или run_id невалидного типа ("", число, объект, массив): жёсткий отказ.
//
// Жёсткий отказ (без регенерации): invalid, run_id другого запуска, сбой нового вызова
// редактора. Старый файл при сбое не возвращается: он уже изолирован переименованием.

import fs from "node:fs";
import path from "node:path";

export function readEditorialState(edPath) {
  if (!fs.existsSync(edPath)) return { state: "absent" };
  let parsed;
  try {
    parsed = JSON.parse(fs.readFileSync(edPath, "utf8"));
  } catch (e) {
    return { state: "invalid", reason: `unreadable JSON (${e.name})` };
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    return { state: "invalid", reason: "not an object" };
  }
  const runId = parsed.run_id;
  if (runId === undefined || runId === null) return { state: "legacy" };
  if (typeof runId === "string" && runId.trim() !== "") return { state: "ok", runId };
  return { state: "invalid", reason: `run_id has invalid value (${JSON.stringify(runId)})` };
}

// runWriter() -> результат spawnSync: { error, signal, status }.
export function ensureCurrentEditorial({ edPath, runDir, latest, rewrite = false, runWriter, now = () => Date.now() }) {
  const before = readEditorialState(edPath);
  if (before.state === "invalid") return { ok: false, reason: `editorial.json ${before.reason}` };
  if (before.state === "ok" && before.runId !== latest) {
    return { ok: false, reason: `run_id mismatch (file=${before.runId}, current=${latest})` };
  }
  if (before.state === "absent" || before.state === "legacy" || rewrite) {
    if (before.state !== "absent") {
      fs.renameSync(edPath, path.join(runDir, `editorial.json.stale-${now()}`));
    }
    const r = runWriter();
    if (r.error) return { ok: false, reason: `editorial writer failed to start: ${r.error.message}` };
    if (r.signal) return { ok: false, reason: `editorial writer terminated by signal: ${r.signal}` };
    if (r.status !== 0) return { ok: false, reason: `editorial writer exited with status ${r.status}` };
  }
  const after = readEditorialState(edPath);
  if (after.state !== "ok") return { ok: false, reason: `editorial.json not produced with valid run_id (${after.state})` };
  if (after.runId !== latest) return { ok: false, reason: `run_id mismatch after regeneration (file=${after.runId}, current=${latest})` };
  return { ok: true };
}

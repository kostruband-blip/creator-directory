// Защита editorial.json от устаревших и чужих результатов (см. run-draft-pipeline.mjs).
//
// Состояния файла:
//   absent   — файла нет;
//   legacy   — файл есть, но ключ run_id отсутствует или равен null (создан до введения run_id):
//              переименовывается в editorial.json.stale-<ts> и регенерируется для текущего run_id;
//   foreign  — run_id — непустая строка, но не совпадает с текущим latest (устаревший файл
//              другого запуска): обрабатывается как legacy — переименование, новый вызов редактора;
//   ok       — run_id — непустая строка, равна latest;
//   invalid  — битый JSON или run_id невалидного типа ("", число, объект, массив): жёсткий отказ.
//
// Жёсткий отказ (без регенерации): invalid, сбой нового вызова редактора, новый файл без
// валидного run_id == latest. Старый файл никогда не возвращается: он уже изолирован переименованием.

import fs from "node:fs";
import path from "node:path";

// Код выхода research/editorial_writer.py при неразобранном ответе модели (технический сбой).
export const EDITORIAL_PARSE_FAILED_EXIT = 3;
export const EDITORIAL_PARSE_FAILURE_CODE = "EDITORIAL_JSON_DECODE_ERROR";
export const EDITORIAL_WRITER_FAILURE_CODE = "EDITORIAL_WRITER_FAILED";

export function readEditorialState(edPath, expectedRunId) {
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
  if (typeof runId === "string" && runId.trim() !== "") {
    return { state: runId === expectedRunId ? "ok" : "foreign", runId };
  }
  return { state: "invalid", reason: `run_id has invalid value (${JSON.stringify(runId)})` };
}

// runWriter() -> результат spawnSync: { error, signal, status }.
export function ensureCurrentEditorial({ edPath, runDir, latest, rewrite = false, runWriter, now = () => Date.now() }) {
  const before = readEditorialState(edPath, latest);
  if (before.state === "invalid") return { ok: false, reason: `editorial.json ${before.reason}` };
  if (before.state === "absent" || before.state === "legacy" || before.state === "foreign" || rewrite) {
    if (before.state !== "absent") {
      fs.renameSync(edPath, path.join(runDir, `editorial.json.stale-${now()}`));
    }
    const r = runWriter();
    if (r.error) return { ok: false, reason: `editorial writer failed to start: ${r.error.message}`, code: EDITORIAL_WRITER_FAILURE_CODE };
    if (r.signal) return { ok: false, reason: `editorial writer terminated by signal: ${r.signal}`, code: EDITORIAL_WRITER_FAILURE_CODE };
    if (r.status === EDITORIAL_PARSE_FAILED_EXIT) {
      return { ok: false, reason: "editorial response could not be parsed as JSON object (technical)", code: EDITORIAL_PARSE_FAILURE_CODE };
    }
    if (r.status !== 0) return { ok: false, reason: `editorial writer exited with status ${r.status}`, code: EDITORIAL_WRITER_FAILURE_CODE };
  }
  // Повторное чтение: принимаем только файл, созданный этим вызовом, с run_id === latest.
  const after = readEditorialState(edPath, latest);
  if (after.state === "foreign") return { ok: false, reason: `run_id mismatch after regeneration (file=${after.runId}, current=${latest})` };
  if (after.state !== "ok") return { ok: false, reason: `editorial.json not produced with valid run_id (${after.state})` };
  return { ok: true };
}

// ---- Editorial Retry (ТЗ4): точечный повтор только Editorial для явного run_id.
// В отличие от ensureCurrentEditorial, старый editorial.json НЕ переименовывается заранее:
// writer пишет атомарно (tmp + os.replace), поэтому при сбое прежний корректный файл остаётся.
export const EDITORIAL_WRITE_FAILURE_CODE = "EDITORIAL_WRITE_FAILED";
export const EDITORIAL_VALIDATION_FAILURE_CODE = "EDITORIAL_VALIDATION_FAILED";
export const EDITORIAL_RUN_MISMATCH_CODE = "EDITORIAL_RUN_ID_MISMATCH";
export const EDITORIAL_WRITE_FAILED_EXIT = 4;

export function editorialRetryCodeForExit(status) {
  if (status === EDITORIAL_PARSE_FAILED_EXIT) return EDITORIAL_PARSE_FAILURE_CODE;
  if (status === EDITORIAL_WRITE_FAILED_EXIT) return EDITORIAL_WRITE_FAILURE_CODE;
  return EDITORIAL_WRITER_FAILURE_CODE;
}

// Решение writer печатается строкой EDITORIAL_RETRY_DECISION=<not_required|finalize|regenerate>.
export function parseRetryDecision(stdout) {
  const m = /^EDITORIAL_RETRY_DECISION=(not_required|finalize|regenerate)$/m.exec(String(stdout || ""));
  return m ? m[1] : null;
}

// Атомарная запись JSON-отчёта: временный файл рядом и переименование (как у writer).
export function writeJsonAtomic(filePath, obj) {
  const tmp = `${filePath}.tmp-${process.pid}`;
  fs.writeFileSync(tmp, JSON.stringify(obj, null, 2), "utf8");
  fs.renameSync(tmp, filePath);
}

// runWriter() -> результат spawnSync (с stdout). Возвращает:
//   { ok: true, decision }       — writer завершился штатно; decision = not_required | regenerate
//   { ok: false, code, reason }  — ошибка; прежний editorial.json не тронут (writer пишет атомарно)
export function runEditorialRetry({ edPath, latest, runWriter }) {
  const r = runWriter();
  if (r.error) return { ok: false, code: EDITORIAL_WRITER_FAILURE_CODE, reason: `editorial writer failed to start: ${r.error.message}` };
  if (r.signal) return { ok: false, code: EDITORIAL_WRITER_FAILURE_CODE, reason: `editorial writer terminated by signal: ${r.signal}` };
  if (r.status !== 0) {
    return { ok: false, code: editorialRetryCodeForExit(r.status), reason: `editorial writer exited with status ${r.status}` };
  }
  const decision = parseRetryDecision(r.stdout);
  if (decision !== "not_required" && decision !== "regenerate") {
    return { ok: false, code: EDITORIAL_WRITER_FAILURE_CODE, reason: "editorial writer returned no retry decision" };
  }
  if (decision === "not_required") return { ok: true, decision };
  const after = readEditorialState(edPath, latest);
  if (after.state === "invalid") return { ok: false, code: EDITORIAL_VALIDATION_FAILURE_CODE, reason: `editorial.json ${after.reason}` };
  if (after.state !== "ok") return { ok: false, code: EDITORIAL_RUN_MISMATCH_CODE, reason: `editorial.json run_id mismatch (${after.state})` };
  return { ok: true, decision };
}

// Файл машинного кода сбоя Semantic Verifier: semantic-verifier-error.json ({"code": "<код>"}).
// Пишет research/semantic_verifier.py (закрытый список кодов, без текста исключений).
// Здесь: удаление перед каждой попыткой, безопасное чтение и цикл повторов пайплайна.
import fs from "node:fs";
import path from "node:path";

export const SEMANTIC_VERIFIER_ERROR_FILE = "semantic-verifier-error.json";
export const UNKNOWN_VERIFIER_ERROR_CODE = "unknown";
// Должен совпадать с SAFE_ERROR_CODES в research/semantic_verifier.py (проверяет тест).
export const SAFE_VERIFIER_ERROR_CODES = Object.freeze([
  "TimeoutError", "OSError", "ValueError", "RuntimeError", "KeyError", "JSONDecodeError", UNKNOWN_VERIFIER_ERROR_CODE,
]);
export const VERIFIER_ATTEMPTS = 3;

function errorFilePath(runDir) {
  return path.join(runDir, SEMANTIC_VERIFIER_ERROR_FILE);
}

export function removeVerifierErrorFile(runDir) {
  try {
    fs.unlinkSync(errorFilePath(runDir));
  } catch (err) {
    if (err.code !== "ENOENT") throw err;
  }
}

// Отсутствующий, битый, не-объектный файл или код вне закрытого списка -> unknown.
export function readVerifierErrorCode(runDir) {
  try {
    const data = JSON.parse(fs.readFileSync(errorFilePath(runDir), "utf8"));
    const code = data && typeof data === "object" && !Array.isArray(data) ? data.code : undefined;
    return SAFE_VERIFIER_ERROR_CODES.includes(code) ? code : UNKNOWN_VERIFIER_ERROR_CODE;
  } catch {
    return UNKNOWN_VERIFIER_ERROR_CODE;
  }
}

export function verifierReasonFor(code) {
  const safe = SAFE_VERIFIER_ERROR_CODES.includes(code) ? code : UNKNOWN_VERIFIER_ERROR_CODE;
  return `semantic_verifier_error:${safe}`;
}

// Цикл повторов: файл ошибки удаляется перед каждой попыткой; при финальном провале
// (нет пригодных вердиктов) возвращается код из файла.
export function runSemanticVerifierAttempts({
  runDir, runAttempt, hasValidSem, sleep = () => {}, onRetry = () => {}, attempts = VERIFIER_ATTEMPTS,
}) {
  for (let n = 1; n <= attempts; n++) {
    removeVerifierErrorFile(runDir);
    runAttempt(n);
    if (hasValidSem()) return { ok: true, attempts: n, code: null };
    onRetry(n, attempts);
    sleep();
  }
  return { ok: false, attempts, code: readVerifierErrorCode(runDir) };
}

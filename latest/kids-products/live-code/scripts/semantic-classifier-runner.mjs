// Запуск классификатора продукта из экспорта: контекст фактов, отдельный state диспетчера,
// предохранительные таймауты и резервный запуск в режиме off.
//
// Резерв срабатывает, если первый процесс завершился с ошибкой или таймаутом. Резервный
// запуск не использует семантический классификатор, поэтому детерминированный результат
// получается даже при сбое модели. Карточка уходит в quarantine, только если не сработал и резерв.
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { writeFileAtomic } from "./export-cache.mjs";

export const PRIMARY_TIMEOUT_MS = 30000;
export const FALLBACK_TIMEOUT_MS = 10000;
export const FALLBACK_DIAGNOSTIC = "semantic-attributes-fallback.json";

// os._exit(0) после печати: фоновый поток диспетчера (дедлайн) не допишет лог после JSON.
export const CLASSIFIER_PY_CODE = [
  "import json, os, sys",
  "from scripts.price_classifier import classify_product_pipeline",
  "payload = json.loads(sys.stdin.read())",
  "res = classify_product_pipeline(payload['raw'], payload['facts'], profile_tabs=payload.get('profile_tabs'), category=payload.get('category'), run_dir=payload.get('run_dir'))",
  "print(json.dumps(res, ensure_ascii=False), flush=True)",
  "os._exit(0)",
].join("\n");

// Контекст факта: все цитаты по evidenceIds через " | " (без изменения excerpt/quote).
export function buildContextText(evidenceIds, evMap) {
  return (evidenceIds || [])
    .map((id) => String(evMap.get(id)?.excerpt ?? "").trim())
    .filter((text) => text.length > 0)
    .join(" | ");
}

// Копии фактов с contextText для классификатора. Исходные объекты (датасет, contentHash) не меняются.
export function withClassifierContext(facts, claimMap, evMap) {
  return facts.map((fact) => ({
    ...fact,
    contextText: buildContextText(claimMap.get(fact.id)?.evidenceIds, evMap),
  }));
}

// Отдельный state диспетчера для экспорта, чтобы паузы ключей батча не влияли на экспорт.
export function exportStateFile(env = process.env) {
  return env.MC_EXPORT_GEMINI_STATE_FILE || path.join(os.tmpdir(), "megacatalog-gemini-export-state.json");
}

export function spawnClassifier(payload, { env, timeout, cwd, python, extraEnv = {} }) {
  return spawnSync(python, ["-c", CLASSIFIER_PY_CODE], {
    cwd,
    input: JSON.stringify(payload),
    encoding: "utf8",
    timeout,
    env: {
      ...env,
      ...extraEnv,
      PYTHONDONTWRITEBYTECODE: "1",
      MC_GEMINI_STATE_FILE: exportStateFile(env),
    },
  });
}

// Причина сбоя процесса или null, если процесс завершился штатно.
export function failureOf(proc) {
  if (proc.error) {
    return {
      reason: proc.error.code === "ETIMEDOUT" ? "timeout" : "spawn_error",
      detail: proc.error.message || String(proc.error),
    };
  }
  if (proc.status !== 0) {
    const signal = proc.signal ? `_${proc.signal}` : "";
    return {
      reason: `exit_${proc.status}${signal}`,
      detail: String(proc.stderr || proc.stdout || "").trim().slice(0, 300),
    };
  }
  return null;
}

export function writeFallbackDiagnostic(runDir, diagnostic) {
  if (!runDir) return false;
  try {
    writeFileAtomic(path.join(runDir, FALLBACK_DIAGNOSTIC), JSON.stringify(diagnostic, null, 2));
    return true;
  } catch {
    return false;
  }
}

// Возвращает { proc, failure, fallback }. failure !== null означает quarantine.
export function runClassifierWithFallback(payload, {
  runDir,
  cwd,
  python = "python3",
  env = process.env,
  spawnFn = spawnClassifier,
  writeDiagnostic = writeFallbackDiagnostic,
} = {}) {
  const primary = spawnFn(payload, { env, timeout: PRIMARY_TIMEOUT_MS, cwd, python });
  const primaryFailure = failureOf(primary);
  if (!primaryFailure) {
    return { proc: primary, failure: null, fallback: null };
  }
  const fallback = spawnFn(payload, {
    env,
    timeout: FALLBACK_TIMEOUT_MS,
    cwd,
    python,
    extraEnv: { MC_SEMANTIC_ATTRIBUTES: "off" },
  });
  const fallbackFailure = failureOf(fallback);
  const diagnostic = {
    version: 1,
    primary_reason: primaryFailure.reason,
    fallback_mode: "off",
    fallback_ok: !fallbackFailure,
    fallback_reason: fallbackFailure ? fallbackFailure.reason : null,
  };
  writeDiagnostic(runDir, diagnostic);
  if (fallbackFailure) {
    return {
      proc: null,
      failure: {
        ok: false,
        error: "classifier_execution_failed",
        detail: `${primaryFailure.reason}; fallback:${fallbackFailure.reason}`,
      },
      fallback: diagnostic,
    };
  }
  return { proc: fallback, failure: null, fallback: diagnostic };
}

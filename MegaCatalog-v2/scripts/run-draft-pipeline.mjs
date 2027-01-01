import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { deriveCardStatuses } from "./card-status.mjs";
import { sanitizeFaqList } from "./faq-sanitize.mjs";
import { ensureCurrentEditorial, runEditorialRetry, readEditorialState, writeJsonAtomic, EDITORIAL_VALIDATION_FAILURE_CODE } from "./editorial-run-guard.mjs";
import { checkEditorialFields } from "./editorial-checks.mjs";
import { loadTrustedClaimIds, selectTrustedSupportedClaims } from "./claim-selection.mjs";
import { TRUST_CHECK_FAILED } from "./publication-selection.mjs";
import { defaultPython } from "./python-interpreter.mjs";
import { decideApproval } from "./approval-decision.mjs";
import { buildSemanticFields, SEMANTIC_STATUS, summarizeSemanticAssessments } from "./semantic-state.mjs";
import { verdictForVerifyClaim } from "./semantic-verdict.mjs";
import { buildWriterPayload } from "./writer-contract.mjs";
import { buildEditorialFailureReport, EDITORIAL_STATUS } from "./editorial-failure-report.mjs";
import { runSemanticVerifierAttempts, verifierReasonFor } from "./semantic-verifier-error.mjs";
import { parseDraftArgs } from "./draft-args.mjs";

const MC_DATA_DIR = process.env.MC_DATA || "/var/lib/megacatalog";
const base = path.join(MC_DATA_DIR, "research");
// Разбор аргументов — до любых побочных эффектов (mkdir, обход каталогов).
// Пустой список slug без --all завершает процесс с кодом 2 (см. scripts/draft-args.mjs).
const parsedArgs = parseDraftArgs(process.argv.slice(2));
if (!parsedArgs.ok) {
  console.error(`DRAFT_ARGS_REJECTED: ${parsedArgs.error}`);
  process.exit(2);
}
// Защита: для нового каталога research/ может ещё не существовать
// (ENOENT scandir). Создаём его заранее — конвейер дальше идёт с пустым
// набором slug (ничего собрать — нормально для первого прогона).
fs.mkdirSync(base, { recursive: true });
const args = process.argv.slice(2);
// ТЗ4, точечный повтор Editorial: --editorial-retry <run_id> (или --editorial-retry=<run_id>).
// Только один slug и явный run_id; discovery, collection, research и semantic verifier не запускаются.
const RUN_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
const { requested, all: allFlag, retryRunId, candidateIdArg } = parsedArgs;
const retryMode = retryRunId !== null;
if (retryMode) {
  if (!RUN_ID_PATTERN.test(retryRunId)) {
    console.error("EDITORIAL_RETRY_REJECTED: явный run_id обязателен (--editorial-retry <run_id>)");
    process.exit(2);
  }
  if (!candidateIdArg || !candidateIdArg.trim()) {
    console.error("EDITORIAL_RETRY_REJECTED: обязательный --candidate-id <id> не указан");
    process.exit(2);
  }
  if (requested.length !== 1) {
    console.error("EDITORIAL_RETRY_REJECTED: укажите ровно один slug для повтора Editorial");
    process.exit(2);
  }
}
const candidateId = retryMode ? candidateIdArg.trim() : null;
let retryDecision = null;
// Полный проход по research/ — только при явном --all. Пустой список без --all
// здесь невозможен (отсекается parseDraftArgs), но проверяем и на этой границе.
const slugs =
  requested.length > 0
    ? requested
    : allFlag
      ? fs
          .readdirSync(base, { withFileTypes: true })
          .filter((d) => d.isDirectory())
          .map((d) => d.name)
          .filter((name) => {
            const runsDir = path.join(base, name, "gemini-runs");
            return fs.existsSync(runsDir) && fs.readdirSync(runsDir).length > 0;
          })
          .sort()
      : [];
if (slugs.length === 0 && !retryMode && !allFlag) {
  console.error("DRAFT_ARGS_REJECTED: пустой список slug без --all");
  process.exit(2);
}

const load = (n) => import("file://" + path.resolve("src/lib", n + ".ts").replace(/\\/g, "/"));
const fc = await load("fact-checker");

// Один логический claim на id: первое вхождение. Повторы не суммируются и не считаются дважды.
function uniqueClaimsById(claims) {
  const seen = new Set();
  const out = [];
  for (const c of claims) {
    if (!c || seen.has(c.id)) continue;
    seen.add(c.id);
    out.push(c);
  }
  return out;
}
const cc = await load("card-composer");
const sr = await load("seo-reviewer");
const qg = await load("quality-gate");

const nowIso = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
const today = nowIso.slice(0, 10);

if (retryMode) {
  // Предварительная проверка до любых записей в отчёты: пара, цепочка доказательств, решение.
  const pre = spawnSync(defaultPython(), ["-u", "-m", "research.editorial_writer", slugs[0], retryRunId,
    "--candidate-id", candidateId, "--preflight"], {
    cwd: process.cwd(), encoding: "utf8", stdio: ["ignore", "pipe", "pipe"],
  });
  if (pre.status !== 0) {
    console.error(`EDITORIAL_RETRY_REJECTED ${slugs[0]} ${retryRunId}: ${(pre.stderr || "").trim()}`);
    process.exit(2);
  }
  retryDecision = (/^EDITORIAL_RETRY_DECISION=(\w+)$/m.exec(pre.stdout || "") || [])[1] ?? null;
  if (retryDecision === "not_required") {
    console.log(`EDITORIAL_RETRY_NOT_REQUIRED ${slugs[0]} ${retryRunId}: editorial уже создан, отчёт актуален; ничего не записано`);
    process.exit(0);
  }
  if (retryDecision === null) {
    console.error(`EDITORIAL_RETRY_REJECTED ${slugs[0]} ${retryRunId}: решение не получено`);
    process.exit(2);
  }
}

const entries = [];
for (const slug of slugs) {
  const runsRoot = path.join(base, slug, "gemini-runs");
  const runs = retryMode
    ? [retryRunId]
    : fs
        .readdirSync(runsRoot)
        .filter((r) => fs.existsSync(path.join(runsRoot, r, "evidence-store-bundle.json")))
        .sort();
  if (runs.length === 0) continue;
  const latest = runs.at(-1);
  const runDir = path.join(runsRoot, latest);
  const semPath = path.join(runDir, "semantic-assessments.json");
  const _hasValidSem = () => {
    try {
      if (!fs.existsSync(semPath)) return false;
      const d = JSON.parse(fs.readFileSync(semPath, "utf8"));
      return Boolean(d && d.assessments && Object.keys(d.assessments).length > 0);
    } catch {
      return false;
    }
  };
  let verifierFailed = false;
  let verifierReason = null;
  const preBundle = JSON.parse(fs.readFileSync(path.join(runDir, "evidence-store-bundle.json"), "utf8"));
  // Один логический claim на id (первое вхождение), как в верификаторе и editorial_writer.
  const preClaims = uniqueClaimsById(Array.isArray(preBundle.claims) ? preBundle.claims : []);
  const claimCount = preClaims.length;
  // Структурно допустимые claims: только они могут стать supported после верификатора
  // (вердикт entailed без валидной цепочки доказательств ничего не меняет).
  const preResults = preClaims.map((c) =>
    fc.verifyClaim(c, preBundle.evidence ?? [], preBundle.sources ?? [], today, "not_provided")
  );
  const structurallyEligibleCount = preResults.filter((r) => r.structuralChainValid).length;
  // Фактические причины отклонения до верификатора (сохраняются в отчёте).
  const preVerifierRejections = preResults
    .filter((r) => !r.structuralChainValid)
    .map((r) => ({ id: r.claim.id, reasons: r.reasons }));
  // Если таких claims нет, верификатор не запускается: это состояние all_rejected_pre_verifier, а не сбой.
  // В режиме повтора Editorial semantic verifier не запускается: используются результаты этого же run_id.
  const semanticNeedsRun = !retryMode && structurallyEligibleCount > 0 && (!_hasValidSem() || args.includes("--reverify"));
  if (semanticNeedsRun) {
    // Пробрасываем --reverify в verifier: при явном принудительном пересчёте
    // он очищает старые вердикты для этого прогона.
    const forceFlags = args.includes("--reverify") ? ["--reverify"] : [];
    // Файл ошибки удаляется перед каждой попыткой (semantic-verifier-error.mjs).
    const sv = runSemanticVerifierAttempts({
      runDir,
      runAttempt: () => spawnSync(defaultPython(), ["-u", "-m", "research.semantic_verifier", slug, "--run", latest, ...forceFlags], { stdio: "inherit" }),
      hasValidSem: _hasValidSem,
      onRetry: (n, total) => console.log(`SEMANTIC_RETRY: ${slug} attempt=${n}/${total}`),
      sleep: () => spawnSync(defaultPython(), ["-c", "import time; time.sleep(3)"]),
    });
    // Финальный провал: код причины из файла; при отсутствии или повреждении — unknown.
    if (!sv.ok) {
      verifierFailed = true;
      verifierReason = verifierReasonFor(sv.code);
      console.log(`SEMANTIC_VERIFIER_FAILED: ${slug} — ${verifierReason}`);
    }
  }
  const sem0 = (() => { try { return JSON.parse(fs.readFileSync(semPath, "utf8")); } catch { return null; } })();
  // Сводка по уникальным claim текущего bundle; счётчики файла, расходящиеся с содержимым, — сбой.
  const summary = summarizeSemanticAssessments({ claimIds: preClaims.map((c) => c.id), file: sem0 });
  if (summary.inconsistent && !verifierFailed) {
    verifierFailed = true;
    verifierReason = `semantic_counts_inconsistent:${summary.inconsistentReason}`;
    console.log(`SEMANTIC_VERIFIER_FAILED: ${slug} — ${verifierReason}`);
  }
  // claim без вердикта и без записи об ошибке: неполный артефакт, не partial (fail-closed).
  if (!verifierFailed && summary.unassessedCount > summary.assessmentFailedCount) {
    verifierFailed = true;
    verifierReason = "semantic_verdicts_incomplete";
    console.log(`SEMANTIC_VERIFIER_FAILED: ${slug} — ${verifierReason}`);
  }
  const semanticFields = buildSemanticFields({
    claimCount, structurallyEligibleCount, preVerifierRejections,
    verifierRan: semanticNeedsRun, verifierFailed, verifierReason,
    entailedCount: summary.entailedCount, unassessedCount: summary.unassessedCount,
  });
  if (semanticFields.semantic_status === SEMANTIC_STATUS.NOT_REQUIRED) {
    console.log(`SEMANTIC_NOT_REQUIRED: ${slug} — нет утверждений (не сбой проверки)`);
  }
  const dossier = JSON.parse(fs.readFileSync(path.join(runDir, "stage4-dossier.json"), "utf8"));
  const bundle = preBundle;
  const sem = fs.existsSync(semPath)
    ? JSON.parse(fs.readFileSync(semPath, "utf8"))
    : { assessments: {} };
  entries.push({ slug, latest, runDir, dossier, bundle, sem, semanticFields });
}

for (const entry of entries) {
  const { slug, latest, runDir, dossier, bundle, sem, semanticFields } = entry;
  const semanticVerifierFailed = semanticFields.semanticVerifierFailed;
  const item = {
    ...dossier.item,
    slug: dossier.item.slug ?? dossier.item.id,
    defaultLocale: dossier.item.defaultLocale ?? "ru",
    publishedVersionId: dossier.item.publishedVersionId ?? null,
  };

  const sources = [...bundle.sources];
  const evidence = [...bundle.evidence];
  const checked = uniqueClaimsById(bundle.claims).map((c) =>
    fc.verifyClaim(c, evidence, sources, today, verdictForVerifyClaim(sem, runDir, c.id))
  );
  // Тот же доверенный набор, что у editorial_writer.py и экспорта (trusted_claim_ids).
  // null — технический сбой проверки доверия: карантин до редактора (без AUTO_APPROVED).
  // [] — штатный пустой набор: поведение прежнее (untrusted_source_materials).
  const trustedList = loadTrustedClaimIds(runDir);
  if (trustedList === null) {
    console.log(`TRUST_CHECK_FAILED: ${slug} — ${TRUST_CHECK_FAILED}`);
    writeJsonAtomic(path.join(runDir, "draft-report.json"), {
      slug, itemName: item.name, runId: latest, evaluatedAt: nowIso, reviewer: "auto_policy",
      status: "QUARANTINED", reason: TRUST_CHECK_FAILED, publishable: false,
    });
    continue;
  }
  const trustedIds = new Set(trustedList);
  const supportedClaims = selectTrustedSupportedClaims(checked, trustedIds);
  const supportedIdSet = new Set(supportedClaims.map((c) => c.id));
  const rejectedClaims = checked
    .filter((r) => !supportedIdSet.has(r.claim.id))
    .map((r) => ({
      id: r.claim.id,
      category: r.claim.category,
      status: r.claim.status,
      statement: r.claim.statement,
      reason: sem.assessments?.[r.claim.id]?.reason
        || (r.claim.status === "supported" && !trustedIds.has(r.claim.id)
          ? "untrusted_source_materials"
          : r.reasons.join("; ")),
    }));

  // Блок E: первопричина убрана — peer-инжекция искусственного
  // alternative-claim удалена. Alternative-claim строится только из
  // подтверждённых source-materials данного продукта. Синтетическая
  // peer-alternation не является доказательством и не должна проходить
  // QG. Если у продукта нет подтверждённого alternative-claim, секция
  // остаётся отсутствующей и описывается как insufficient_evidence,
  // без подмены синтетикой.

  const validEvidenceIds = [...new Set(supportedClaims.flatMap((c) => c.evidenceIds))];
  const composed = cc.composeCardDraft({
    versionId: `ver-${slug}-1`,
    version: 1,
    locale: "ru",
    item,
    claims: supportedClaims,
    evidenceList: evidence,
    sources,
    createdAt: nowIso,
  });
  const seo = sr.reviewCardSeo({
    reviewId: `rev-seo-${slug}-1`,
    cardVersion: composed.cardVersion,
    item,
    claims: supportedClaims,
    validEvidenceIds,
    reviewedAt: nowIso,
  });
  const gate = qg.evaluateQualityGate({
    reviewId: `rev-qg-${slug}-1`,
    cardVersion: composed.cardVersion,
    item,
    claims: supportedClaims,
    validEvidenceIds,
    evidenceList: evidence,
    sources,
    reviews: [seo.review ?? seo],
    asOfDate: today,
    evaluatedAt: nowIso,
  });

  const seoDecision = (seo.review ?? seo).decision;
  const qgDecision = (gate.review ?? gate).decision;
  const edPath = path.join(runDir, "editorial.json");
  // --refresh-editorial: пересоздать editorial.json для уже кэшированных
  // карточек (editorial есть, но старый — до очеловечения). Не меняет
  // структуру: тот же editorial_writer, тот же формат.
  // Защита editorial.json: legacy (без run_id) и чужой run_id (непустая строка, не равная
  // latest) изолируются переименованием и регенерируются новым вызовом редактора; старый
  // текст не возвращается. Жёсткий отказ карточки: невалидный run_id, битый JSON, сбой
  // нового вызова или результат без run_id === latest. См. editorial-run-guard.mjs.
  const writerRun = () => spawnSync(defaultPython(), ["-u", "-m", "research.editorial_writer", slug, latest,
    ...(retryMode ? ["--candidate-id", candidateId, "--retry"] : [])], {
    // Allowlist: только claims, принятые пайплайном как supported и доверенные.
    input: buildWriterPayload({ supportedClaimIds: supportedClaims.map((c) => c.id), semanticFields }),
    stdio: ["pipe", retryMode ? "pipe" : "inherit", "inherit"],
    encoding: "utf8",
  });
  // Повтор: старый editorial.json не переименовывается заранее (см. runEditorialRetry).
  let guard;
  if (retryMode && retryDecision === "finalize") {
    // editorial.json текущего run_id уже записан, отчёт не обновлён: только пересчёт проверок.
    const st = readEditorialState(edPath, latest);
    guard = st.state === "ok" ? { ok: true }
      : { ok: false, code: EDITORIAL_VALIDATION_FAILURE_CODE, reason: `editorial.json ${st.state}` };
  } else if (retryMode) {
    const r = runEditorialRetry({ edPath, latest, runWriter: writerRun });
    if (r.ok && r.decision === "not_required") {
      console.log(`EDITORIAL_RETRY_NOT_REQUIRED ${slug} ${latest}: отчёт не менялся`);
      continue;
    }
    guard = r.ok ? { ok: true } : { ok: false, reason: r.reason, code: r.code };
  } else {
    guard = ensureCurrentEditorial({
        edPath, runDir, latest,
        rewrite: args.includes("--rewrite") || args.includes("--refresh-editorial"),
        runWriter: writerRun,
      });
  }
  const editorialFailure = guard.ok ? null : guard.reason;
  if (editorialFailure !== null) {
    // Карантин только этой карточки: остальные карточки batch продолжают обработку.
    console.log(`EDITORIAL_FAILED ${slug}: ${editorialFailure}`);
    const failReport = buildEditorialFailureReport({
      slug, itemName: item.name, runId: latest, evaluatedAt: nowIso,
      editorialFailure, errorCode: guard.code, semanticFields,
      seoDecision, seoReasons: (seo.review ?? seo).reasons,
      qualityGateDecision: qgDecision, qualityGateReasons: (gate.review ?? gate).reasons,
    });
    writeJsonAtomic(path.join(runDir, "draft-report.json"), failReport);
    continue;
  }
  // editorial.json гарантированно существует и с текущим run_id (см. ensureCurrentEditorial).
  // Отдельного детерминированного черновика нет: единственный источник текста — editorial.json.
  const ed = JSON.parse(fs.readFileSync(edPath, "utf8"));
  // Fix #5: санитизация FAQ до проверок. Некорректные элементы отбрасываются;
  // editorial.json на диске НЕ перезаписывается.
  let faqSanitized = null;
  faqSanitized = sanitizeFaqList(ed.faq || []);
  if (faqSanitized.removed.length > 0) {
    console.log(
      `   editorial_faq_sanitized: removed=${faqSanitized.removed.length}`,
      faqSanitized.removed.map((r) => `${r.index}:${r.reason}`).join(", ")
    );
  }
  ed.faq = faqSanitized.faq;
  // Блокирует только неподтверждённые числа; форматные проверки — предупреждения.
  const checks = checkEditorialFields(ed, { supportedClaims, sourcesCount: sources.length });
  const polish = { editorial: ed, indexabilityPassed: checks.blocking.length === 0, indexabilityIssues: checks.blocking };
  const editorialWarnings = checks.warnings;
  // Повтор Editorial никогда не одобряет карточку автоматически: решение остаётся за ручной проверкой.
  const { autoApproved, status } = retryMode
    ? { autoApproved: false, status: "QUARANTINED" }
    : decideApproval({
        seoDecision, qgDecision, indexabilityPassed: polish.indexabilityPassed, semanticVerifierFailed,
      });
  // Единственный владелец статусов — scripts/card-status.mjs. Доказанность workflow
  // берём из helper по явному run_id; при ошибке helper статус = missing, не stale.
  let workflowEvidence = null;
  const wf = spawnSync(defaultPython(), ["-u", "-m", "research.use_case_status", "research", slug, latest], { encoding: "utf8" });
  if (wf.status === 0) {
    try { workflowEvidence = JSON.parse(wf.stdout); } catch { workflowEvidence = null; }
  }
  const { content_quality_status, humanization_status, editorial_quality_status, workflow_evidence_status } = deriveCardStatuses({
    seoDecision, qgDecision, indexabilityPassed: polish.indexabilityPassed,
    supportedCount: supportedClaims.length, editorial: polish.editorial, workflowEvidence,
  });

  const report = {
    slug,
    itemName: item.name,
    runId: latest,
    evaluatedAt: nowIso,
    reviewer: "auto_policy",
    status,
    content_quality_status,
    humanization_status,
    editorial_quality_status,
    workflow_evidence_status,
    workflow_evidence: workflowEvidence,
    publishable: autoApproved,
    supportedCount: supportedClaims.length,
    rejectedCount: rejectedClaims.length,
    seoDecision,
    seoReasons: (seo.review ?? seo).reasons,
    qualityGateDecision: qgDecision,
    qualityGateReasons: (gate.review ?? gate).reasons,
    indexabilityPassed: polish.indexabilityPassed,
    indexabilityIssues: polish.indexabilityIssues,
    ...semanticFields,
    editorial_status: EDITORIAL_STATUS.OK,
    editorial_error_code: null,
    editorial: polish.editorial,
    editorial_warnings: editorialWarnings,
    editorial_faq_sanitized: faqSanitized.removed,
    rejectedClaims,
    cardVersion: composed.cardVersion,
  };
  writeJsonAtomic(path.join(runDir, "draft-report.json"), report);

  console.log(
    `${status.padEnd(13)} | ${item.name.padEnd(10)} | supported=${supportedClaims.length} rejected=${rejectedClaims.length} | seo=${seoDecision} qg=${qgDecision} index=${polish.indexabilityPassed}`
  );
  if (report.editorial_warnings.length > 0) {
    console.log(`   editorial_warnings: ${report.editorial_warnings.join(", ")}`);
  }
  if (!autoApproved) {
    console.log("   reasons:", [...report.seoReasons, ...report.qualityGateReasons, ...report.indexabilityIssues]);
  }
}

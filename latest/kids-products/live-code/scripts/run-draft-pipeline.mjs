import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { deriveCardStatuses } from "./card-status.mjs";
import { sanitizeFaqList } from "./faq-sanitize.mjs";

const MC_DATA_DIR = process.env.MC_DATA || "/var/lib/megacatalog";
const base = path.join(MC_DATA_DIR, "research");
// Защита: для нового каталога research/ может ещё не существовать
// (ENOENT scandir). Создаём его заранее — конвейер дальше идёт с пустым
// набором slug (ничего собрать — нормально для первого прогона).
fs.mkdirSync(base, { recursive: true });
const args = process.argv.slice(2);
const requested = args.filter((a) => !a.startsWith("-"));
const slugs =
  requested.length > 0
    ? requested
    : fs
        .readdirSync(base, { withFileTypes: true })
        .filter((d) => d.isDirectory())
        .map((d) => d.name)
        .filter((name) => {
          const runsDir = path.join(base, name, "gemini-runs");
          return fs.existsSync(runsDir) && fs.readdirSync(runsDir).length > 0;
        })
        .sort();

const load = (n) => import("file://" + path.resolve("src/lib", n + ".ts").replace(/\\/g, "/"));
const fc = await load("fact-checker");
const cc = await load("card-composer");
const sr = await load("seo-reviewer");
const qg = await load("quality-gate");

const nowIso = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
const today = nowIso.slice(0, 10);
const reviewAfter = "2027-01-19";

const entries = [];
for (const slug of slugs) {
  const runsRoot = path.join(base, slug, "gemini-runs");
  const runs = fs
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
  let semanticVerifierFailed = false;
  let semanticVerifierReason = null;
  if (!_hasValidSem() || args.includes("--reverify")) {
    // Пробрасываем --reverify в verifier: при явном принудительном пересчёте
    // он очищает старые вердикты для этого прогона.
    const forceFlags = args.includes("--reverify") ? ["--reverify"] : [];
    for (let _try = 1; _try <= 3; _try++) {
      spawnSync(process.env.MC_PYTHON || "py", ["-u", "-m", "research.semantic_verifier", slug, ...forceFlags], { stdio: "inherit" });
      if (_hasValidSem()) break;
      console.log(`SEMANTIC_RETRY: ${slug} attempt=${_try}/3`);
      spawnSync(process.env.MC_PYTHON || "py", ["-c", "import time; time.sleep(3)"]);
    }
    // Если после всех 3 попыток assessments всё равно пуст — явная диагностика.
    if (!_hasValidSem()) {
      semanticVerifierFailed = true;
      semanticVerifierReason = "semantic-assessments.json не создан/остался пустым после 3 попыток (probable model timeout or unrecoverable JSON truncation)";
      console.log(`SEMANTIC_VERIFIER_FAILED: ${slug} — ${semanticVerifierReason}`);
    }
  }
  const dossier = JSON.parse(fs.readFileSync(path.join(runDir, "stage4-dossier.json"), "utf8"));
  const bundle = JSON.parse(fs.readFileSync(path.join(runDir, "evidence-store-bundle.json"), "utf8"));
  const sem = fs.existsSync(semPath)
    ? JSON.parse(fs.readFileSync(semPath, "utf8"))
    : { assessments: {} };
  entries.push({ slug, latest, runDir, dossier, bundle, sem, semanticVerifierFailed, semanticVerifierReason });
}

const SLOP_WORDS = ["инновационн", "революционн", "лучший на рынке", "идеальное решение", "уникальная платформа"];

function buildEditorialAndCheck(itemName, supportedClaims, sourcesCount) {
  const byCat = (cat) => supportedClaims.filter((c) => c.category === cat).map((c) => c.statement);
  const caps = byCat("capability");
  const limits = byCat("limit");
  const prices = byCat("pricing");
  const caveats = byCat("caveat");
  const alts = byCat("alternative");

  const lead = [
    `${itemName} — разбираем по ${sourcesCount} проверенным источникам и ${supportedClaims.length} подтверждённым фактам.`,
    caps[0] ? `Главная задача: ${caps[0].replace(/\.$/, "")}.` : "",
    prices[0] ? `Условия доступа: ${prices[0].replace(/\.$/, "")}.` : "",
  ]
    .filter(Boolean)
    .join(" ");

  const pros = caps.slice(0, 3);
  const tradeoffs = [...caveats.slice(0, 2), ...limits.slice(0, 2)];
  const verdict =
    tradeoffs.length > 0
      ? `Подойдёт тем, кто ищет ${itemName} и готов заранее учесть ограничения: ${tradeoffs[0].replace(/\.$/, "")}.`
      : `Подойдёт для задач, которые закрываются подтверждённым описанием ${itemName}; перед выбором стоит сверить актуальные условия на странице источника.`;

  const faq = [];
  if (prices[0]) faq.push({ q: `Какие условия доступа и оплаты у ${itemName}?`, a: prices[0] });
  if (limits[0] || caveats[0]) faq.push({ q: `Какие ограничения и нюансы стоит учесть?`, a: limits[0] || caveats[0] });
  if (alts[0]) faq.push({ q: `Чем можно заменить ${itemName}?`, a: alts[0] });

  const combinedText = [lead, ...pros, ...tradeoffs, verdict, ...faq.map((f) => `${f.q} ${f.a}`)].join(" ");
  const lower = combinedText.toLowerCase();
  const hitSlop = SLOP_WORDS.filter((w) => lower.includes(w));

  const allowedNums = new Set(
    [String(sourcesCount), String(supportedClaims.length), ...supportedClaims.flatMap((c) => c.statement.match(/\d+/g) || [])]
  );
  const extraNums = (combinedText.match(/\d+/g) || []).filter((n) => !allowedNums.has(n));

  const issues = [];
  if (combinedText.length < 220) issues.push("editorial_too_short");
  if (hitSlop.length > 0) issues.push(`marketing_slop:${hitSlop.join(",")}`);
  if (extraNums.length > 0) issues.push(`ungrounded_numbers:${[...new Set(extraNums)].join(",")}`);
  if (faq.length < 2) issues.push("insufficient_faq_for_indexability");

  return {
    editorial: {
      lead,
      pros,
      tradeoffs,
      verdict,
      faq,
      disclosure: `Проверено по первоисточникам (${sourcesCount}) на ${today}; допущены только подтверждённые цитатами факты.`,
    },
    indexabilityPassed: issues.length === 0,
    indexabilityIssues: issues,
  };
}

for (const entry of entries) {
  const { slug, latest, runDir, dossier, bundle, sem, semanticVerifierFailed, semanticVerifierReason } = entry;
  const item = {
    ...dossier.item,
    slug: dossier.item.slug ?? dossier.item.id,
    defaultLocale: dossier.item.defaultLocale ?? "ru",
    publishedVersionId: dossier.item.publishedVersionId ?? null,
  };

  const sources = [...bundle.sources];
  const evidence = [...bundle.evidence];
  const checked = bundle.claims.map((c) =>
    fc.verifyClaim(c, evidence, sources, today, sem.assessments?.[c.id]?.verdict ?? "not_provided")
  );
  const supportedClaims = checked.filter((r) => r.claim.status === "supported").map((r) => r.claim);
  const rejectedClaims = checked
    .filter((r) => r.claim.status !== "supported")
    .map((r) => ({
      id: r.claim.id,
      category: r.claim.category,
      status: r.claim.status,
      statement: r.claim.statement,
      reason: sem.assessments?.[r.claim.id]?.reason || r.reasons.join("; "),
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
  let editorialFailure = null;
  if (!fs.existsSync(edPath) || args.includes("--rewrite") || args.includes("--refresh-editorial")) {
    // Старый editorial.json изолируем переименованием (не удаляем): после
    // неудачного запуска он не может быть прочитан как результат текущего.
    if (fs.existsSync(edPath)) {
      fs.renameSync(edPath, path.join(runDir, `editorial.json.stale-${Date.now()}`));
    }
    // Вариант B: редактор получает use-cases.json текущего run_id (явно).
    const edRun = spawnSync(process.env.MC_PYTHON || "py", ["-u", "-m", "research.editorial_writer", slug, latest], { stdio: "inherit" });
    if (edRun.error) editorialFailure = `failed to start: ${edRun.error.message}`;
    else if (edRun.signal) editorialFailure = `terminated by signal: ${edRun.signal}`;
    else if (edRun.status !== 0) editorialFailure = `exited with status ${edRun.status}`;
  }
  // Файл читается только после успешного завершения процесса и только если его
  // run_id совпадает с текущим запуском.
  if (editorialFailure === null && fs.existsSync(edPath)) {
    let edRunId = null;
    try { edRunId = JSON.parse(fs.readFileSync(edPath, "utf8")).run_id ?? null; } catch { edRunId = null; }
    if (edRunId !== latest) editorialFailure = `run_id mismatch or missing (file=${edRunId}, current=${latest})`;
  } else if (editorialFailure === null) {
    editorialFailure = "editorial.json not produced";
  }
  if (editorialFailure !== null) {
    // Карантин только этой карточки: остальные карточки batch продолжают обработку.
    console.log(`EDITORIAL_FAILED ${slug}: ${editorialFailure}`);
    const failReport = {
      slug, itemName: item.name, runId: latest, evaluatedAt: nowIso, reviewer: "auto_policy",
      status: "QUARANTINED", content_quality_status: "missing", humanization_status: "missing",
      publishable: false, editorial_failure: editorialFailure,
    };
    fs.writeFileSync(path.join(runDir, "draft-report.json"), JSON.stringify(failReport, null, 2), "utf8");
    continue;
  }
  let polish = buildEditorialAndCheck(item.name, supportedClaims, sources.length);
  let faqSanitized = null;
  if (fs.existsSync(edPath)) {
    const ed = JSON.parse(fs.readFileSync(edPath, "utf8"));
    // Fix #5: санитизация editorial.faq сразу после чтения, до lint /
    // indexability. Некорректные элементы (голые строки, пустые q/a,
    // не-вопросы) фильтруются; editorial.json на диске НЕ перезаписывается.
    // Если после очистки осталось < 2 корректных FAQ — карантин ниже.
    // Дефект 3: assignment внешней let faqSanitized (вместо const в
    // блоке) — затенение оставляло external faqSanitized = null, поэтому
    // editorial_faq_sanitized в отчёте всегда был [].
    faqSanitized = sanitizeFaqList(ed.faq || []);
    if (faqSanitized.removed.length > 0) {
      console.log(
        `   editorial_faq_sanitized: removed=${faqSanitized.removed.length}`,
        faqSanitized.removed.map((r) => `${r.index}:${r.reason}`).join(", ")
      );
    }
    ed.faq = faqSanitized.faq;
    const edText = [ed.lead || "", ...(ed.pros || []), ...(ed.tradeoffs || []), ed.verdict || "", ...(ed.faq || []).map((f) => `${f.q} ${f.a}`)].join(" ");
    const lowerEd = edText.toLowerCase();
    const hitSlop = SLOP_WORDS.filter((w) => lowerEd.includes(w));
    const allowedNums = new Set([String(sources.length), String(supportedClaims.length), ...supportedClaims.flatMap((c) => c.statement.match(/\d+/g) || [])]);
    const extraNums = (edText.match(/\d+/g) || []).filter((n) => !allowedNums.has(n));
    const edIssues = [];
    if (edText.length < 220) edIssues.push("editorial_too_short");
    if (hitSlop.length > 0) edIssues.push(`marketing_slop:${hitSlop.join(",")}`);
    if (extraNums.length > 0) edIssues.push(`ungrounded_numbers:${[...new Set(extraNums)].join(",")}`);
    if ((ed.faq || []).length < 2) edIssues.push("insufficient_faq_for_indexability");
    polish = { editorial: ed, indexabilityPassed: edIssues.length === 0, indexabilityIssues: edIssues };
  }
  // Мягкий lint: стилистическая шероховатость — как предупреждения в
  // отчёте (editorial_warnings). НЕ влияет на indexabilityPassed/AUTO_APPROVED:
  // готовая подтверждённая карточка не выбрасывается в карантин из-за
  // мелкой стилистики. Проверки на разрыв фактов остаются жёсткими.
  const SOFT_PHRASES = ["позиция каталога", "представляет собой", "обеспечивает", "предназначен"];
  const editorialWarnings = [];
  const _edText = [(polish.editorial.lead || ""), ...(polish.editorial.pros || []), ...(polish.editorial.tradeoffs || []), (polish.editorial.verdict || "")].join(" ");
  const _lower = _edText.toLowerCase();
  for (const ph of SOFT_PHRASES) {
    if (_lower.includes(ph)) editorialWarnings.push(`template_phrase:${ph}`);
  }
  for (const [i, f] of (polish.editorial.faq || []).entries()) {
    const q = String((f && f.q) || "").trim();
    if (!q) editorialWarnings.push(`empty_faq_q:${i}`);
    else if (!q.endsWith("?") && !q.endsWith("？")) editorialWarnings.push(`faq_not_question:${i}`);
  }
  const autoApproved = seoDecision === "APPROVE" && qgDecision === "APPROVE" && polish.indexabilityPassed;
  const status = autoApproved ? "AUTO_APPROVED" : "QUARANTINED";
  // Единственный владелец статусов — scripts/card-status.mjs. Доказанность workflow
  // берём из helper по явному run_id; при ошибке helper статус = missing, не stale.
  let workflowEvidence = null;
  const wf = spawnSync(process.env.MC_PYTHON || "py", ["-u", "-m", "research.use_case_status", "research", slug, latest], { encoding: "utf8" });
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
    semanticVerifierFailed: Boolean(semanticVerifierFailed),
    semanticVerifierReason: semanticVerifierReason || null,
    editorial: polish.editorial,
    editorial_warnings: editorialWarnings,
    editorial_faq_sanitized: faqSanitized ? faqSanitized.removed : [],
    rejectedClaims,
    cardVersion: composed.cardVersion,
  };
  fs.writeFileSync(path.join(runDir, "draft-report.json"), JSON.stringify(report, null, 2), "utf8");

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

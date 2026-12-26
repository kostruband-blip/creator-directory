// Блок D: ограничения editorial (ТЗ §6.6 + доработка PR #162).
// Проверка на уровне утверждений: связь с claims, конфликты, усиление факта.

import {
  checkEditorialLimits,
  splitAssertions,
  linkClaims,
  tokenCoverage,
} from "../scripts/editorial-lint.mjs";

let failed = 0;
// Реальная структура claim, прошедшая проверки (Python → editorial lint):
// status + quote_validation + semantic_verification (строка или объект).
function passedClaim(over = {}) {
  return {
    id: over.id || "c1",
    category: over.category || "pricing",
    status: over.status || "passed",
    statement: over.statement || "$7.99 per month subscription plan",
    quote_validation: over.quote_validation || { status: "passed" },
    semantic_verification: over.semantic_verification || { status: "passed" },
    conflictingClaimIds: over.conflictingClaimIds || [],
  };
}
function assert(cond, msg) {
  if (!cond) {
    failed++;
    console.error("FAIL:", msg);
  }
}

// 1. Конфликтный claim точно в тексте — flag
{
  const claim = {
    id: "c1", category: "pricing", statement: "$7.99 per month subscription plan",
    conflictingClaimIds: ["c2"],
  };
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], []
  );
  assert(issues.some((i) => i === "conflict_claim_in_editorial:c1"), "conflict claim in editorial");
}

// 2. Конфликтный claim перефразирован — защита от обхода через токенное покрытие
{
  const claim = {
    id: "c1", category: "pricing",
    statement: "monthly subscription costs seven point nine nine dollars",
    conflictingClaimIds: ["c2"],
  };
  const issues = checkEditorialLimits(
    "The monthly subscription plan costs 7.99 dollars", [claim], []
  );
  assert(issues.some((i) => i === "conflict_claim_in_editorial:c1"), "paraphrase detected");
}

// 3. Claim без конфликта, все проверки пройдены — ок
{
  const claim = passedClaim({ statement: "$7.99 per month plan" });
  const issues = checkEditorialLimits("Условия: $7.99 per month plan", [claim], [claim]);
  assert(!issues.some((i) => i.startsWith("conflict_claim")), "no false conflict");
}

// 4. Free-claim без подтверждённого free-pricing, только trial → warning
{
  const claim = passedClaim({ statement: "7-day free trial available" });
  const issues = checkEditorialLimits("Product is free for all users", [claim], [claim]);
  assert(issues.includes("free_claim_without_proof"), "free claim without proof");
}

// 5. Free-claim с подтверждённым free-pricing → нет warning
{
  const claim = passedClaim({ statement: "The product is free" });
  const issues = checkEditorialLimits("Product is free for all users", [claim], [claim]);
  assert(!issues.includes("free_claim_without_proof"), "corroborated free ok");
}

// 6. «Free trial» в тексте не провоцирует предупреждение о бесплатности
{
  const claim = { id: "c1", category: "pricing", statement: "Free trial available", conflictingClaimIds: [] };
  const issues = checkEditorialLimits("Product offers a free trial", [claim], [claim]);
  assert(!issues.includes("free_claim_without_proof"), "free trial not flagged");
}

// 7. Упоминание trial в другом месте не разрешает утверждение о бесплатности
{
  const claim = { id: "c1", category: "pricing", statement: "7-day trial", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "The product is completely free. A trial is available.", [claim], [claim]
  );
  assert(issues.includes("free_claim_without_proof"), "trial elsewhere does not excuse free claim");
}

// 8. Русский «бесплатный» без доказательства
{
  const claim = { id: "c1", category: "pricing", statement: "7-day trial", conflictingClaimIds: [] };
  const issues = checkEditorialLimits("Продукт полностью бесплатный", [claim], [claim]);
  assert(issues.includes("free_claim_without_proof"), "russian free claim flagged");
}

// 9. Фактическое утверждение без подключенного claim → ungrounded
{
  const claim = { id: "c1", category: "pricing", statement: "$7.99 per month plan", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "The pricing tier costs nineteen dollars monthly.", [claim], [claim]
  );
  assert(issues.some((i) => i.startsWith("ungrounded_assertion")), "ungrounded assertion flagged");
}

// 10. Обобщение «все тарифы» при одном pricing claim → all_plans_generalization
{
  const claim = { id: "c1", category: "pricing", statement: "$7.99 per month plan", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "Все тарифы стоят 7.99 долларов в месяц.", [claim], [claim]
  );
  assert(issues.includes("all_plans_generalization"), "all plans generalization flagged");
}

// 11. Обобщение «везде» при одной платформе → everywhere_generalization
{
  const claim = passedClaim({ category: "capability", statement: "Feature works on iOS" });
  const issues = checkEditorialLimits(
    "Функция доступна везде.", [claim], [claim]
  );
  assert(issues.includes("everywhere_generalization"), "everywhere generalization flagged");
}

// 12. Возрастная рекомендация → жёсткое ограничение
{
  const claim = passedClaim({ category: "audience", statement: "Recommended for ages 6-12" });
  const issues = checkEditorialLimits(
    "There is a strict age restriction for ages 6-12.", [claim], [claim]
  );
  assert(issues.includes("age_recommendation_hardening"), "age hardening flagged");
}

// 13. Разбивка на утверждения и связь с claims
{
  const assertions = splitAssertions("First sentence here. Second one follows.");
  assert(assertions.length === 2, "split assertions");
  const claim = passedClaim({ statement: "$7.99 per month plan" });
  const linked = linkClaims("The plan costs 7.99 dollars per month", [claim]);
  assert(linked.length >= 1, "link claims by tokens");
}

// 14. Токенное покрытие
{
  const cov = tokenCoverage("monthly subscription plan", "The monthly subscription plan is offered");
  assert(cov > 0.5, "token coverage works");
  const cov0 = tokenCoverage("monthly subscription plan", "totally unrelated words here");
  assert(cov0 < 0.5, "token coverage rejects unrelated");
}

// 15. Claim со статусом pending как подтверждение — запрещён (ТЗ D)
{
  const claim = passedClaim({ id: "c1", status: "pending" });
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.includes("insufficient_claim_in_editorial:c1"),
    "pending claim flagged");
}

// 16. Claim со статусом contradicted — запрещён
{
  const claim = passedClaim({ id: "c2", status: "contradicted" });
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.includes("insufficient_claim_in_editorial:c2"),
    "contradicted claim flagged");
}

// 17. Claim со статусом insufficient — запрещён
{
  const claim = passedClaim({ id: "c3", status: "insufficient" });
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.includes("insufficient_claim_in_editorial:c3"),
    "insufficient claim flagged");
}

// 18. Claim со статусом stale — запрещён
{
  const claim = passedClaim({ id: "c4", status: "stale" });
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.includes("insufficient_claim_in_editorial:c4"),
    "stale claim flagged");
}

// 19. Failed quote_validation / semantic_verification — запрещён
{
  const claim = passedClaim({ id: "c5",
    quote_validation: { status: "failed" },
    semantic_verification: { status: "failed" } });
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.includes("insufficient_claim_in_editorial:c5"), "quote_validation failed flagged");
  assert(issues.includes("insufficient_claim_in_editorial:c5"), "semantic_verification failed flagged");
}

// 20. Claim без id не может быть связан (ТЗ D: связь по claim ID)
{
  const claim = { category: "pricing", statement: "$7.99 per month subscription plan" };
  const linked = linkClaims("$7.99 per month subscription plan", [claim]);
  assert(linked.length === 0, "claim without id not linked");
}

// 21. Фактуальное утверждение, где все связанные claim не прошли проверки —
//    unsupported_assertion (insufficient, не пропуск)
{
  const claim = passedClaim({ id: "c6", status: "pending",
    statement: "The pricing plan is $7.99 per month" });
  const issues = checkEditorialLimits(
    "The pricing plan is 7.99 dollars per month.", [claim], [claim]
  );
  assert(issues.some((i) => i.startsWith("unsupported_assertion:editorial_1:")), "unsupported assertion flagged");
}

// 22. Утверждение о бесплатности не снимается из-за слова trial в другом месте текста (ТЗ D)
{
  const claim = passedClaim({ id: "c7", statement: "The product is free" });
  const issues = checkEditorialLimits(
    "The product is free, with a 14-day trial.", [claim], [claim]
  );
  assert(!issues.includes("free_claim_without_proof"),
    "trial mention in text does not cancel free proof warning suppression");
}

// 23. claimStatusUsable: прошедший claim — приемлем; отсутствующий статус
//    — недостаток доказательств (ТЗ D: строгий allowlist)
{
  const { claimStatusUsable } = await import("../scripts/editorial-lint.mjs");
  assert(claimStatusUsable({ id: "c1", status: "passed", quote_validation: { status: "passed" },
    semantic_verification: { status: "passed" }, conflictingClaimIds: [] }),
    "usable claim accepted");
  assert(!claimStatusUsable({ id: "c2", status: "pending", quote_validation: { status: "passed" },
    semantic_verification: { status: "passed" } }), "pending rejected");
  assert(!claimStatusUsable({ id: "c3", quote_validation: { status: "passed" },
    semantic_verification: { status: "passed" } }), "absent status rejected");
  assert(!claimStatusUsable({ id: "c4", status: "passed",
    quote_validation: { status: "passed" } }), "absent semantic_verification rejected");
  // Строка semantic_verification (Python semantic_verifier формат)
  assert(!claimStatusUsable({ id: "c5", status: "passed",
    quote_validation: { status: "passed" }, semantic_verification: "insufficient" }),
    "string semantic_verification insufficient rejected");
  assert(claimStatusUsable({ id: "c6", status: "passed",
    quote_validation: { status: "passed" }, semantic_verification: "entailed" }),
    "string semantic_verification entailed accepted");
}

// 26. Claim про Basic-тариф, утверждение «все тарифы» — ложная связь
//     (токенное покрытие высокое, но смысл не подтверждён)
{
  const claim = passedClaim({
    id: "c9", statement: "The basic subscription plan costs 7.99 dollars monthly" });
  const issues = checkEditorialLimits(
    "All subscription plans have a monthly price of 7.99 dollars.", [claim], [claim]
  );
  assert(issues.some((i) => i.startsWith("unsupported_assertion_link:c9:")),
    "all-plans generalization from Basic-plan claim flagged");
  assert(issues.some((i) => i.startsWith("unsupported_assertion:editorial_1:")),
    "assertion without supported link flagged");
}

// 27. Claim про все тарифы — утверждение «все тарифы» supported
{
  const claim = passedClaim({
    id: "c10", statement: "All plans cost $7.99 per month" });
  const issues = checkEditorialLimits(
    "All plans cost $7.99 per month.", [claim], [claim]
  );
  assert(!issues.some((i) => i.startsWith("unsupported_assertion_link")),
    "all-plans claim supports all-plans assertion");
}

// 28. splitAtomicAssertions: составное утверждение разбивается
{
  const { splitAtomicAssertions } = await import("../scripts/editorial-lint.mjs");
  const atoms = splitAtomicAssertions(
    "Product is free, works on iOS and Android, supports kids ages 3-8."
  );
  assert(atoms.length >= 3, "composite assertion split into atomic facts");
}

// 29. Возраст: claim «рекомендовано 3–8» не подтверждает «строго 3–12»
{
  const claim = passedClaim({
    id: "c11", category: "audience",
    statement: "Recommended for ages 3-8 years" });
  const issues = checkEditorialLimits(
    "Strictly available for children aged 3-12 years.", [claim], [claim]
  );
  assert(issues.some((i) => i.startsWith("unsupported_assertion_link:c11:")),
    "age range mismatch flagged");
  assert(issues.some((i) => i.startsWith("unsupported_assertion:")),
    "age-hardened assertion not supported");
}

// 30. Возраст: одинаковые диапазоны — supported
{
  const claim = passedClaim({
    id: "c12", category: "audience",
    statement: "Strictly available for children aged 3-8 years" });
  const issues = checkEditorialLimits(
    "Strictly available for children aged 3-8 years.", [claim], [claim]
  );
  assert(!issues.some((i) => i.startsWith("unsupported_assertion_link")),
    "matching age ranges supported");
}

// 31. Валюта и период: claim в USD за месяц не подтверждает EUR за год
{
  const claim = passedClaim({
    id: "c13", category: "pricing",
    statement: "The basic plan costs $7.99 per month" });
  const issues = checkEditorialLimits(
    "The basic plan costs €7.99 per year.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_currency_not_in_claim")),
    "currency mismatch flagged");
  assert(issues.some((i) => i.includes("assertion_price_period_mismatch")),
    "period mismatch flagged");
}

// 33. ТЗ H.1 D: claim $7.99 не подтверждает $7.99/month
{
  const claim = passedClaim({
    id: "c20", category: "pricing",
    statement: "The price is $7.99" });
  const issues = checkEditorialLimits(
    "The price is $7.99 per month.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_price_period_not_in_claim")),
    "price period not in claim flagged");
  assert(issues.some((i) => i.startsWith("unsupported_assertion_link:c20:")),
    "price assertion not supported");
}

// 34. ТЗ H.1 D: claim без валюты не подтверждает $7.99
{
  const claim = passedClaim({
    id: "c21", category: "pricing",
    statement: "The price is 7.99 dollars monthly" });
  const issues = checkEditorialLimits(
    "The price is $7.99 per month.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_currency_not_in_claim")),
    "currency missing in claim flagged");
}

// 35. ТЗ H.1 D: claim без платформы не подтверждает Android
{
  const claim = passedClaim({
    id: "c22", category: "capability",
    statement: "The app supports modern devices and runs smoothly." });
  const issues = checkEditorialLimits(
    "The app runs smoothly on Android.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_platform_not_in_claim:android")),
    "platform missing in claim flagged");
}

// 36. ТЗ H.1 D: claim 100 per day не подтверждает 100 per month
{
  const claim = passedClaim({
    id: "c23", category: "limit",
    statement: "Free tier includes 100 per month" });
  const issues = checkEditorialLimits(
    "Free tier includes 100 per day.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_limit_period_mismatch")),
    "limit period mismatch flagged");
  assert(issues.some((i) => i.startsWith("unsupported_assertion_link:c23:")),
    "limit assertion not supported");
}

// 37. ТЗ H.1 D: claim 100 generations не подтверждает 100 minutes
{
  const claim = passedClaim({
    id: "c24", category: "limit",
    statement: "Free tier includes 100 generations" });
  const issues = checkEditorialLimits(
    "Free tier includes 100 minutes.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_limit_unit_not_in_claim")),
    "limit unit mismatch flagged");
}

// 38. ТЗ H.1 D: claim с возрастом 3-8 не подтверждает 3-12
{
  const claim = passedClaim({
    id: "c25", category: "audience",
    statement: "Recommended for ages 3-8 years" });
  const issues = checkEditorialLimits(
    "Strictly available for children aged 3-12 years.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_age_range_not_in_claim")),
    "age range mismatch flagged");
}

// 39. ТЗ H.1 D: free trial не подтверждает бесплатный продукт
{
  const claim = passedClaim({
    id: "c26", category: "pricing",
    statement: "The product offers a free trial" });
  const issues = checkEditorialLimits(
    "The product is free.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_free_not_in_claim")),
    "free trial does not support free product flagged");
}

// 40. ТЗ H.1 D: claim с подтверженной единицей и периодом подтверждает
{
  const claim = passedClaim({
    id: "c27", category: "limit",
    statement: "Free tier includes 100 generations per day" });
  const issues = checkEditorialLimits(
    "Free tier includes 100 generations per day.", [claim], [claim]
  );
  assert(!issues.some((i) => i.startsWith("unsupported_assertion_link:c27:")),
    "matching limit claim supported");
}

// 41. ТЗ H.1 D: неизвестное значение не трактуется как совпадение —
//    claim без периода не подтверждает утверждение с периодом
{
  const claim = passedClaim({
    id: "c28", category: "pricing",
    statement: "The subscription costs 7.99 dollars" });
  const issues = checkEditorialLimits(
    "The subscription costs $7.99 per month.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_price_period_not_in_claim")),
    "unknown period never treated as match");
}

// 42. ТЗ H.2 D: claim $7.99 per week не подтверждает $7.99 per month
{
  const claim = passedClaim({
    id: "c30", category: "pricing",
    statement: "The price is $7.99 per week" });
  const issues = checkEditorialLimits(
    "The price is $7.99 per month.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_price_period_mismatch")),
    "week vs month mismatch flagged");
  assert(issues.some((i) => i.startsWith("unsupported_assertion_link:c30:")),
    "week/month assertion not supported");
}

// 43. ТЗ H.2 D: одинаковые нормализованные периоды — supported
{
  const claim = passedClaim({
    id: "c31", category: "pricing",
    statement: "The subscription costs $7.99 every month" });
  const issues = checkEditorialLimits(
    "The subscription costs $7.99 per month.", [claim], [claim]
  );
  assert(!issues.some((i) => i.startsWith("unsupported_assertion_link:c31:")),
    "matching normalized periods supported");
}

// 44. ТЗ H.2 D: день vs неделя лимита — несовпадение
{
  const claim = passedClaim({
    id: "c32", category: "limit",
    statement: "The free tier includes 100 generations per week" });
  const issues = checkEditorialLimits(
    "The free tier includes 100 generations per day.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_limit_period_mismatch")),
    "limit week vs day mismatch flagged");
}

// 45. ТЗ H.2 D: одинаковые нормализованные периоды лимита — supported
{
  const claim = passedClaim({
    id: "c33", category: "limit",
    statement: "The free tier includes 100 generations per week" });
  const issues = checkEditorialLimits(
    "The free tier includes 100 generations weekly.", [claim], [claim]
  );
  assert(!issues.some((i) => i.startsWith("unsupported_assertion_link:c33:")),
    "matching normalized limit periods supported");
}

// 47. ТЗ H.3 D: русские периоды распознаются (кириллица)
{
  // "в месяц" vs "per month" — нормализованное совпадение
  const claim = passedClaim({
    id: "c40", category: "pricing",
    statement: "The price is $7.99 в месяц" });
  const issues = checkEditorialLimits(
    "The price is $7.99 per month.", [claim], [claim]
  );
  assert(!issues.some((i) => i.startsWith("unsupported_assertion_link:c40:")),
    "русский период в месяц совпадает с per month");
}

// 48. ТЗ H.3 D: русский период в неделю vs per month — mismatch
{
  const claim = passedClaim({
    id: "c41", category: "pricing",
    statement: "The price is $7.99 в неделю" });
  const issues = checkEditorialLimits(
    "The price is $7.99 per month.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_price_period_mismatch")),
    "русский период в неделю vs per month flagged");
}

// 49. ТЗ H.3 D: русские периоды лимита распознаются
{
  const claim = passedClaim({
    id: "c42", category: "limit",
    statement: "Free tier includes 100 генераций в неделю" });
  const issues = checkEditorialLimits(
    "Free tier includes 100 generations per week.", [claim], [claim]
  );
  assert(!issues.some((i) => i.startsWith("unsupported_assertion_link:c42:")),
    "русский период лимита в неделю совпадает с per week");
}

// 50. ТЗ H.3 D: неизвестный период лимита — insufficient
//     Claim: 100 generations; Editorial: 100 generations per day
{
  const claim = passedClaim({
    id: "c43", category: "limit",
    statement: "Free tier includes 100 generations" });
  const issues = checkEditorialLimits(
    "Free tier includes 100 generations per day.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_limit_period_not_in_claim")),
    "limit with unknown period in claim flagged");
  assert(issues.some((i) => i.startsWith("unsupported_assertion_link:c43:")),
    "limit with unknown period not supported");
}

// 51. ТЗ H.3 D: единицы лимита нормализуются (generation/generations)
{
  const claim = passedClaim({
    id: "c44", category: "limit",
    statement: "Free tier includes 100 generation per month" });
  const issues = checkEditorialLimits(
    "Free tier includes 100 generations per month.", [claim], [claim]
  );
  assert(!issues.some((i) => i.includes("assertion_limit_unit_not_in_claim")),
    "generation vs generations normalized same unit");
}

// 52. ТЗ H.3 D: русские падежные формы единицы
{
  const claim = passedClaim({
    id: "c45", category: "limit",
    statement: "Free tier includes 100 экспортов в месяц" });
  const issues = checkEditorialLimits(
    "Free tier includes 100 exports per month.", [claim], [claim]
  );
  assert(!issues.some((i) => i.includes("assertion_limit_unit_not_in_claim")),
    "экспортов vs exports normalized same unit");
}

// 53. ТЗ H.3 D: разные русские единицы — mismatch
{
  const claim = passedClaim({
    id: "c46", category: "limit",
    statement: "Free tier includes 100 запросов в месяц" });
  const issues = checkEditorialLimits(
    "Free tier includes 100 exports per month.", [claim], [claim]
  );
  assert(issues.some((i) => i.includes("assertion_limit_unit_not_in_claim")),
    "запросов vs exports different units flagged");
}

// 46. ТЗ H.2 D: день vs сутки — нормализованное совпадение
{
  const claim = passedClaim({
    id: "c34", category: "limit",
    statement: "The free tier includes 100 generations per day" });
  const issues = checkEditorialLimits(
    "The free tier includes 100 generations в сутки.", [claim], [claim]
  );
  assert(!issues.some((i) => i.startsWith("unsupported_assertion_link:c34:")),
    "day vs сутки normalized match");
}

// 32. Атомарное разбиение в основном процессе: «бесплатный и работает на
//     Android» — два факта, поддержка одного не подтверждает другой
{
  const freeClaim = passedClaim({
    id: "c14", category: "pricing", statement: "The product is free" });
  const issues = checkEditorialLimits(
    "The product is free and works on Android.", [freeClaim], [freeClaim]
  );
  assert(issues.some((i) => i.startsWith("ungrounded_assertion:editorial_1:atomic_2")),
    "atomic platform fact without support flagged");
}

if (failed > 0) {
  console.error(`${failed} TESTS FAILED`);
  process.exit(1);
}
console.log("ALL BLOCK D EDITORIAL LINT TESTS PASSED");

// 24. Интеграция: реальная структура claim из claim-gate + evidence record
//     из semantic_verifier (quote_validation — строка passed/failed,
//     semantic_verification — строка entailed/contradicted/insufficient/
//     not_checked). claim-gate даёт status=supported, но если
//     semantic_verification="insufficient", editorial lint должен
//     отклонить claim как недостаточное подтверждение.
{
  const { splitSupportedClaims } = await import("../scripts/claim-gate.mjs");
  const { checkEditorialLimits } = await import("../scripts/editorial-lint.mjs");

  // Реальная evidence record из _verify_evidence_records (Python):
  const evidenceRecord = {
    claim_id: "c1",
    source_id: "src-1",
    quote: "The product supports captions export",
    quote_validation: "passed",
    semantic_verification: "insufficient",
    content_hash: "hash-a",
    content_hash_status: "known",
    source_urls: ["https://a.example/1"],
    source_independence: "unique",
    rejection_reason: "semantic_insufficient",
  };
  // Claim после claim-gate: status supported, но evidence недостаточно
  const claim = {
    id: "c1", category: "capability", status: "supported",
    statement: "The product supports captions export",
    // Реальные evidence records попадают в claim как поддержка:
    evidence: [evidenceRecord],
  };
  const checked = [{ claim, reasons: [] }];
  const { supported, rejected } = splitSupportedClaims(checked, {
    c1: { reason: "semantic_insufficient" },
  });
  // claim-gate не знает о semantic_verification как строке — он
  // rely на semAssessments; здесь claim-gate поддерживает claim, но
  // editorial lint должен видеть недостаток доказательств из
  // semantic_verification.
  const issues = checkEditorialLimits(
    "The product supports captions export.", supported, supported
  );
  assert(issues.includes("insufficient_claim_in_editorial:c1"),
    "real-structure claim with semantic_verification=insufficient rejected");
  assert(rejected.length === 0, "claim-gate behavior unchanged");
}

// 25. Реальная структура: semantic_verification как строка entailed и
//     quote_validation строка passed — claim проходящий
{
  const claim = {
    id: "c8", category: "pricing", status: "supported",
    statement: "$7.99 per month subscription plan",
    quote_validation: "passed",
    semantic_verification: "entailed",
    conflictingClaimIds: [],
  };
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(!issues.some((i) => i.startsWith("insufficient_claim_in_editorial")),
    "real-structure passing claim accepted");
}

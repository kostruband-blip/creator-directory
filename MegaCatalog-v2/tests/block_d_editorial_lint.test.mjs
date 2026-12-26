// Блок D: ограничения editorial (ТЗ §6.6 + доработка PR #162).
// Проверка на уровне утверждений: связь с claims, конфликты, усиление факта.

import {
  checkEditorialLimits,
  splitAssertions,
  linkClaims,
  tokenCoverage,
} from "../scripts/editorial-lint.mjs";

let failed = 0;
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

// 3. Claim без конфликта в editorial — ок
{
  const claim = { id: "c1", category: "pricing", statement: "$7.99 per month plan", conflictingClaimIds: [] };
  const issues = checkEditorialLimits("Условия: $7.99 per month plan", [claim], [claim]);
  assert(!issues.some((i) => i.startsWith("conflict_claim")), "no false conflict");
}

// 4. Free-claim без подтверждённого free-pricing, только trial → warning
{
  const claim = { id: "c1", category: "pricing", statement: "7-day free trial available", conflictingClaimIds: [] };
  const issues = checkEditorialLimits("Product is free for all users", [claim], [claim]);
  assert(issues.includes("free_claim_without_proof"), "free claim without proof");
}

// 5. Free-claim с подтверждённым free-pricing → нет warning
{
  const claim = { id: "c1", category: "pricing", statement: "The product is free", conflictingClaimIds: [] };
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
  const claim = { id: "c1", category: "capability", statement: "Feature works on iOS", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "Функция доступна везде.", [claim], [claim]
  );
  assert(issues.includes("everywhere_generalization"), "everywhere generalization flagged");
}

// 12. Возрастная рекомендация → жёсткое ограничение
{
  const claim = { id: "c1", category: "audience", statement: "Recommended for ages 6-12", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "There is a strict age restriction for ages 6-12.", [claim], [claim]
  );
  assert(issues.includes("age_recommendation_hardening"), "age hardening flagged");
}

// 13. Разбивка на утверждения и связь с claims
{
  const assertions = splitAssertions("First sentence here. Second one follows.");
  assert(assertions.length === 2, "split assertions");
  const claim = { id: "c1", category: "pricing", statement: "$7.99 per month plan", conflictingClaimIds: [] };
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
  const claim = { id: "c1", category: "pricing", status: "pending",
    statement: "$7.99 per month subscription plan", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.some((i) => i.startsWith("insufficient_claim_in_editorial:c1:")),
    "pending claim flagged");
}

// 16. Claim со статусом contradicted — запрещён
{
  const claim = { id: "c2", category: "pricing", status: "contradicted",
    statement: "$7.99 per month subscription plan", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.some((i) => i === "insufficient_claim_in_editorial:c2:contradicted"),
    "contradicted claim flagged");
}

// 17. Claim со статусом insufficient — запрещён
{
  const claim = { id: "c3", category: "pricing", status: "insufficient",
    statement: "$7.99 per month subscription plan", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.some((i) => i.startsWith("insufficient_claim_in_editorial:c3:")),
    "insufficient claim flagged");
}

// 18. Claim со статусом stale — запрещён
{
  const claim = { id: "c4", category: "pricing", status: "stale",
    statement: "$7.99 per month subscription plan", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.some((i) => i.startsWith("insufficient_claim_in_editorial:c4:")),
    "stale claim flagged");
}

// 19. Failed quote_validation / semantic_verification — запрещён
{
  const claim = { id: "c5", category: "pricing",
    quote_validation: { status: "failed" },
    semantic_verification: { status: "failed" },
    statement: "$7.99 per month subscription plan", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "Условия: $7.99 per month subscription plan", [claim], [claim]
  );
  assert(issues.some((i) => i === "quote_validation_failed_claim:c5"), "quote_validation failed flagged");
  assert(issues.some((i) => i === "semantic_verification_failed_claim:c5"), "semantic_verification failed flagged");
}

// 20. Claim без id не может быть связан (ТЗ D: связь по claim ID)
{
  const claim = { category: "pricing", statement: "$7.99 per month subscription plan", conflictingClaimIds: [] };
  const linked = linkClaims("$7.99 per month subscription plan", [claim]);
  assert(linked.length === 0, "claim without id not linked");
}

// 21. Фактуальное утверждение, где все связанные claim не прошли проверки —
//    unsupported_assertion (insufficient, не пропуск)
{
  const claim = { id: "c6", category: "pricing", status: "pending",
    statement: "The pricing plan is $7.99 per month", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "The pricing plan is 7.99 dollars per month.", [claim], [claim]
  );
  assert(issues.includes("unsupported_assertion:editorial_1"), "unsupported assertion flagged");
}

// 22. Утверждение о бесплатности не снимается из-за слова trial в другом месте текста (ТЗ D)
{
  const claim = { id: "c7", category: "pricing", statement: "The product is free", conflictingClaimIds: [] };
  const issues = checkEditorialLimits(
    "The product is free, with a 14-day trial.", [claim], [claim]
  );
  assert(!issues.includes("free_claim_without_proof"),
    "trial mention in text does not cancel free proof warning suppression");
}

// 23. claimStatusUsable: прошедший claim — приемлем
{
  const { claimStatusUsable } = await import("../scripts/editorial-lint.mjs");
  assert(claimStatusUsable({ id: "c1", status: "passed", quote_validation: { status: "passed" },
    semantic_verification: { status: "passed" }, conflictingClaimIds: [] }),
    "usable claim accepted");
}

if (failed > 0) {
  console.error(`${failed} TESTS FAILED`);
  process.exit(1);
}
console.log("ALL BLOCK D EDITORIAL LINT TESTS PASSED");

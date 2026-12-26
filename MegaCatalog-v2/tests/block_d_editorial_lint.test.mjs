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

if (failed > 0) {
  console.error(`${failed} TESTS FAILED`);
  process.exit(1);
}
console.log("ALL BLOCK D EDITORIAL LINT TESTS PASSED");

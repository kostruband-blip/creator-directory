// Блок D: ограничения editorial (ТЗ §6.6).
// Тесты проверок checkEditorialLimits.

import { checkEditorialLimits } from "../scripts/editorial-lint.mjs";

let failed = 0;
function assert(cond, msg) {
  if (!cond) {
    failed++;
    console.error("FAIL:", msg);
  }
}

// 1. Неразрешённый конфликт — claim с conflictingClaimIds не должен идти в editorial
{
  const claim = {
    id: "c1", category: "pricing", statement: "$7.99 per month plan",
    conflictingClaimIds: ["c2"],
  };
  const issues = checkEditorialLimits("Условия: $7.99 per month plan", [claim]);
  assert(issues.some((i) => i === "conflict_claim_in_editorial:c1"), "conflict claim in editorial");
}

// 2. Claim без конфликта в editorial — ок
{
  const claim = { id: "c1", category: "pricing", statement: "$7.99 per month plan", conflictingClaimIds: [] };
  const issues = checkEditorialLimits("Условия: $7.99 per month plan", [claim]);
  assert(!issues.some((i) => i.startsWith("conflict_claim")), "no false conflict");
}

// 3. Free-claim без подтверждённого free-pricing, только trial → warning
{
  const claim = { id: "c1", category: "pricing", statement: "7-day free trial available", conflictingClaimIds: [] };
  const issues = checkEditorialLimits("Product is free for all users", [claim]);
  assert(issues.includes("free_claim_without_proof"), "free claim without proof");
}

// 4. Free-claim с подтверждённым free-pricing → нет warning
{
  const claim = { id: "c1", category: "pricing", statement: "The product is free", conflictingClaimIds: [] };
  const issues = checkEditorialLimits("Product is free for all users", [claim]);
  assert(!issues.includes("free_claim_without_proof"), "corroborated free ok");
}

// 5. Free-claim вместе со словом trial — не предупреждение
{
  const claim = { id: "c1", category: "pricing", statement: "Free trial available", conflictingClaimIds: [] };
  const issues = checkEditorialLimits("Product offers a free trial", [claim]);
  assert(!issues.includes("free_claim_without_proof"), "free trial not flagged");
}

// 6. Russion «бесплатный» без доказательства
{
  const claim = { id: "c1", category: "pricing", statement: "7-day trial", conflictingClaimIds: [] };
  const issues = checkEditorialLimits("Продукт полностью бесплатный", [claim]);
  assert(issues.includes("free_claim_without_proof"), "russian free claim flagged");
}

if (failed > 0) {
  console.error(`${failed} TESTS FAILED`);
  process.exit(1);
}
console.log("ALL BLOCK D EDITORIAL LINT TESTS PASSED");

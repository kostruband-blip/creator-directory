// Интеграционный тест: claim-gate (Блок C) + editorial-lint (Блок D)
// работают вместе на фикстуре Curious World (цена + пробный + недоступность).

import { splitSupportedClaims } from "../scripts/claim-gate.mjs";
import { checkEditorialLimits } from "../scripts/editorial-lint.mjs";

let failed = 0;
function assert(cond, msg) {
  if (!cond) {
    failed++;
    console.error("FAIL:", msg);
  }
}

// Фикстура: два claims — один с неразрешённым конфликтом, один чистый
const claims = [
  {
    id: "c1", category: "pricing", statement: "$7.99 per month subscription plan",
    status: "supported", evidenceIds: ["ev-1"],
    conflictingClaimIds: ["c2"],
  },
  {
    id: "c2", category: "caveat", statement: "Subscription currently unavailable for new sign-ups",
    status: "supported", evidenceIds: ["ev-2"],
    conflictingClaimIds: ["c1"],
  },
  {
    id: "c3", category: "capability", statement: "The product supports captions",
    status: "supported", evidenceIds: ["ev-3"],
    conflictingClaimIds: [],
  },
];

// 1. claim-gate: конфликтный claim не переходит в supported, остальные — проходят
{
  const checked = claims.map((c) => ({ claim: c, reasons: [] }));
  const { supported, rejected } = splitSupportedClaims(checked, {});
  assert(supported.length === 1 && supported[0].id === "c3", "only non-conflicted claim supported");
  assert(rejected.length === 2, "conflicted claims rejected");
  const c1rej = rejected.find((r) => r.id === "c1");
  assert(c1rej.status === "conflicted", "c1 marked conflicted");
  assert(c1rej.reason.startsWith("unresolved_source_conflict"), "c1 reason is unresolved conflict");
}

// 2. editorial-lint: спорное утверждение в editorial блокируется
{
  const allClaims = claims;
  const supportedOnly = [claims[2]];
  const text = "The product costs $7.99 per month subscription plan and supports captions.";
  const issues = checkEditorialLimits(text, allClaims, supportedOnly);
  assert(
    issues.some((i) => i === "conflict_claim_in_editorial:c1"),
    "conflicted claim in editorial flagged"
  );
}

// 3. editorial-lint: без конфликта — чистый текст проходит
{
  const allClaims = claims;
  const supportedOnly = [claims[2]];
  const text = "The product supports captions for video content.";
  const issues = checkEditorialLimits(text, allClaims, supportedOnly);
  assert(
    !issues.some((i) => i.startsWith("conflict_claim")),
    "clean editorial has no conflict flags"
  );
}

// 4. editorial-lint: trial-claim не доказывает бесплатность (Duolingo)
{
  const trialClaim = {
    id: "c9", category: "pricing", statement: "7-day free trial available",
    status: "supported", conflictingClaimIds: [],
  };
  const issues = checkEditorialLimits(
    "The product is free for all users.", [trialClaim], [trialClaim]
  );
  assert(issues.includes("free_claim_without_proof"), "trial does not prove free");
}

// 5. claim-gate: sem-reasons переносятся в rejected
{
  const checked = [
    { claim: { id: "c1", category: "pricing", statement: "x", status: "insufficient", conflictingClaimIds: [] },
      reasons: ["Insufficient valid Evidence"] },
  ];
  const { supported, rejected } = splitSupportedClaims(checked, {
    c1: { verdict: "inconclusive", reason: "missing_numbers_in_excerpt:7.99" },
  });
  assert(supported.length === 0, "insufficient claim not supported");
  assert(rejected[0].reason === "missing_numbers_in_excerpt:7.99", "sem reason preserved");
}

if (failed > 0) {
  console.error(`${failed} TESTS FAILED`);
  process.exit(1);
}
console.log("ALL INTEGRATION TESTS PASSED");

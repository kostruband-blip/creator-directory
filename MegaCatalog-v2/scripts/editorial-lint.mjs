// Блок D (ТЗ §6.6): ограничения editorial.
// Проверки, которые не позволяют editorial выдавать предположения за факты:
// - неразрешённые конфликты (claim с conflictingClaimIds не идут в editorial);
// - неподтверждённая бесплатность (free-claim без corroborated free pricing).

export const SLOP_WORDS = ["инновационн", "революционн", "лучший на рынке", "идеальное решение", "уникальная платформа"];

const FREE_CLAIM_PAT = /(^|[^a-z])free(?: of charge)?\b|бесплатно|бесплатный|бесплатная/i;
const TRIAL_PAT = /trial|пробный|пробный период|test/i;

export function checkEditorialLimits(combinedText, supportedClaims) {
  const issues = [];
  // Неразрешённый конфликт: editorial не должен выдавать спорное
  // утверждение как факт — claims с conflictingClaimIds исключаются.
  for (const c of supportedClaims) {
    if ((c.conflictingClaimIds || []).length > 0 && combinedText.includes(c.statement)) {
      issues.push(`conflict_claim_in_editorial:${c.id}`);
    }
  }
  // Бесплатность: editorial не должен заявлять продукт как free, если
  // подтверждён только бесплатный пробный период (trial).
  const corroboratedFree = supportedClaims.some(
    (c) => c.category === "pricing"
      && FREE_CLAIM_PAT.test(c.statement || "")
      && !TRIAL_PAT.test(c.statement || "")
  );
  const editorialFreeClaim = FREE_CLAIM_PAT.test(combinedText || "") && !TRIAL_PAT.test(combinedText || "");
  if (editorialFreeClaim && !corroboratedFree) {
    issues.push("free_claim_without_proof");
  }
  return issues;
}

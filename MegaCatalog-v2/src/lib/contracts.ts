export type Locale = "ru" | "uk" | "en";
export type SourceType = "official" | "docs" | "pricing" | "independent" | "community";
export type ClaimCategory = "capability" | "pricing" | "limit" | "audience" | "alternative" | "caveat";
export type ClaimStatus = "pending" | "supported" | "contradicted" | "stale" | "insufficient";
/**
 * EvidenceClass — семантическая грань между типами информации (doc §"разделение факта,
 * пользовательского опыта и вывода"). Нельзя выдавать опыт пользователя за подтверждённый
 * факт и нельзя выдавать аналитический вывод за проверенный результат.
 * - "fact":      подтверждённый факт (разработчик/официальные материалы: capability/pricing/limit).
 * - "experience": подтверждённый пользовательский опыт (отзывы, обзоры, сообщества — не гарантия).
 * - "inference": аналитический вывод (вывод из подтверждённых фактов и сценариев, не результат испытания).
 */
export type EvidenceClass = "fact" | "experience" | "inference";
export type ItemKind = "tool" | "ai_service" | "automation_platform";
export type ReviewStage = "fact_check" | "seo_review" | "quality_gate" | "human_review";
export type GateDecision = "APPROVE" | "REVISE" | "REJECT";
export type ReviewerRole = "architect" | "developer" | "human";

export interface Source {
  id: string; url: string; publisher: string; type: SourceType;
  publishedAt: string | null; fetchedAt: string; checkedAt: string;
  context: string; synthetic?: boolean;
}
export interface Evidence {
  id: string; sourceId: string; excerpt: string; locator: string;
  capturedAt: string; synthetic?: boolean;
}
export interface Claim {
  id: string; itemId: string; category: ClaimCategory; statement: string;
  volatile: boolean; reviewAfter: string | null; status: ClaimStatus;
  evidenceIds: string[]; contradictingEvidenceIds: string[];
  evidenceClass?: EvidenceClass;
  synthetic?: boolean;
}
export interface CatalogItem {
  id: string; slug: string; name: string; kind: ItemKind;
  defaultLocale: Locale; publishedVersionId: string | null; synthetic?: boolean;
}
export interface CardVersion {
  id: string; itemId: string; version: number; locale: Locale; summary: string;
  claimIds: string[]; editorialNotes: string[];
  unknownFields: Array<{ field: string; reason: string }>;
  createdAt: string; synthetic?: boolean;
}
export interface Review {
  id: string; versionId: string; stage: ReviewStage; decision: GateDecision;
  reviewer: ReviewerRole; reasons: string[]; createdAt: string; synthetic?: boolean;
}
export interface CatalogDataset {
  sources: Source[]; evidence: Evidence[]; claims: Claim[];
  items: CatalogItem[]; cardVersions: CardVersion[]; reviews: Review[];
}

const LOCALES = new Set(["ru", "uk", "en"]);
const SOURCE_TYPES = new Set(["official", "docs", "pricing", "independent", "community"]);
const CLAIM_CATEGORIES = new Set(["capability", "pricing", "limit", "audience", "caveat", "alternative"]);
const CLAIM_STATUSES = new Set(["pending", "supported", "contradicted", "stale", "insufficient"]);
const EVIDENCE_CLASSES = new Set(["fact", "experience", "inference"]);
const ITEM_KINDS = new Set(["tool", "ai_service", "automation_platform"]);
const REVIEW_STAGES = new Set(["fact_check", "seo_review", "quality_gate", "human_review"]);
const GATE_DECISIONS = new Set(["APPROVE", "REVISE", "REJECT"]);
const REVIEWER_ROLES = new Set(["architect", "developer", "human"]);

const ID_RE = /^[a-zA-Z0-9][a-zA-Z0-9._-]{1,79}$/;
const SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const ISO_RE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,3})?(Z|[+-]\d{2}:\d{2})$/;

const isObj = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
export const isValidId = (v: unknown): v is string =>
  typeof v === "string" && ID_RE.test(v);

export function isValidCalendarDate(v: unknown): v is string {
  if (typeof v !== "string") return false;
  const m = DATE_RE.exec(v);
  if (!m) return false;
  const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
  if (mo < 1 || mo > 12 || d < 1 || d > 31) return false;
  const dt = new Date(Date.UTC(y, mo - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === mo - 1 && dt.getUTCDate() === d;
}

export function isValidIsoTimestamp(v: unknown): v is string {
  if (typeof v !== "string") return false;
  const m = ISO_RE.exec(v);
  if (!m) return false;
  if (!isValidCalendarDate(m[1] + "-" + m[2] + "-" + m[3])) return false;
  if (Number(m[4]) > 23 || Number(m[5]) > 59 || Number(m[6]) > 59) return false;
  return !Number.isNaN(Date.parse(v));
}

function isHttpUrl(v: unknown): v is string {
  if (typeof v !== "string") return false;
  try {
    const u = new URL(v);
    return u.protocol === "https:" || u.protocol === "http:";
  } catch { return false; }
}

export function isSyntheticRecord(r: unknown): boolean {
  if (!isObj(r)) return false;
  if (r.synthetic === true) return true;
  if (typeof r.id === "string" && /(^|[-_])(demo|fixture|synthetic)([-_]|$)/i.test(r.id)) return true;
  if (typeof r.slug === "string" && /(^|-)(demo|fixture|synthetic)(-|$)/i.test(r.slug)) return true;
  if (typeof r.url === "string") {
    try {
      const h = new URL(r.url).hostname.toLowerCase();
      if (["example.org", "example.com", "example.net"].includes(h) || h.endsWith(".invalid")) return true;
    } catch {}
  }
  return false;
}
export function validateSource(source: unknown): string[] {
  if (!isObj(source)) return ["Source: must be a plain object"];
  const e: string[] = [];
  const id = typeof source.id === "string" ? source.id : "<unknown>";
  if (!isValidId(source.id)) e.push("Source " + id + ": invalid id");
  if (!isHttpUrl(source.url)) e.push("Source " + id + ": invalid http(s) url");
  if (typeof source.publisher !== "string" || source.publisher.trim().length < 2) e.push("Source " + id + ": publisher required");
  if (typeof source.type !== "string" || !SOURCE_TYPES.has(source.type)) e.push("Source " + id + ": invalid type");
  if (source.publishedAt !== null && !isValidCalendarDate(source.publishedAt) && !isValidIsoTimestamp(source.publishedAt)) e.push("Source " + id + ": invalid publishedAt");
  if (!isValidIsoTimestamp(source.fetchedAt)) e.push("Source " + id + ": invalid fetchedAt");
  if (!isValidIsoTimestamp(source.checkedAt)) e.push("Source " + id + ": invalid checkedAt");
  if (isValidIsoTimestamp(source.fetchedAt) && isValidIsoTimestamp(source.checkedAt) && Date.parse(source.checkedAt) < Date.parse(source.fetchedAt)) e.push("Source " + id + ": checkedAt before fetchedAt");
  if (typeof source.context !== "string" || source.context.trim().length < 5) e.push("Source " + id + ": context required");
  return e;
}
export function validateEvidence(ev: unknown, sourceIndex: Set<string>): string[] {
  if (!isObj(ev)) return ["Evidence: must be a plain object"];
  const e: string[] = [];
  const id = typeof ev.id === "string" ? ev.id : "<unknown>";
  if (!isValidId(ev.id)) e.push("Evidence " + id + ": invalid id");
  if (!isValidId(ev.sourceId)) e.push("Evidence " + id + ": invalid sourceId");
  else if (!sourceIndex.has(ev.sourceId)) e.push("Evidence " + id + ": missing Source " + ev.sourceId);
  if (typeof ev.excerpt !== "string" || ev.excerpt.trim().length < 10) e.push("Evidence " + id + ": excerpt too short");
  if (typeof ev.locator !== "string" || !ev.locator.trim()) e.push("Evidence " + id + ": locator required");
  if (!isValidIsoTimestamp(ev.capturedAt)) e.push("Evidence " + id + ": invalid capturedAt");
  return e;
}
export function validateClaim(claim: unknown, evidenceIndex: Set<string>): string[] {
  if (!isObj(claim)) return ["Claim: must be a plain object"];
  const e: string[] = [];
  const id = typeof claim.id === "string" ? claim.id : "<unknown>";
  if (!isValidId(claim.id)) e.push("Claim " + id + ": invalid id");
  if (!isValidId(claim.itemId)) e.push("Claim " + id + ": invalid itemId");
  if (typeof claim.category !== "string" || !CLAIM_CATEGORIES.has(claim.category)) e.push("Claim " + id + ": invalid category");
  if (typeof claim.statement !== "string" || !claim.statement.trim()) e.push("Claim " + id + ": empty statement");
  if (typeof claim.status !== "string" || !CLAIM_STATUSES.has(claim.status)) e.push("Claim " + id + ": invalid status");
  // A/B/C классификация: факт (fact) строго отделён от опыта (experience) и вывода (inference).
  // developer-confirmed категории не могут быть записаны как опыт пользователя — это было бы
  // выдачей подтверждённого факта за субъективный отзыв (doc §"разделение факта и опыта").
  if (claim.evidenceClass !== undefined) {
    if (typeof claim.evidenceClass !== "string" || !EVIDENCE_CLASSES.has(claim.evidenceClass)) {
      e.push("Claim " + id + ": invalid evidenceClass");
    } else if (
      claim.evidenceClass === "experience" &&
      claim.category !== undefined &&
      ["capability", "pricing", "limit"].includes(claim.category)
    ) {
      e.push("Claim " + id + ": developer-confirmed category cannot be class 'experience'");
    }
  }
  const sup = new Set<string>();
  if (!Array.isArray(claim.evidenceIds)) e.push("Claim " + id + ": evidenceIds must be array");
  else for (const evId of claim.evidenceIds) {
    if (!isValidId(evId)) { e.push("Claim " + id + ": invalid evidenceId"); continue; }
    if (sup.has(evId)) e.push("Claim " + id + ": duplicate " + evId + " in evidenceIds");
    sup.add(evId);
    if (!evidenceIndex.has(evId)) e.push("Claim " + id + ": missing Evidence " + evId);
  }
  const con = new Set<string>();
  if (!Array.isArray(claim.contradictingEvidenceIds)) e.push("Claim " + id + ": contradictingEvidenceIds must be array");
  else for (const cId of claim.contradictingEvidenceIds) {
    if (!isValidId(cId)) { e.push("Claim " + id + ": invalid contradictingEvidenceId"); continue; }
    if (con.has(cId)) e.push("Claim " + id + ": duplicate " + cId + " in contradictingEvidenceIds");
    if (sup.has(cId)) e.push("Claim " + id + ": overlap " + cId + " in both evidenceIds and contradictingEvidenceIds");
    con.add(cId);
    if (!evidenceIndex.has(cId)) e.push("Claim " + id + ": missing contradicting Evidence " + cId);
  }
  if (claim.status === "supported") {
    if (sup.size === 0) e.push("Claim " + id + ": supported requires evidenceIds");
    if (con.size > 0) e.push("Claim " + id + ": supported cannot ignore contradictingEvidenceIds");
  } else if (claim.status === "contradicted" && con.size === 0) {
    e.push("Claim " + id + ": contradicted requires contradictingEvidenceIds");
  } else if ((claim.status === "stale" || claim.status === "insufficient") && sup.size === 0 && con.size === 0) {
    e.push("Claim " + id + ": " + claim.status + " must retain evidence references");
  }
  if (typeof claim.volatile !== "boolean") e.push("Claim " + id + ": volatile must be boolean");
  else if (claim.volatile && !isValidCalendarDate(claim.reviewAfter)) e.push("Claim " + id + ": volatile requires valid YYYY-MM-DD reviewAfter");
  else if (!claim.volatile && claim.reviewAfter !== null && !isValidCalendarDate(claim.reviewAfter)) e.push("Claim " + id + ": invalid reviewAfter");
  return e;
}
export function validateCatalogItem(item: unknown): string[] {
  if (!isObj(item)) return ["CatalogItem: must be a plain object"];
  const e: string[] = [];
  const id = typeof item.id === "string" ? item.id : "<unknown>";
  if (!isValidId(item.id)) e.push("CatalogItem " + id + ": invalid id");
  if (typeof item.slug !== "string" || !SLUG_RE.test(item.slug)) e.push("CatalogItem " + id + ": invalid slug");
  if (typeof item.name !== "string" || item.name.trim().length < 2) e.push("CatalogItem " + id + ": name required");
  if (typeof item.kind !== "string" || !ITEM_KINDS.has(item.kind)) e.push("CatalogItem " + id + ": invalid kind");
  if (typeof item.defaultLocale !== "string" || !LOCALES.has(item.defaultLocale)) e.push("CatalogItem " + id + ": invalid defaultLocale");
  if (item.publishedVersionId !== null) {
    if (!isValidId(item.publishedVersionId)) e.push("CatalogItem " + id + ": invalid publishedVersionId");
    else if (isSyntheticRecord(item)) e.push("CatalogItem " + id + ": synthetic fixture cannot be published");
  }
  return e;
}
export function validateCardVersion(v: unknown): string[] {
  if (!isObj(v)) return ["CardVersion: must be a plain object"];
  const e: string[] = [];
  const id = typeof v.id === "string" ? v.id : "<unknown>";
  if (!isValidId(v.id)) e.push("CardVersion " + id + ": invalid id");
  if (!isValidId(v.itemId)) e.push("CardVersion " + id + ": invalid itemId");
  if (typeof v.version !== "number" || !Number.isInteger(v.version) || v.version < 1) e.push("CardVersion " + id + ": invalid version");
  if (typeof v.locale !== "string" || !LOCALES.has(v.locale)) e.push("CardVersion " + id + ": invalid locale");
  if (typeof v.summary !== "string" || v.summary.trim().length < 10) e.push("CardVersion " + id + ": summary required");
  if (!Array.isArray(v.claimIds)) e.push("CardVersion " + id + ": claimIds must be array");
  else {
    const seen = new Set<string>();
    for (const cid of v.claimIds) {
      if (!isValidId(cid)) { e.push("CardVersion " + id + ": invalid claimId"); continue; }
      if (seen.has(cid)) e.push("CardVersion " + id + ": duplicate claimId " + cid);
      seen.add(cid);
    }
  }
  if (!Array.isArray(v.editorialNotes) || !v.editorialNotes.every((n) => typeof n === "string" && n.trim().length > 0)) e.push("CardVersion " + id + ": invalid editorialNotes");
  if (!Array.isArray(v.unknownFields) || !v.unknownFields.every((u) => isObj(u) && typeof u.field === "string" && u.field.trim() && typeof u.reason === "string" && u.reason.trim())) e.push("CardVersion " + id + ": invalid unknownFields");
  if (!isValidIsoTimestamp(v.createdAt)) e.push("CardVersion " + id + ": invalid createdAt");
  return e;
}
export function validateReview(r: unknown): string[] {
  if (!isObj(r)) return ["Review: must be a plain object"];
  const e: string[] = [];
  const id = typeof r.id === "string" ? r.id : "<unknown>";
  if (!isValidId(r.id)) e.push("Review " + id + ": invalid id");
  if (!isValidId(r.versionId)) e.push("Review " + id + ": invalid versionId");
  if (typeof r.stage !== "string" || !REVIEW_STAGES.has(r.stage)) e.push("Review " + id + ": invalid stage");
  if (typeof r.decision !== "string" || !GATE_DECISIONS.has(r.decision)) e.push("Review " + id + ": invalid decision");
  if (typeof r.reviewer !== "string" || !REVIEWER_ROLES.has(r.reviewer)) e.push("Review " + id + ": invalid reviewer");
  if (r.stage === "human_review" && r.reviewer !== "human") e.push("Review " + id + ": human_review requires reviewer=human");
  if (!Array.isArray(r.reasons) || r.reasons.length === 0 || !r.reasons.every((x) => typeof x === "string" && x.trim().length > 0)) e.push("Review " + id + ": non-empty reasons required");
  if (!isValidIsoTimestamp(r.createdAt)) e.push("Review " + id + ": invalid createdAt");
  return e;
}
export function validateDataset(ds: CatalogDataset, opts: { allowSynthetic?: boolean } = {}): string[] {
  const e: string[] = [];
  const allowSyn = opts.allowSynthetic === true;
  const checkSyn = (kind: string, rec: unknown) => {
    if (!allowSyn && isSyntheticRecord(rec)) e.push("Synthetic " + kind + " rejected in production mode");
  };
  const sMap = new Map<string, Source>();
  for (const s of ds.sources) {
    e.push(...validateSource(s));
    if (sMap.has(s.id)) e.push("Duplicate Source id: " + s.id);
    sMap.set(s.id, s);
    checkSyn("Source " + s.id, s);
  }
  const evMap = new Map<string, Evidence>();
  const sIds = new Set(sMap.keys());
  for (const ev of ds.evidence) {
    e.push(...validateEvidence(ev, sIds));
    if (evMap.has(ev.id)) e.push("Duplicate Evidence id: " + ev.id);
    evMap.set(ev.id, ev);
    checkSyn("Evidence " + ev.id, ev);
  }
  const iMap = new Map<string, CatalogItem>();
  const slugs = new Set<string>();
  for (const it of ds.items) {
    e.push(...validateCatalogItem(it));
    if (iMap.has(it.id)) e.push("Duplicate CatalogItem id: " + it.id);
    if (slugs.has(it.slug)) e.push("Duplicate CatalogItem slug: " + it.slug);
    iMap.set(it.id, it);
    slugs.add(it.slug);
    checkSyn("CatalogItem " + it.id, it);
  }
  const cMap = new Map<string, Claim>();
  const evIds = new Set(evMap.keys());
  for (const c of ds.claims) {
    e.push(...validateClaim(c, evIds));
    if (cMap.has(c.id)) e.push("Duplicate Claim id: " + c.id);
    if (!iMap.has(c.itemId)) e.push("Claim " + c.id + ": missing CatalogItem " + c.itemId);
    cMap.set(c.id, c);
    checkSyn("Claim " + c.id, c);
  }
  const vMap = new Map<string, CardVersion>();
  for (const v of ds.cardVersions) {
    e.push(...validateCardVersion(v));
    if (vMap.has(v.id)) e.push("Duplicate CardVersion id: " + v.id);
    if (!iMap.has(v.itemId)) e.push("CardVersion " + v.id + ": missing CatalogItem " + v.itemId);
    for (const cid of v.claimIds) {
      const c = cMap.get(cid);
      if (!c) e.push("CardVersion " + v.id + ": missing Claim " + cid);
      else if (c.itemId !== v.itemId) e.push("CardVersion " + v.id + ": Claim " + cid + " belongs to item " + c.itemId);
    }
    vMap.set(v.id, v);
    checkSyn("CardVersion " + v.id, v);
  }
  for (const it of ds.items) {
    if (it.publishedVersionId !== null) {
      const pub = vMap.get(it.publishedVersionId);
      if (!pub) e.push("CatalogItem " + it.id + ": missing publishedVersionId " + it.publishedVersionId);
      else {
        if (pub.itemId !== it.id) e.push("CatalogItem " + it.id + ": publishedVersionId belongs to item " + pub.itemId);
        const synChain = isSyntheticRecord(pub) || pub.claimIds.some((cid) => {
          const cl = cMap.get(cid);
          if (!cl) return false;
          if (isSyntheticRecord(cl)) return true;
          return [...cl.evidenceIds, ...cl.contradictingEvidenceIds].some((eid) => {
            const ev = evMap.get(eid);
            const so = ev ? sMap.get(ev.sourceId) : undefined;
            return isSyntheticRecord(ev) || isSyntheticRecord(so);
          });
        });
        if (synChain) e.push("CatalogItem " + it.id + ": publishedVersionId references synthetic record");
        const humanRevs = ds.reviews.filter((rv) => !isSyntheticRecord(rv) && rv.versionId === pub.id && rv.stage === "human_review" && rv.reviewer === "human" && isValidIsoTimestamp(rv.createdAt) && validateReview(rv).length === 0);
        if (humanRevs.length === 0) {
          e.push("CatalogItem " + it.id + ": publishedVersionId lacks valid human_review APPROVE");
        } else {
          const latestTs = Math.max(...humanRevs.map((rv) => Date.parse(rv.createdAt)));
          const atLatest = humanRevs.filter((rv) => Date.parse(rv.createdAt) === latestTs);
          const decisions = new Set(atLatest.map((rv) => rv.decision));
          if (decisions.size > 1) {
            e.push("CatalogItem " + it.id + ": conflicting human_review decisions at identical timestamp");
          } else if (!decisions.has("APPROVE")) {
            e.push("CatalogItem " + it.id + ": latest human_review decision is not APPROVE");
          }
        }
      }
    }
  }
  const rIds = new Set<string>();
  for (const r of ds.reviews) {
    e.push(...validateReview(r));
    if (rIds.has(r.id)) e.push("Duplicate Review id: " + r.id);
    rIds.add(r.id);
    const v = vMap.get(r.versionId);
    if (!v) e.push("Review " + r.id + ": missing CardVersion " + r.versionId);
    else if (r.stage === "human_review" && r.decision === "APPROVE" && isSyntheticRecord(v)) e.push("Review " + r.id + ": synthetic CardVersion cannot receive human APPROVE");
    checkSyn("Review " + r.id, r);
  }
  return e;
}

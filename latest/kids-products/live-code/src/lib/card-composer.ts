import type { CardVersion, CatalogItem, Claim, Evidence, Locale, Source } from "./contracts.ts";
import {
  isValidCalendarDate,
  isValidId,
  isValidIsoTimestamp,
  validateCardVersion,
  validateCatalogItem,
  validateClaim,
  validateEvidence,
  validateSource
} from "./contracts.ts";

export interface ComposeCardInput {
  versionId: string;
  version: number;
  locale: Locale;
  item: CatalogItem;
  claims: Claim[];
  evidenceList: Evidence[];
  sources: Source[];
  editorialNotes?: string[];
  createdAt: string;
}

export interface ComposedCardDraft {
  cardVersion: CardVersion;
  supportedClaimIds: string[];
  unverifiedClaimIds: string[];
  publishable: false;
}

const LOCALES = new Set<string>(["ru", "uk", "en"]);
const REQUIRED_CATEGORIES = ["capability", "limit", "pricing"] as const;
const DEFAULT_EDITORIAL_NOTES = [
  "Draft composed deterministically; factual claims remain separated from editorial notes."
];

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function validateEditorialNotes(raw: unknown): string[] {
  if (raw === undefined) {
    return [...DEFAULT_EDITORIAL_NOTES];
  }
  if (!Array.isArray(raw)) {
    throw new Error("Invalid editorialNotes: expected array of non-empty strings");
  }
  const result: string[] = [];
  for (let i = 0; i < raw.length; i++) {
    const entry: unknown = raw[i];
    if (typeof entry !== "string") {
      throw new Error("Invalid editorialNotes element at index " + i + ": expected string");
    }
    if (entry.trim().length === 0) {
      throw new Error("Invalid editorialNotes element at index " + i + ": string must not be empty or whitespace-only");
    }
    result.push(entry);
  }
  return result;
}

export function composeCardDraft(input: ComposeCardInput): ComposedCardDraft {
  if (!isPlainObject(input)) {
    throw new Error("Invalid compose input: expected plain object");
  }
  if (!isValidId(input.versionId)) {
    throw new Error("Invalid versionId: " + String(input.versionId));
  }
  if (typeof input.version !== "number" || !Number.isInteger(input.version) || input.version < 1) {
    throw new Error("Invalid version number: must be a positive integer");
  }
  if (typeof input.locale !== "string" || !LOCALES.has(input.locale)) {
    throw new Error("Invalid locale: " + String(input.locale));
  }
  if (!isValidIsoTimestamp(input.createdAt)) {
    throw new Error("Invalid createdAt ISO timestamp: " + String(input.createdAt));
  }
  const createdCalendarDate = input.createdAt.slice(0, 10);
  if (!isValidCalendarDate(createdCalendarDate)) {
    throw new Error("Invalid calendar date prefix in createdAt: " + createdCalendarDate);
  }
  const notes = validateEditorialNotes(input.editorialNotes);

  const itemErrors = validateCatalogItem(input.item);
  if (itemErrors.length > 0) {
    throw new Error("Invalid CatalogItem: " + itemErrors.join("; "));
  }
  if (!Array.isArray(input.claims) || !Array.isArray(input.evidenceList) || !Array.isArray(input.sources)) {
    throw new Error("claims, evidenceList, and sources must be arrays");
  }

  const seenSourceIds = new Set<string>();
  for (let i = 0; i < input.sources.length; i++) {
    const src: unknown = input.sources[i];
    if (!isPlainObject(src) || !isValidId(src.id)) {
      throw new Error("Invalid Source at index " + i);
    }
    if (seenSourceIds.has(src.id)) throw new Error("Duplicate Source id: " + src.id);
    seenSourceIds.add(src.id);
  }
  const validSourceIds = new Set<string>();
  for (let i = 0; i < input.sources.length; i++) {
    const src: unknown = input.sources[i];
    const errs = validateSource(src);
    if (errs.length > 0) throw new Error("Invalid Source at index " + i + ": " + errs.join("; "));
    validSourceIds.add((src as Source).id);
  }

  const seenEvIds = new Set<string>();
  for (let i = 0; i < input.evidenceList.length; i++) {
    const ev: unknown = input.evidenceList[i];
    if (!isPlainObject(ev) || !isValidId(ev.id)) {
      throw new Error("Invalid Evidence at index " + i);
    }
    if (seenEvIds.has(ev.id)) throw new Error("Duplicate Evidence id: " + ev.id);
    seenEvIds.add(ev.id);
  }
  const validEvIds = new Set<string>();
  for (let i = 0; i < input.evidenceList.length; i++) {
    const ev: unknown = input.evidenceList[i];
    const errs = validateEvidence(ev, validSourceIds);
    if (errs.length > 0) throw new Error("Invalid Evidence at index " + i + ": " + errs.join("; "));
    validEvIds.add((ev as Evidence).id);
  }

  const seenClaimIds = new Set<string>();
  for (let i = 0; i < input.claims.length; i++) {
    const clm: unknown = input.claims[i];
    if (!isPlainObject(clm) || !isValidId(clm.id)) {
      throw new Error("Invalid Claim at index " + i);
    }
    if (seenClaimIds.has(clm.id)) throw new Error("Duplicate Claim id: " + clm.id);
    seenClaimIds.add(clm.id);
  }

  const supportedClaimIds: string[] = [];
  const unverifiedClaimIds: string[] = [];
  const supportedCategories = new Set<string>();
  const unknownFields: Array<{ field: string; reason: string }> = [];

  for (let i = 0; i < input.claims.length; i++) {
    const clm: unknown = input.claims[i];
    const errs = validateClaim(clm, validEvIds);
    if (errs.length > 0) throw new Error("Invalid Claim at index " + i + ": " + errs.join("; "));
    const typed = clm as Claim;
    if (typed.itemId !== input.item.id) {
      throw new Error("Claim " + typed.id + " belongs to item " + typed.itemId + ", expected " + input.item.id);
    }
    // Boundary rule: reviewAfter === date(createdAt) is still valid; strictly earlier date is expired.
    const isVolatileExpired =
      typed.volatile && typed.reviewAfter !== null && typed.reviewAfter < createdCalendarDate;

    if (typed.status === "supported" && !isVolatileExpired) {
      supportedClaimIds.push(typed.id);
      supportedCategories.add(typed.category);
    } else if (typed.status === "supported" && isVolatileExpired) {
      unverifiedClaimIds.push(typed.id);
      unknownFields.push({
        field: typed.category + ":" + typed.id,
        reason: "Volatile Claim reviewAfter (" + String(typed.reviewAfter) + ") expired relative to createdAt date (" + createdCalendarDate + ")"
      });
    } else {
      unverifiedClaimIds.push(typed.id);
      unknownFields.push({
        field: typed.category + ":" + typed.id,
        reason: "Claim status is '" + typed.status + "' (not verified as supported)"
      });
    }
  }

  for (const cat of REQUIRED_CATEGORIES) {
    if (!supportedCategories.has(cat)) {
      unknownFields.push({
        field: cat,
        reason: "No supported Claim covers required section '" + cat + "'"
      });
    }
  }

  const summary =
    input.item.name +
    ": draft v" +
    input.version +
    " (" +
    supportedClaimIds.length +
    " supported, " +
    unverifiedClaimIds.length +
    " unverified claims).";

  const cardVersion: CardVersion = {
    id: input.versionId,
    itemId: input.item.id,
    version: input.version,
    locale: input.locale,
    summary,
    claimIds: [...supportedClaimIds, ...unverifiedClaimIds],
    editorialNotes: notes,
    unknownFields,
    createdAt: input.createdAt
  };

  const cardErrors = validateCardVersion(cardVersion);
  if (cardErrors.length > 0) {
    throw new Error("Composed CardVersion failed contract: " + cardErrors.join("; "));
  }

  return {
    cardVersion,
    supportedClaimIds,
    unverifiedClaimIds,
    publishable: false
  };
}

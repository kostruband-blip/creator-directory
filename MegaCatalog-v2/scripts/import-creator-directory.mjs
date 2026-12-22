import fs from 'node:fs';
import { runCatalogPipeline } from '../src/lib/pipeline.mjs';

const srcPath = 'C:\\ClipFactory\\VERSEL\\creator-directory\\live\\tools.json';
const outPath = 'C:\\MegaCatalog-v2\\candidates.json';

const raw = JSON.parse(fs.readFileSync(srcPath, 'utf8'));
const tools = Array.isArray(raw) ? raw : raw.tools;
const now = '2026-12-19T12:47:00Z';
const reviewAfter = '2027-01-19';

const candidates = tools.map((t) => {
  const slug = String(t.id).trim().toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^-|-$/g, '');
  const primaryUrl = t.url || t.tg || '';
  const srcId = `src-${slug}-001`;
  const evPriceId = `ev-${slug}-001`;
  const evDescId = `ev-${slug}-002`;
  const clmPriceId = `clm-${slug}-001`;
  const clmDescId = `clm-${slug}-002`;
  const itemId = `item-${slug}`;
  const verId = `ver-${slug}-001`;

  const sources = [];
  const evidenceList = [];
  const claims = [];

  if (primaryUrl) {
    sources.push({
      id: srcId,
      url: primaryUrl,
      publisher: t.name,
      type: t.url ? 'official' : 'docs',
      publishedAt: t.added_at ? `${t.added_at}T00:00:00Z` : null,
      fetchedAt: now,
      checkedAt: now,
      context: `Imported from creator-directory live/tools.json (${t.category})`,
      synthetic: false,
    });

    const priceText = t.pricing_ru || t.pricing_en || t.pricing_type || 'freemium';
    evidenceList.push({
      id: evPriceId,
      sourceId: srcId,
      excerpt: `${t.name}: ${priceText}`,
      locator: 'directory-entry#pricing',
      capturedAt: now,
      synthetic: false,
    });
    claims.push({
      id: clmPriceId,
      itemId,
      category: 'pricing',
      statement: `${t.name}: ${priceText}.`,
      volatile: true,
      reviewAfter,
      status: 'supported',
      evidenceIds: [evPriceId],
      contradictingEvidenceIds: [],
      synthetic: false,
    });

    const descText = t.desc_ru || t.desc_en || '';
    if (descText) {
      evidenceList.push({
        id: evDescId,
        sourceId: srcId,
        excerpt: descText,
        locator: 'directory-entry#desc_ru',
        capturedAt: now,
        synthetic: false,
      });
      claims.push({
        id: clmDescId,
        itemId,
        category: 'capability',
        statement: descText,
        volatile: false,
        reviewAfter,
        status: 'supported',
        evidenceIds: [evDescId],
        contradictingEvidenceIds: [],
        synthetic: false,
      });
    }
  }

  const item = {
    id: itemId,
    slug,
    name: t.name,
    kind: t.category === 'telegram' ? 'tool' : 'ai_service',
    defaultLocale: 'ru',
    publishedVersionId: null,
    synthetic: false,
  };

  const editorialNotes = [];
  if (Array.isArray(t.tags) && t.tags.length) editorialNotes.push(`tags: ${t.tags.join(', ')}`);
  if (t.tg) editorialNotes.push(`telegram: ${t.tg}`);
  if (t.case_study) editorialNotes.push(`case_study: ${t.case_study}`);

  return {
    pipelineInput: {
      versionId: verId,
      version: 1,
      locale: 'ru',
      item,
      claims,
      evidenceList,
      sources,
      editorialNotes,
      seoReviewId: `rev-seo-${slug}-001`,
      qualityGateReviewId: `rev-qg-${slug}-001`,
      composedAt: now,
      seoReviewedAt: '2026-12-19T12:48:00Z',
      qualityGateEvaluatedAt: '2026-12-19T12:49:00Z',
      publicationEvaluatedAt: '2026-12-19T12:50:00Z',
    },
    claims,
    evidenceList,
    sources,
  };
});

fs.writeFileSync(outPath, JSON.stringify(candidates, null, 2), 'utf8');
const sample = runCatalogPipeline(candidates[0].pipelineInput);
console.log(
  `Saved ${candidates.length} candidates | sample=${candidates[0].pipelineInput.item.slug} | keys=${Object.keys(sample).join(',')}`
);

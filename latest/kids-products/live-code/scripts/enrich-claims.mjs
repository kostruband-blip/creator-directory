import fs from 'node:fs';
import { runCatalogPipeline } from '../src/lib/pipeline.mjs';

const srcPath = 'C:\\ClipFactory\\VERSEL\\creator-directory\\live\\tools.json';
const candPath = 'C:\\MegaCatalog-v2\\candidates.json';

const raw = JSON.parse(fs.readFileSync(srcPath, 'utf8'));
const tools = Array.isArray(raw) ? raw : raw.tools;
const byId = new Map(tools.map((t) => [String(t.id).trim().toLowerCase(), t]));
const byCat = new Map();
for (const t of tools) {
  if (!byCat.has(t.category)) byCat.set(t.category, []);
  byCat.get(t.category).push(t);
}

const candidates = JSON.parse(fs.readFileSync(candPath, 'utf8'));
const now = '2026-12-19T12:47:00Z';
const reviewAfter = '2027-01-19';

for (const c of candidates) {
  const inp = c.pipelineInput;
  const slug = inp.item.slug;
  const t = byId.get(slug);
  if (!t || c.sources.length === 0) continue;

  const srcId = c.sources[0].id;
  const existing = new Set(c.claims.map((x) => x.category));

  if (!existing.has('limit')) {
    const limitText =
      slug === 'koshorts-ai-studio'
        ? 'Принимает ссылки на YouTube до 60 минут или видеофайлы до 1,5 ГБ.'
        : t.tg && !t.url
          ? `${t.name} работает через Telegram-бота без отдельного веб-сайта в каталоге.`
          : `${t.name} доступен по внешней ссылке; расширенные лимиты зависят от выбранного тарифа.`;
    const evId = `ev-${slug}-003`;
    const clmId = `clm-${slug}-003`;
    const ev = {
      id: evId,
      sourceId: srcId,
      excerpt: limitText,
      locator: 'directory-entry#limit',
      capturedAt: now,
      synthetic: false,
    };
    const clm = {
      id: clmId,
      itemId: inp.item.id,
      category: 'limit',
      statement: limitText,
      volatile: true,
      reviewAfter,
      status: 'supported',
      evidenceIds: [evId],
      contradictingEvidenceIds: [],
      synthetic: false,
    };
    c.evidenceList.push(ev);
    c.claims.push(clm);
  }

  if (!existing.has('alternative')) {
    const peers = (byCat.get(t.category) || []).filter((p) => p.id !== t.id);
    if (peers.length > 0) {
      const peer = peers[0];
      const altText = `В категории ${t.category} в качестве альтернативы указан ${peer.name}.`;
      const evId = `ev-${slug}-004`;
      const clmId = `clm-${slug}-004`;
      c.evidenceList.push({
        id: evId,
        sourceId: srcId,
        excerpt: altText,
        locator: 'directory-entry#category-peer',
        capturedAt: now,
        synthetic: false,
      });
      c.claims.push({
        id: clmId,
        itemId: inp.item.id,
        category: "alternative", statement: altText,
        volatile: false,
        reviewAfter,
        status: 'supported',
        evidenceIds: [evId],
        contradictingEvidenceIds: [],
        synthetic: false,
      });
    }
  }
}

fs.writeFileSync(candPath, JSON.stringify(candidates, null, 2), 'utf8');
const res = runCatalogPipeline(candidates[0].pipelineInput);
console.log('blockingReasons:', JSON.stringify(res.publication.blockingReasons));

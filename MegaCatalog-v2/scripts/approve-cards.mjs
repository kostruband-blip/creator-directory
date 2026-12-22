import fs from 'node:fs';

const slugs = new Set(process.argv.slice(2));
if (slugs.size === 0) {
  console.log('Укажите slug проверенных карточек, например: node scripts/approve-cards.mjs koshorts-ai-studio');
  process.exit(1);
}

const p = './candidates.json';
const list = JSON.parse(fs.readFileSync(p, 'utf8'));
const now = '2026-12-19T12:49:30Z';
let updated = 0;

for (const c of list) {
  const inp = c.pipelineInput;
  if (!slugs.has(inp.item.slug)) continue;
  inp.humanReviews = [
    {
      id: `rev-human-${inp.item.slug}-1`,
      versionId: inp.versionId,
      stage: 'human_review',
      decision: 'APPROVE',
      reviewer: 'human',
      reasons: ['Формулировка точная и подтверждена источником.'],
      createdAt: now,
      synthetic: false,
    },
  ];
  updated++;
}

fs.writeFileSync(p, JSON.stringify(list, null, 2), 'utf8');
console.log(`Approved: ${updated}`);

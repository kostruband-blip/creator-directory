import fs from "node:fs";

// PR 10: кэш экспорта `.export-cache.json` — только диагностика запуска.
// Он хранит slug -> runId последнего экспорта и нужен для счётчиков EXPORT_NEW / EXPORT_CACHE.
// Состав items, одобрение и содержимое auto-approved-dataset.json от кэша НЕ зависят:
// этот модуль не возвращает ничего, что можно было бы принять за решение о публикации.

export const EXPORT_CACHE_VERSION = 2;

// Атомарная замена файла: временный файл в том же каталоге, fsync, затем rename.
// При любой ошибке временный файл удаляется, исходный файл остаётся прежним.
export function writeFileAtomic(filePath, data) {
  const tmp = `${filePath}.tmp-${process.pid}`;
  const fd = fs.openSync(tmp, "w");
  try {
    fs.writeSync(fd, data, 0, "utf8");
    fs.fsyncSync(fd);
  } catch (err) {
    fs.closeSync(fd);
    fs.rmSync(tmp, { force: true });
    throw err;
  }
  fs.closeSync(fd);
  try {
    fs.renameSync(tmp, filePath);
  } catch (err) {
    fs.rmSync(tmp, { force: true });
    throw err;
  }
}

// Чтение кэша никогда не бросает исключение. Любой непригодный файл даёт пустой кэш:
// отсутствует, пуст, не читается, не JSON, не объект, без версии или с другой версией.
// Некорректные отдельные записи (не строка) пропускаются.
export function readExportCache(cacheFile) {
  const empty = (status) => ({ status, entries: {} });
  let text;
  try {
    if (!fs.existsSync(cacheFile)) return empty("missing");
    if (!fs.statSync(cacheFile).isFile()) return empty("unreadable");
    text = fs.readFileSync(cacheFile, "utf8");
  } catch {
    return empty("unreadable");
  }
  if (!text.trim()) return empty("empty");
  let doc;
  try {
    doc = JSON.parse(text);
  } catch {
    return empty("corrupt");
  }
  if (!doc || typeof doc !== "object" || Array.isArray(doc)) return empty("corrupt");
  if (doc.version !== EXPORT_CACHE_VERSION) return empty("incompatible");
  if (!doc.entries || typeof doc.entries !== "object" || Array.isArray(doc.entries)) return empty("corrupt");
  const entries = {};
  for (const [slug, runId] of Object.entries(doc.entries)) {
    if (typeof runId === "string") entries[slug] = runId;
  }
  return { status: "ok", entries };
}

// Что кэш предыдущего запуска сообщает о текущих items: та же запись slug -> runId.
// Пустой runId не считается кэшированным (как и раньше).
export function diffExportCache(prevEntries, items) {
  const nextEntries = {};
  let cached = 0;
  let fresh = 0;
  const newSlugs = [];
  for (const item of items) {
    if (!item || !item.slug) continue;
    const runId = item.runId || "";
    nextEntries[item.slug] = runId;
    if (prevEntries[item.slug] && prevEntries[item.slug] === runId) {
      cached++;
    } else {
      fresh++;
      newSlugs.push({ slug: item.slug, runId: item.runId || "n/a", facts: (item.facts || []).length });
    }
  }
  return { nextEntries, cached, fresh, newSlugs };
}

export function writeExportCache(cacheFile, entries) {
  writeFileAtomic(cacheFile, JSON.stringify({ version: EXPORT_CACHE_VERSION, entries }, null, 2) + "\n");
}

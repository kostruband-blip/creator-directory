// Проверка идентичности запуска перед допуском карточки в экспорт.
//
// Чистая функция: не читает файлы и не мутирует входы.
// runDirName — имя выбранного каталога запуска (gemini-runs/<run_id>); producer пишет
// run_id = имя каталога (gemini_pipeline.py: run_id = root.name), поэтому расхождение —
// признак подмены или смешения артефактов двух запусков.
//
// Правила (fail-closed только при явном конфликте, без новых обязательных полей):
//   - rep.runId: если поле присутствует (не undefined/null), должно совпасть с runDirName.
//     Отсутствие поля — старый артефакт, проверка не применяется (прежнее поведение).
//   - bundle.runId / bundle.run_id (верхний уровень): схемой не определены; если появятся,
//     проверяются так же, как rep.runId.
//   - evidence[].material_fragments[].run_id: фрагменты провенанса, которые пишет
//     _enrich_bundle_provenance (run_id страницы). Проверяются только присутствующие значения.
//
// Возвращает { ok, reasons }. Причины уникальны и ограничены, чтобы карантин не раздувался.

const MAX_REASON_VALUES = 5;

function isPresent(v) {
  return v !== undefined && v !== null;
}

export function checkRunIdentity({ rep, bundle, runDirName }) {
  const reasons = [];
  const seen = new Set();
  const add = (reason) => {
    if (!seen.has(reason) && reasons.length < MAX_REASON_VALUES) {
      seen.add(reason);
      reasons.push(reason);
    }
  };

  if (isPresent(rep?.runId) && rep.runId !== runDirName) {
    add(`run_id_mismatch:report=${rep.runId}|dir=${runDirName}`);
  }

  for (const key of ["runId", "run_id"]) {
    const value = bundle?.[key];
    if (isPresent(value) && value !== runDirName) {
      add(`bundle_run_id_conflict:${key}=${value}|dir=${runDirName}`);
    }
  }

  const evidence = Array.isArray(bundle?.evidence) ? bundle.evidence : [];
  for (const ev of evidence) {
    const fragments = Array.isArray(ev?.material_fragments) ? ev.material_fragments : [];
    for (const fragment of fragments) {
      const value = fragment?.run_id;
      if (isPresent(value) && value !== runDirName) {
        add(`bundle_run_id_conflict:fragment=${value}|dir=${runDirName}`);
      }
    }
  }

  return { ok: reasons.length === 0, reasons };
}

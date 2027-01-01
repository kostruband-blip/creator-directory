// Разбор аргументов run-draft-pipeline.mjs (без побочных эффектов, тестируется отдельно).
//
// Контракт:
//   <slug> [<slug> ...]            обработать перечисленные slug (ровно эти, не больше и не меньше)
//   --all                          явный полный проход по всем каталогам research/ (единственный способ без slug)
//   --editorial-retry <run_id>     точечный повтор editorial (или --editorial-retry=<run_id>)
//   --candidate-id <id>            (или --candidate-id=<id>) значение для повтора
//   --reverify | --rewrite | --refresh-editorial   булевы флаги конвейера
//
// Пустой список slug без --all — ошибка (код 2 в вызывающем скрипте). Пустой позиционный
// аргумент "" — ошибка. Неизвестные флаги — ошибка, а не молчаливое игнорирование.
// Значение флага всегда берётся из следующего аргумента (или из части после '=') и никогда
// не попадает в список slug.

export const SLUG_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
const VALUE_FLAGS = new Set(["--editorial-retry", "--candidate-id"]);
const BOOLEAN_FLAGS = new Set(["--all", "--reverify", "--rewrite", "--refresh-editorial"]);

export function parseDraftArgs(argv) {
  const list = Array.isArray(argv) ? argv.map((a) => String(a)) : [];
  const result = {
    ok: true,
    error: null,
    requested: [],
    all: false,
    retryRunId: null,
    candidateIdArg: null,
  };
  const fail = (message) => ({ ...result, ok: false, error: message });
  const seen = new Set();

  let i = 0;
  while (i < list.length) {
    const arg = list[i];
    if (arg.startsWith("-")) {
      const eq = arg.indexOf("=");
      const name = eq >= 0 ? arg.slice(0, eq) : arg;
      if (VALUE_FLAGS.has(name)) {
        if (seen.has(name)) return fail(`флаг ${name} повторён`);
        seen.add(name);
        let value;
        if (eq >= 0) {
          value = arg.slice(eq + 1);
          i += 1;
        } else {
          // Значение — следующий аргумент, даже если он похож на флаг: такой случай отклоняется
          // проверкой формата (run_id / slug) в вызывающем коде, а не здесь.
          value = i + 1 < list.length ? list[i + 1] : "";
          i += 2;
        }
        if (name === "--editorial-retry") result.retryRunId = value;
        else result.candidateIdArg = value;
        continue;
      }
      if (eq >= 0 || !BOOLEAN_FLAGS.has(name)) {
        return fail(`неизвестный флаг ${JSON.stringify(arg)}`);
      }
      if (seen.has(name)) return fail(`флаг ${name} повторён`);
      seen.add(name);
      if (name === "--all") result.all = true;
      i += 1;
      continue;
    }
    if (arg === "") return fail("пустой аргумент вместо slug");
    if (!SLUG_PATTERN.test(arg)) return fail(`недопустимый slug ${JSON.stringify(arg)}`);
    result.requested.push(arg);
    i += 1;
  }

  if (result.all && result.requested.length > 0) {
    return fail("--all нельзя сочетать со списком slug");
  }
  if (result.all && result.retryRunId !== null) {
    return fail("--all нельзя сочетать с --editorial-retry");
  }
  // Пустой список без --all запрещён. Для режима повтора список проверяется отдельно
  // (ровно один slug) в run-draft-pipeline.mjs.
  if (result.retryRunId === null && !result.all && result.requested.length === 0) {
    return fail("пустой список slug: укажите slug или явный флаг --all");
  }
  return result;
}

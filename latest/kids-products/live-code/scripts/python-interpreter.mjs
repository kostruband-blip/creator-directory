// Общий выбор интерпретатора Python для дочерних процессов конвейера.
// MC_PYTHON имеет приоритет. Без него: на Windows — `py` (launcher),
// на остальных ОС — `python3`. Одинаковый выбор нужен, чтобы драфт-пайплайн
// и загрузчик доверенных утверждений запускали один и тот же интерпретатор.
export function defaultPython(env = process.env, platform = process.platform) {
  const explicit = env.MC_PYTHON;
  if (explicit && String(explicit).trim() !== "") return explicit;
  return platform === "win32" ? "py" : "python3";
}

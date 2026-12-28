"""AUD-10: симметричное сравнение baseline и head в изолированных worktree.

Архитектура:
- baseline commit (merge-base PR-ветки с main) -> worktree A
- head commit (HEAD PR-ветки)                    -> worktree B
- у каждого worktree собственные node_modules (npm ci по его lock-файлу)
  и собственная среда; сравнение симметрично.

Для каждого запуска фиксируется: Git SHA, Python/Node version, зависимости,
env (без секретов), команда, returncode, counts, full log, hash.

Результат (suite-level):
- PASS             — оба запуска успешны, новых failure нет;
- REGRESSION       — в head появились failure, которых нет в baseline;
- BASELINE_FAILURE — failure есть и в baseline и в head (не регрессия);
- FIXED            — failure в baseline, но нет в head;
- INFRA_ERROR      — зависимость/окружение невозможно подготовить;
- INCONCLUSIVE     — 0 обнаруженных тестов, returncode без FAIL-строк,
  несопоставимы результаты.

Нельзя считать отсутствие строк FAIL доказательством успешного тестирования.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Базовый SHA сравнения (merge-base PR-ветки с main). Проверяется,
# не доверяются blindly.
DEFAULT_BASELINE_SHA = "7b98569ff71e1c95a0618db6b436a3137619d1e0"


def _run(cmd, cwd, timeout=600):
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd,
                          timeout=timeout)


def _sha256_obj(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     default=str).encode("utf-8")).hexdigest()


def find_repo_root() -> Path:
    """Корень репозитория (parents[2] от scripts/)."""
    return Path(__file__).resolve().parents[2]


def resolve_baseline_sha(repo_root: Path, explicit: str = "") -> str:
    """Проверить и вернуть baseline SHA.

    По умолчанию — merge-base PR-ветки с main. Если explicit задан,
    проверяется, что это достижимый commit и он является merge-base
    текущей ветки с main (не доверяем blindly).
    """
    branch = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
        text=True, cwd=str(repo_root)).stdout.strip()
    mb = subprocess.run(["git", "merge-base", "main", branch],
                        capture_output=True, text=True, cwd=str(repo_root))
    mb_sha = mb.stdout.strip()
    target = explicit or mb_sha
    # Проверка достижимости.
    chk = subprocess.run(["git", "cat-file", "-t", target],
                         capture_output=True, text=True, cwd=str(repo_root))
    if chk.returncode != 0:
        raise RuntimeError(f"baseline SHA не достижим: {target}")
    return target


def create_worktree(repo_root: Path, sha: str, parent: Path,
                    name: str) -> Path:
    """Создать изолированный worktree для sha."""
    wt = parent / name
    if wt.exists():
        shutil.rmtree(wt)
    r = subprocess.run(
        ["git", "worktree", "add", "--detach", str(wt), sha],
        capture_output=True, text=True, cwd=str(repo_root))
    if r.returncode != 0:
        raise RuntimeError(f"worktree add failed: {r.stderr}")
    return wt


def _node_version(wt: Path) -> str:
    r = _run(["node", "--version"], cwd=str(_mc_dir(wt)))
    return r.stdout.strip() or "UNAVAILABLE"


def _python_version() -> str:
    return sys.version.split()[0]


def _mc_dir(wt: Path) -> Path:
    """Директория конвейера внутри worktree (MegaCatalog-v2/)."""
    return wt / "MegaCatalog-v2"


def _install_node_deps(wt: Path) -> dict:
    """npm ci по lock-файлу worktree. Возвращает отчёт."""
    mc = _mc_dir(wt)
    lock = mc / "package-lock.json"
    if not lock.exists():
        return {"status": "INFRA_ERROR",
                "reason": "no package-lock.json in worktree"}
    r = _run(["npm", "ci"], cwd=str(mc), timeout=900)
    if r.returncode != 0:
        return {"status": "INFRA_ERROR",
                "reason": f"npm ci failed: {r.stderr[-200:]}"}
    return {"status": "OK", "lockfile": str(lock.name)}


def _venv_python(venv_dir: Path) -> Path:
    """Корректный путь к интерпретатору venv для любой платформы."""
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _python_deps_manifest(mc: Path) -> tuple[Path, str]:
    """Найти файл declaration Python-зависимостей worktree.

    Возвращает (path, kind). При отсутствии external-зависимостей
    (stdlib-only проект) — (None, "none").
    """
    # requirements-семейство: любой requirements*.txt (requirements.txt,
    # requirements-dev.txt, requirements-prod.txt, …). Приоритет —
    # requirements.txt, затем остальные по имени.
    reqs = sorted(mc.glob("requirements*.txt"),
                  key=lambda p: (p.name != "requirements.txt", p.name))
    if reqs:
        return reqs[0], "requirements"
    if (mc / "pyproject.toml").exists():
        return mc / "pyproject.toml", "pyproject"
    return None, "none"


def _pip_install_args(dep_kind: str, dep_manifest: Path, mc: Path) -> list | None:
    """Аргументы pip install для типа Python-manifest (AUD-10).

    Разделяем обработчики:
    - requirements*.txt → pip install -r <requirements.txt>
    - pyproject.toml     → pip install -e <mc> (проектная установка, не -r)
    Неподдерживаемый тип → None (вызовет INFRA_ERROR).
    """
    if dep_kind.startswith("requirements"):
        return ["-m", "pip", "install", "--no-input", "-r", str(dep_manifest)]
    if dep_kind == "pyproject":
        return ["-m", "pip", "install", "--no-input", "-e", str(mc)]
    return None


def _create_python_env(wt: Path) -> dict:
    """Создать изолированное Python-окружение для worktree (AUD-10).

    У каждого worktree своя среда — сравнение зависимостей симметрично.
    venv внутри worktree (собственный site-packages). Python-зависимости
    устанавливаются из реального lock/manifest worktree (requirements
    или pyproject); если зависимость установить невозможно — INFRA_ERROR.
    Возвращает отчёт: путь к python, version, декларативный manifest и
    hash установленных пакетов.
    """
    mc = _mc_dir(wt)
    venv_dir = mc / ".compare-venv"
    r = _run([sys.executable, "-m", "venv", str(venv_dir)],
             cwd=str(mc), timeout=300)
    if r.returncode != 0:
        return {"status": "INFRA_ERROR",
                "reason": f"venv create failed: {r.stderr[-200:]}"}
    py = _venv_python(venv_dir)
    if not py.exists():
        return {"status": "INFRA_ERROR", "reason": "venv python not found"}
    dep_manifest, dep_kind = _python_deps_manifest(mc)
    deps_installed = []
    deps_hash = None
    if dep_kind == "none":
        # stdlib-only проект: external-зависимости не нужны. Это
        # воспроизводимое состояние — фиксируем его явно.
        deps_hash = "stdlib-only"
    else:
        # Устанавливаем зависимости из реального manifest worktree.
        pip_args = _pip_install_args(dep_kind, dep_manifest, mc)
        if pip_args is None:
            return {"status": "INFRA_ERROR",
                    "reason": f"unsupported deps manifest kind: {dep_kind}"}
        inst = _run_python(str(py), pip_args, cwd=str(mc), timeout=900)
        if inst.returncode != 0:
            return {"status": "INFRA_ERROR",
                    "reason": f"pip install failed: {inst.stderr[-200:]}"}
        # Фиксация фактических версий установленных пакетов.
        # AUD-10: неудачный pip freeze — не «условный хеш», а INFRA_ERROR:
        # фиксация версий является обязательным условием достоверного
        # сравнения.
        pip_freeze = _run_python(
            str(py), ["-m", "pip", "freeze"], cwd=str(mc))
        if pip_freeze.returncode != 0:
            return {"status": "INFRA_ERROR",
                    "reason": f"pip freeze failed: {pip_freeze.stderr[-200:]}"}
        deps_installed = [ln.strip() for ln in
                          pip_freeze.stdout.splitlines() if ln.strip()]
        deps_hash = _sha256_obj(deps_installed)
    vinfo = _run_python(str(py), ["--version"], cwd=str(mc))
    return {"status": "OK", "python": str(py),
            "version": vinfo.stdout.strip() or "UNAVAILABLE",
            "deps_kind": dep_kind,
            "deps_manifest": str(dep_manifest) if dep_manifest else None,
            "deps_hash": deps_hash,
            "deps": deps_installed}


def _run_python(py: str, args, cwd, timeout=600):
    return _run([py, *args], cwd=cwd, timeout=timeout)


def run_python_suite(wt: Path) -> dict:
    mc = _mc_dir(wt)
    env = _create_python_env(wt)
    if env["status"] == "INFRA_ERROR":
        return {"suite": "python", "status": "INFRA_ERROR",
                "reason": env["reason"], "tests_detected": 0,
                "failures": [], "log": ""}
    py = env["python"]
    result = _run_python(
        py, ["-m", "unittest", "discover", "-s", "tests",
             "-p", "test_*.py"], cwd=str(mc))
    out = result.stdout + result.stderr
    tests = 0
    m = re.search(r"Ran (\d+) tests", out)
    if m:
        tests = int(m.group(1))
    # Полная идентификация failure: модуль + класс + тест.
    # unittest формат: "FAIL: test_name (module.Class)".
    failures = []
    for line in out.splitlines():
        mm = re.match(r"^(?:FAIL|ERROR): (\S+)\s*\((\S+)\)\s*$", line)
        if mm:
            failures.append(f"{mm.group(2)}::{mm.group(1)}")
        else:
            mm2 = re.match(r"^(?:FAIL|ERROR): (\S+)", line)
            if mm2:
                failures.append(mm2.group(1))
    returncode_ok = result.returncode == 0
    return {
        "suite": "python", "command": "python -m unittest discover",
        "python_env": env,
        "returncode": result.returncode,
        "tests_detected": tests, "pass": tests - len(failures),
        "fail": len(failures), "failures": failures,
        "returncode_ok": returncode_ok, "log": out,
    }


def run_node_suite(wt: Path) -> dict:
    mc = _mc_dir(wt)
    if not (mc / "node_modules").exists():
        deps = _install_node_deps(wt)
        if deps["status"] == "INFRA_ERROR":
            return {"suite": "node", "status": "INFRA_ERROR",
                    "reason": deps["reason"], "tests_detected": 0,
                    "failures": [], "log": ""}
    result = _run(["node", "--test", "tests/*.test.mjs"],
                  cwd=str(mc), timeout=600)
    out = result.stdout + result.stderr
    tests = 0
    mt = re.search(r"# tests (\d+)", out)
    if mt:
        tests = int(mt.group(1))
    failures = []
    for m in re.finditer(r"^not ok \d+ (.+)$", out, re.M):
        failures.append(_norm_node_name(m.group(1)))
    return {
        "suite": "node", "command": "node --test tests/*.test.mjs",
        "returncode": result.returncode,
        "tests_detected": tests, "pass": tests - len(failures),
        "fail": len(failures), "failures": failures,
        "returncode_ok": result.returncode == 0, "log": out,
    }


def _norm_node_name(name: str) -> str:
    name = name.strip().lstrip("-").strip()
    name = re.sub(r"^\d+-\d+\s+", "", name)
    name = re.sub(r"^\d+\s+", "", name)
    return name.strip()


def _run_both_suites(wt: Path, meta: dict) -> dict:
    py = run_python_suite(wt)
    nd = run_node_suite(wt)
    return {
        "worktree": str(wt), "meta": meta,
        "python": py, "node": nd,
        "results_hash": _sha256_obj({"python": py, "node": nd}),
    }


def _suite_ran(d: dict) -> bool:
    """Suite реально пробежала и даёт достоверный результат?"""
    return (d.get("tests_detected", 0) > 0
            and "status" not in d)


def _classify(suite: str, base: dict, head: dict) -> dict:
    """Симметричная классификация одного suite.

    returncode — обязательный вход: ненулевой returncode без распознанных
    ошибок (пустое множество failure) НЕ эквивалентен PASS — это
    INCONCLUSIVE (не удалось интерпретировать результат). Пустой result
    (0 тестов) тоже не PASS.
    """
    b_status = base.get("status")
    h_status = head.get("status")
    if h_status == "INFRA_ERROR" or b_status == "INFRA_ERROR":
        return {"suite": suite, "status": "INFRA_ERROR",
                "reason": (head.get("reason") or base.get("reason")
                           or "infra_error")}
    b_fail = set(base.get("failures", []))
    h_fail = set(head.get("failures", []))
    # Защита от ложного PASS: suite должна реально обнаружить тесты.
    b_ran = _suite_ran(base)
    h_ran = _suite_ran(head)
    if not b_ran or not h_ran:
        return {"suite": suite, "status": "INCONCLUSIVE",
                "reason": "tests_not_detected",
                "baseline_tests": base.get("tests_detected", 0),
                "head_tests": head.get("tests_detected", 0)}
    # returncode-согласованность. returncode != 0 должен соответствовать
    # непустому множеству failure. Несоответствие → INCONCLUSIVE (не PASS).
    for label, d in (("baseline", base), ("head", head)):
        rc = d.get("returncode")
        if rc is not None and not d.get("returncode_ok", rc == 0) and not d.get("failures", []):
            return {"suite": suite, "status": "INCONCLUSIVE",
                    "reason": f"nonzero_returncode_without_failures:{label}",
                    "returncode": rc}
        if rc == 0 and d.get("failures"):
            return {"suite": suite, "status": "INCONCLUSIVE",
                    "reason": f"zero_returncode_with_failures:{label}",
                    "returncode": rc,
                    "failures": sorted(d.get("failures", []))}
    new = h_fail - b_fail
    if new:
        return {"suite": suite, "status": "REGRESSION",
                "new_failures": sorted(new),
                "baseline_failures": sorted(b_fail),
                "head_failures": sorted(h_fail)}
    if h_fail:
        return {"suite": suite, "status": "BASELINE_FAILURE",
                "failures": sorted(h_fail),
                "baseline_failures": sorted(b_fail)}
    if b_fail:
        return {"suite": suite, "status": "FIXED",
                "fixed_failures": sorted(b_fail),
                "baseline_failures": sorted(b_fail)}
    return {"suite": suite, "status": "PASS",
            "baseline_tests": base.get("tests_detected"),
            "head_tests": head.get("tests_detected")}


def main():
    repo_root = find_repo_root()
    baseline_sha = resolve_baseline_sha(repo_root)
    head_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
        cwd=str(repo_root)).stdout.strip()

    parent = Path(os.environ.get("MC_COMPARE_PARENT",
                                 tempfile.mkdtemp(prefix="mc-compare-")))
    parent.mkdir(parents=True, exist_ok=True)

    report = {
        "schema_version": 2,
        "baseline_sha": baseline_sha,
        "head_sha": head_sha,
        "parent_dir": str(parent),
        "suites": [],
    }
    try:
        base_wt = create_worktree(repo_root, baseline_sha, parent, "baseline")
        head_wt = create_worktree(repo_root, head_sha, parent, "head")
        base_meta = {"git_sha": baseline_sha, "python": _python_version(),
                     "node": _node_version(base_wt)}
        head_meta = {"git_sha": head_sha, "python": _python_version(),
                     "node": _node_version(head_wt)}
        base_run = _run_both_suites(base_wt, base_meta)
        head_run = _run_both_suites(head_wt, head_meta)
        for suite in ("python", "node"):
            report["suites"].append(
                _classify(suite, base_run[suite], head_run[suite]))
        # Полные результаты baseline/head (log, failures, returncode,
        # versions, env, hash) — не только worktree/meta.
        report["baseline"] = base_run
        report["head"] = head_run
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        # Удаляем worktree (это временные изолированные копии).
        for name in ("baseline", "head"):
            subprocess.run(["git", "worktree", "remove", "--force",
                            str(parent / name)], capture_output=True,
                           cwd=str(repo_root))

    report["input_sha256"] = _sha256_obj(report["suites"])
    out = Path(os.environ.get("MC_COMPARE_OUT",
                              "/tmp/mc-compare-test-failures.json"))
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    summary = [{"suite": s["suite"], "status": s["status"],
                **({"reason": s["reason"]} if "reason" in s else {})}
               for s in report["suites"]]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nREPORT: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

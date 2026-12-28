"""AUD-10: сравнение прогона тестов с baseline в isolated worktree.

Запускает реальные suites (Python unittest + Node node --test) и
сравнивает с baseline, фиксируя для каждого suite/failure статус:
PASS / BASELINE_FAILURE / NEW_FAILURE / FIXED / INFRA_ERROR / NOT_RUN.

- BASELINE_FAILURE: failure присутствует и в baseline и сейчас.
- NEW_FAILURE: failure нет в baseline, но есть сейчас.
- FIXED: failure в baseline, но нет сейчас.
- INFRA_ERROR: зависимость не установлена (npm ci не прошёл /
  Python-деплой) — не прогон, а инфраструктурная ошибка.
- NOT_RUN: suite не запущен.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

STATUSES = ("PASS", "BASELINE_FAILURE", "NEW_FAILURE", "FIXED",
            "INFRA_ERROR", "NOT_RUN")


def _run(cmd, cwd, timeout=180):
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd,
                          timeout=timeout)


def _run_python(mc_root: Path) -> dict:
    """Python unittest discover. Возвращает {tests, failures: [name]}."""
    result = _run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests",
         "-p", "test_*.py"],
        cwd=str(mc_root))
    out = result.stdout + result.stderr
    if result.returncode != 0 and "No module named" in out:
        return {"status": "INFRA_ERROR", "reason": "python deps missing",
                "tests": 0, "failures": []}
    tests = failures = 0
    m = re.search(r"Ran (\d+) tests", out)
    if m:
        tests = int(m.group(1))
    # unittest: "FAIL: name (file:line)"
    failures = []
    for line in out.splitlines():
        mm = re.match(r"^FAIL: (\S+)", line)
        if mm:
            failures.append(mm.group(1))
    return {"status": "PASS" if not failures else "RUN", "tests": tests,
            "failures": failures, "output": out}


def _run_node(mc_root: Path) -> dict:
    """Node node --test. Проверяет node_modules (INFRA_ERROR)."""
    if not (mc_root / "node_modules").exists():
        # AUD-10: npm ci реальная зависимость.
        ci = _run(["npm", "ci"], cwd=str(mc_root), timeout=300)
        if ci.returncode != 0:
            return {"status": "INFRA_ERROR",
                    "reason": "npm ci failed (deps not installed)",
                    "tests": 0, "failures": []}
    result = _run(["node", "--test", "tests/*.test.mjs"],
                  cwd=str(mc_root), timeout=300)
    out = result.stdout + result.stderr
    if "ERR_MODULE_NOT_FOUND" in out or "Cannot find module" in out:
        return {"status": "INFRA_ERROR", "reason": "node deps missing",
                "tests": 0, "failures": []}
    failures = []
    tests = 0
    # Node --test формат: "# tests 147\n# pass 139\n# fail 8"
    mt = re.search(r"# tests (\d+)", out)
    if mt:
        tests = int(mt.group(1))
    # not ok <n> <name>
    for m in re.finditer(r"^not ok \d+ (.+)$", out, re.M):
        failures.append(_norm_node_name(m.group(1)))
    return {"status": "PASS" if not failures else "RUN", "tests": tests,
            "failures": failures, "output": out}


def _norm_node_name(name: str) -> str:
    """Нормализация имени node-failure: убираем префиксы нумерации."""
    name = name.strip().lstrip("-").strip()
    # "8 buildAndWrite..." / "133-137 stage14..." -> убираем числ. префикс.
    name = re.sub(r"^\d+-\d+\s+", "", name)
    name = re.sub(r"^\d+\s+", "", name)
    return name.strip()


def parse_baseline(baseline_text: str) -> dict:
    """Базовый failures из baseline-файла."""
    py_fail = []
    node_fail = []
    for line in baseline_text.splitlines():
        line = line.strip()
        if line.startswith("FAIL:") and "test_" in line:
            py_fail.append(re.match(r"FAIL: (\S+)", line).group(1))
        elif re.match(r"^\d+\s", line) or re.match(r"^\d+-\d+\s", line):
            node_fail.append(_norm_node_name(line))
    return {"python": py_fail, "node": node_fail}


def classify(suite: str, baseline: dict, current: dict, ran: bool) -> dict:
    """Классификация результатов suite по baseline."""
    if not ran:
        return {"suite": suite, "status": "NOT_RUN", "tests": 0,
                "failures": [], "baseline_failures": baseline.get(suite, [])}
    if current.get("status") == "INFRA_ERROR":
        return {"suite": suite, "status": "INFRA_ERROR",
                "reason": current.get("reason", ""),
                "tests": 0, "failures": [],
                "baseline_failures": baseline.get(suite, [])}
    base_fail = set(baseline.get(suite, []))
    cur_fail = set(current.get("failures", []))
    suite_status = "PASS"

    def _match(cur_name: str) -> bool:
        """Совпадение current-failure с baseline (точное или по токенам)."""
        if cur_name in base_fail:
            return True
        # baseline может агрегировать stage14-site-generator в одну строку.
        for b in base_fail:
            if "stage14" in b and "stage14-site-generator" in cur_name:
                return True
        return False

    if cur_fail:
        matched = {c for c in cur_fail if _match(c)}
        if cur_fail - matched:
            suite_status = "NEW_FAILURE"
        else:
            suite_status = "BASELINE_FAILURE"
    elif base_fail:
        suite_status = "FIXED"
    return {
        "suite": suite,
        "status": suite_status,
        "tests": current.get("tests", 0),
        "failures": sorted(cur_fail),
        "fixed_failures": sorted(b for b in base_fail
                                 if not any(_match(c) for c in cur_fail)),
        "baseline_failures": sorted(base_fail),
    }


def main():
    mc_root = Path(os.environ.get("MC_ROOT_DIR",
                                  str(Path(__file__).resolve().parents[1])))
    baseline_path = Path(os.environ.get("MC_BASELINE",
                                       "/tmp/mc-baseline.txt"))
    baseline_text = baseline_path.read_text(encoding="utf-8") if \
        baseline_path.exists() else ""
    baseline = parse_baseline(baseline_text)

    # Реальный прогон каждой suite.
    py = _run_python(mc_root)
    nd = _run_node(mc_root)

    report = {
        "schema_version": 1,
        "baseline_file": str(baseline_path),
        "suites": [
            classify("python", baseline, py, ran=True),
            classify("node", baseline, nd, ran=True),
        ],
    }
    out = Path(os.environ.get("MC_COMPARE_OUT",
                              "/tmp/mc-compare-test-failures.json"))
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nREPORT: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

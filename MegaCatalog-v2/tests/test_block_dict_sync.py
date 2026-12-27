"""ТЗ H.4: синхронизация словарей лимитов между Python и JavaScript.

Общий набор тестовых случаев прогоняется через обе реализации
(_claim_limit_parts в Python и _limitUnits/_limitPeriods в JS) и
результаты должны быть одинаковыми. Семантически корректные группы:
«генератор» не приравнивается к «генерации» (инструмент ≠ единица).
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research.research_engine import _claim_limit_parts, _claim_billing_periods

# Общий набор случаев: (фраза, ожидаемая единица, ожидаемый период)
UNIT_CASES = [
    # --- generation ---
    ("100 generations per month", "generation", "month"),
    ("100 generation per month", "generation", "month"),
    ("100 генераций в месяц", "generation", "month"),
    ("100 генерации в месяц", "generation", "month"),
    # генератор — инструмент, не единица лимита: единица пуста
    ("100 генераторов в месяц", "", "month"),
    # --- export ---
    ("100 exports per week", "export", "week"),
    ("100 export per month", "export", "month"),
    ("100 экспортов в неделю", "export", "week"),
    ("100 экспорта в месяц", "export", "month"),
    ("100 экспорт в месяц", "export", "month"),
    ("100 экспорты в месяц", "export", "month"),
    ("100 выводов в месяц", "export", "month"),
    # --- action ---
    ("100 actions per day", "action", "day"),
    ("100 действий в день", "action", "day"),
    ("100 действий в месяц", "action", "month"),
    ("100 действий в неделю", "action", "week"),
    ("100 действий в год", "action", "year"),
    # --- minute ---
    ("100 minutes per month", "minute", "month"),
    ("100 минут в год", "minute", "year"),
    ("100 минут в месяц", "minute", "month"),
    # --- request ---
    ("100 requests per month", "request", "month"),
    ("100 запросов в сутки", "request", "day"),
    ("100 запроса в месяц", "request", "month"),
    # --- result ---
    ("100 results per month", "result", "month"),
    ("100 результатов в месяц", "result", "month"),
    # --- image ---
    ("100 images per month", "image", "month"),
    ("100 изображений в месяц", "image", "month"),
    ("100 картинок в месяц", "image", "month"),
    ("100 изображений в неделю", "image", "week"),
    # --- video ---
    ("100 videos per month", "video", "month"),
    ("100 видео в месяц", "video", "month"),
    ("100 видеозаписей в месяц", "video", "month"),
    # --- периоды лимита ---
    ("100 generations per day", "generation", "day"),
    ("100 генераций в день", "generation", "day"),
    ("100 генераций в сутки", "generation", "day"),
    ("100 generations per year", "generation", "year"),
    ("100 генераций в год", "generation", "year"),
    ("100 generations за весь срок подписки", "generation", "subscription"),
    ("100 generations per subscription", "generation", "subscription"),
]

# Фраза с неизвестным периодом: не числится в PRICE_PERIOD_CASES
# (нет ожидаемого периода), но передаётся в JS как отрицательный случай.
UNKNOWN_PRICE_PHRASE = "$7.99"

# Периоды цены — общие случаи для обеих реализаций
PRICE_PERIOD_CASES = [
    ("$7.99 per month", "month"),
    ("$7.99 в месяц", "month"),
    ("$7.99 per week", "week"),
    ("$7.99 в неделю", "week"),
    ("$7.99 per day", "day"),
    ("$7.99 в день", "day"),
    ("$7.99 per year", "year"),
    ("$7.99 в год", "year"),
    ("$7.99 one-time", "one-time"),
    ("$7.99 одноразово", "one-time"),
]


def _run_js_unit_cases():
    """Прогон общих случаев через JS-реализацию, возвражает словарь."""
    script = r'''
    import { readFileSync } from "fs";
    const mod = await import(process.argv[1] + "/scripts/editorial-lint.mjs");
    const cases = JSON.parse(readFileSync(process.argv[2], "utf-8"));
    const out = {};
    for (const [phrase] of cases) {
      const units = [...mod._limitUnits(phrase)].sort();
      const periods = [...mod._limitPeriods(phrase)].sort();
      out[phrase] = { unit: units[0] || "", period: periods[0] || "" };
    }
    console.log(JSON.stringify(out));
    '''
    cases_path = ROOT / "tests" / "_sync_cases.json"
    cases_path.write_text(json.dumps([[c] for c, _, _ in UNIT_CASES], ensure_ascii=False),
                          encoding="utf-8")
    try:
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script,
             str(ROOT), str(cases_path)],
            capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise RuntimeError(f"JS run failed: {proc.stderr}")
        return json.loads(proc.stdout)
    finally:
        cases_path.unlink(missing_ok=True)


def _run_js_price_cases():
    """Прогон периодов цены через JS-реализацию (_periods),
    возвражает словарь: phrase -> отсортированный список ключей."""
    script = r'''
    import { readFileSync } from "fs";
    const mod = await import(process.argv[1] + "/scripts/editorial-lint.mjs");
    const cases = JSON.parse(readFileSync(process.argv[2], "utf-8"));
    const out = {};
    for (const phrase of cases) {
      out[phrase] = [...mod._periods(phrase)].sort();
    }
    console.log(JSON.stringify(out));
    '''
    cases_path = ROOT / "tests" / "_sync_cases.json"
    # ТЗ H.4.2: неизвестная фраза добавляется в реальный вход JS,
    # чтобы результат для неё присутствовал в ответе (не в PRICE_PERIOD_CASES).
    price_phrases = [c for c, _ in PRICE_PERIOD_CASES] + [UNKNOWN_PRICE_PHRASE]
    cases_path.write_text(json.dumps(price_phrases, ensure_ascii=False),
                          encoding="utf-8")
    try:
        proc = subprocess.run(
            ["node", "--input-type=module", "-e",
             script, str(ROOT), str(cases_path)],
            capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise RuntimeError(f"JS run failed: {proc.stderr}")
        return json.loads(proc.stdout)
    finally:
        cases_path.unlink(missing_ok=True)


def test_unit_dictionary_sync_py_vs_js():
    js_results = _run_js_unit_cases()
    for phrase, expected_unit, expected_period in UNIT_CASES:
        v, u, p = _claim_limit_parts(phrase)
        js = js_results.get(phrase, {})
        assert u == expected_unit, (
            f"Python unit для {phrase!r}: {u!r}, ожидается {expected_unit!r}")
        assert p == expected_period, (
            f"Python period для {phrase!r}: {p!r}, ожидается {expected_period!r}")
        assert u == js["unit"], (
            f"Расхождение unit для {phrase!r}: Python {u!r}, JS {js['unit']!r}")
        assert p == js["period"], (
            f"Расхождение period для {phrase!r}: Python {p!r}, JS {js['period']!r}")


def test_price_period_dictionary_sync():
    # ТЗ H.4.1: периоды цены сравниваются между Python
    # (_claim_billing_periods) и JavaScript (_periods) — полные
    # множества нормализованных ключей должны быть одинаковыми.
    js_results = _run_js_price_cases()
    for phrase, expected in PRICE_PERIOD_CASES:
        py_periods = set(_claim_billing_periods(phrase))
        js_periods = set(js_results.get(phrase, []))
        assert expected in py_periods, (
            f"Python billing_period для {phrase!r}: {py_periods}, "
            f"ожидается {expected!r}")
        assert py_periods == js_periods, (
            f"Расхождение периодов цены для {phrase!r}: "
            f"Python {sorted(py_periods)}, JS {sorted(js_periods)}")


def test_price_period_negative_scenarios():
    # ТЗ H.4.2: отрицательные сценарии — неделя против месяца,
    # разовый платёж против ежемесячной, неизвестный период.
    # Сравнения полных множеств между обеими реализациями;
    # отсутствие ключа в JS-ответе — ошибка теста (прямой доступ).
    js = _run_js_price_cases()
    # 1. неделя против месяца — несовпадение
    py_w = set(_claim_billing_periods("$7.99 per week"))
    js_w = set(js["$7.99 per week"])
    assert py_w == {"week"} and js_w == {"week"}
    py_m = set(_claim_billing_periods("$7.99 per month"))
    js_m = set(js["$7.99 per month"])
    assert py_m == {"month"} and js_m == {"month"}
    assert py_w != py_m, "неделя и месяц — разные периоды"
    # 2. разовый платёж против ежемесячной — несовпадение
    py_one = set(_claim_billing_periods("$7.99 one-time"))
    js_one = set(js["$7.99 one-time"])
    assert py_one == {"one-time"} and js_one == {"one-time"}
    assert py_one != py_m, "one-time и month — разные периоды"
    # 3. неизвестный период: JS-ответ должен содержать ключ этой фразы
    #    (ТЗ H.4.2), и обе реализации независимо возвращают пустое множество.
    assert UNKNOWN_PRICE_PHRASE in js, (
        f"JS-ответ не содержит неизвестную фразу {UNKNOWN_PRICE_PHRASE!r}: "
        f"возможно, она не была передана в JS-реализацию")
    py_unknown = set(_claim_billing_periods(UNKNOWN_PRICE_PHRASE))
    js_unknown = set(js[UNKNOWN_PRICE_PHRASE])
    assert py_unknown == set() and js_unknown == set(), \
        "неизвестный период не должен давать ключей"



def test_generator_not_generation_unit():
    # Семантическое правило: «генератор» — не единица лимита.
    v, u, p = _claim_limit_parts("100 генераторов в месяц")
    assert u == "", f"генератор не должен быть единицей: {u!r}"


if __name__ == "__main__":
    failed = 0
    for fn in [
        test_unit_dictionary_sync_py_vs_js,
        test_price_period_dictionary_sync,
        test_price_period_negative_scenarios,
        test_generator_not_generation_unit,
    ]:
        try:
            fn()
            print("PASS", fn.__name__)
        except (AssertionError, RuntimeError) as e:
            failed += 1
            print("FAIL", fn.__name__, "-", e)
    if failed:
        raise SystemExit(1)
    print("ALL BLOCK DICT SYNC TESTS PASSED")

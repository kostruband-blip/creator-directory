"""Блок A (ТЗ H): проверка сравнения задач _mc_compare_tasks.

ТЗ H: action/object — обязательное совпадение; outcome — совместен, если
известен у обоих; audience — не должен противоречить; совпадение
ключевых слов без полного совпадения задачи — не equivalent.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.gemini_pipeline import _mc_extract_task, _mc_compare_tasks


def _task(text, product):
    return _mc_extract_task(text, product)


def test_same_task_equivalent():
    t1 = _task("Fun Games product helps kids create games and learn.", "Fun Games")
    t2 = _task("Fun Games product lets children create games and learn.", "Fun Games")
    assert t1["quote"] and t2["quote"], "цитата должна быть выделена"
    assert _mc_compare_tasks(t1, t2) == "equivalent"


def test_create_games_vs_musical_games_not_equivalent():
    # ТЗ H: create games vs create musical games — related, не equivalent
    t1 = _task("Fun Games product helps kids create games.", "Fun Games")
    t2 = _task("Music Studio product lets children create musical games.", "Music Studio")
    res = _mc_compare_tasks(t1, t2)
    assert res != "equivalent", "частичное совпадение — не equivalent"
    assert res == "related", f"expected related, got {res}"


def test_different_action_not_equivalent():
    t1 = _task("Fun Games product helps kids create games and learn.", "Fun Games")
    t2 = _task("Math Drills product lets children solve math problems.", "Math Drills")
    res = _mc_compare_tasks(t1, t2)
    assert res != "equivalent", "разные действия — не equivalent"


def test_contradictory_outcome_not_equivalent():
    # одинаковые action+object, непересекающиеся outcome → не equivalent
    t1 = _task("Fun Games product helps kids create games for learning.", "Fun Games")
    t2 = _task("Fun Games product helps kids create games for knowledge.", "Fun Games")
    res = _mc_compare_tasks(t1, t2)
    assert res != "equivalent", "противоречащий outcome — не equivalent"


def test_missing_quote_insufficient():
    t1 = _task("Fun Games product helps kids create games to play.", "Fun Games")
    t2 = _mc_extract_task("", "Music Studio")
    assert _mc_compare_tasks(t1, t2) == "insufficient"


def test_no_fields_insufficient():
    t1 = {"action": set(), "object": set(), "outcome": set(),
          "audience": set(), "quote": "q", "source_url": "u"}
    t2 = {"action": set(), "object": set(), "outcome": set(),
          "audience": set(), "quote": "q", "source_url": "u"}
    assert _mc_compare_tasks(t1, t2) == "insufficient"


if __name__ == "__main__":
    failed = 0
    for fn in [
        test_same_task_equivalent,
        test_create_games_vs_musical_games_not_equivalent,
        test_different_action_not_equivalent,
        test_contradictory_outcome_not_equivalent,
        test_missing_quote_insufficient,
        test_no_fields_insufficient,
    ]:
        try:
            fn()
            print("PASS", fn.__name__)
        except AssertionError as e:
            failed += 1
            print("FAIL", fn.__name__, "-", e)
    if failed:
        raise SystemExit(1)
    print("ALL BLOCK A COMPARE TESTS PASSED")

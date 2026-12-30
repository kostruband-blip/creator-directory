"""discovery-topics.json: инициализация, детерминированный выбор, исчерпание, расширение."""
import contextlib
import io
import json
import os
import pathlib
import runpy
import tempfile
import unittest
from unittest import mock

from scripts import discovery_topics as dt

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _item(topic, **kw):
    base = dt.new_item(topic)
    base.update(kw)
    return base


class PoolUnitTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_missing_file_is_seeded_with_narrow_kids_topics(self):
        pool = dt.load_pool(self.dir / "discovery-topics.json")
        self.assertEqual(pool["schema"], dt.SCHEMA)
        self.assertEqual([it["topic"] for it in pool["items"]], list(dt.SEED_TOPICS))
        self.assertTrue(all(it["status"] == "active" and it["runs"] == 0 for it in pool["items"]))
        self.assertGreaterEqual(dt.active_count(pool["items"]), dt.MIN_ACTIVE)
        self.assertTrue(any("4–6 лет" in t for t in dt.SEED_TOPICS))

    def test_pick_is_lowest_runs_then_list_order(self):
        items = [_item("a", runs=2), _item("b", runs=0), _item("c", runs=0), _item("d", runs=1)]
        self.assertEqual(dt.pick_next(items), 1)  # первая минимальная по порядку
        items[1]["status"] = "exhausted"
        self.assertEqual(dt.pick_next(items), 2)
        for it in items:
            it["status"] = "exhausted"
        self.assertIsNone(dt.pick_next(items))

    def test_exhausted_after_two_empty_runs_in_a_row(self):
        it = _item("x")
        self.assertEqual(dt.record_run(it, generated=5, added=0), "active")
        self.assertEqual(it["empty_streak"], 1)
        self.assertEqual(dt.record_run(it, generated=5, added=0), "exhausted")
        self.assertEqual(it["empty_streak"], 2)

    def test_empty_streak_resets_on_added(self):
        it = _item("x")
        dt.record_run(it, generated=3, added=0)
        dt.record_run(it, generated=3, added=2)
        self.assertEqual(it["empty_streak"], 0)
        self.assertEqual(it["status"], "active")

    def test_exhausted_at_three_runs_with_ratio_below_threshold(self):
        it = _item("x")
        dt.record_run(it, generated=10, added=1)
        dt.record_run(it, generated=10, added=1)
        self.assertEqual(it["status"], "active")  # runs == 2
        self.assertEqual(dt.record_run(it, generated=10, added=1), "exhausted")  # 3/30 = 0.1 < 0.15

    def test_not_exhausted_when_ratio_meets_threshold(self):
        it = _item("x")
        dt.record_run(it, generated=10, added=2)
        dt.record_run(it, generated=10, added=2)
        self.assertEqual(dt.record_run(it, generated=10, added=2), "active")  # 6/30 = 0.2

    def test_expansion_filters_duplicates_paraphrases_and_long_text(self):
        items = [_item("чтение и фонетика × 4–6 лет × учить буквы и звуки")]
        candidates = [
            "чтение и фонетика × 4–6 лет × учить буквы и звуки",      # дубликат
            "учить буквы и звуки × 4–6 лет × чтение и фонетика",      # перефразировка (то же множество слов)
            "Робот-кодер × 8–10 лет × собирать и программировать",
            "робот-кодер  × 8–10 лет × собирать и программировать",   # дубликат после нормализации
            "",
            "x" * (dt.MAX_TOPIC_LEN + 1),
            "Музыкальная шкатулка × 3–5 лет × слушать и узнавать мелодии",
        ]
        new = dt.filter_expansion(items, candidates, room=10)
        self.assertEqual(new, [
            "Робот-кодер × 8–10 лет × собирать и программировать",
            "Музыкальная шкатулка × 3–5 лет × слушать и узнавать мелодии",
        ])

    def test_expansion_respects_cap_room_and_max_per_request(self):
        items = [_item("тема-0")]
        many = [f"отдельная тема {i} про детей" for i in range(20)]
        self.assertEqual(dt.filter_expansion(items, many, room=0), [])
        self.assertEqual(len(dt.filter_expansion(items, many, room=3)), 3)
        self.assertEqual(len(dt.filter_expansion(items, many, room=50)), dt.EXPAND_MAX)

    def test_cap_of_hundred_active_topics_blocks_expansion(self):
        items = [_item(f"тема {i}") for i in range(dt.TOPICS_CAP)]
        room = dt.TOPICS_CAP - dt.active_count(items)
        self.assertEqual(room, 0)
        self.assertEqual(dt.filter_expansion(items, ["новая тема"], room=room), [])

    def test_extract_candidates_accepts_strings_and_objects_only(self):
        self.assertEqual(dt.extract_candidates(["a", {"topic": "b"}, 3, None]), ["a", "b"])
        self.assertEqual(dt.extract_candidates({"topics": ["c"]}), ["c"])
        self.assertEqual(dt.extract_candidates("not a list"), [])

    def test_save_is_atomic_and_leaves_no_temp_files(self):
        path = self.dir / "discovery-topics.json"
        dt.save_pool(path, dt.seeded_pool())
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["schema"], dt.SCHEMA)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["discovery-topics.json"])

    def test_invalid_file_is_reseeded_with_warning(self):
        path = self.dir / "discovery-topics.json"
        path.write_text("{not json", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pool = dt.load_pool(path)
        self.assertIn("DISCOVERY_TOPICS_RESET", out.getvalue())
        self.assertEqual(len(pool["items"]), len(dt.SEED_TOPICS))


class EnqueueTopicsTest(unittest.TestCase):
    """Запуск enqueue_batch.py с подменённым Gemini: prompt-зависимые ответы, без сети."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name)
        (self.data / "discovery").mkdir()
        self.topics_path = self.data / "discovery" / "discovery-topics.json"
        self.calls = []

    def tearDown(self):
        self._tmp.cleanup()

    def _write_pool(self, items):
        self.topics_path.write_text(json.dumps({"schema": dt.SCHEMA, "items": items}, ensure_ascii=False), encoding="utf-8")

    def _read_pool(self):
        return json.loads(self.topics_path.read_text(encoding="utf-8"))

    def _run(self, tools_payload, expansion=None, expansion_error=None):
        def gemini(prompt, **kwargs):
            self.calls.append(prompt)
            if "НОВЫЕ ПОДТЕМЫ" in prompt:
                if expansion_error is not None:
                    raise expansion_error
                return {"text": json.dumps(expansion if expansion is not None else [])}
            return {"text": json.dumps(tools_payload)}

        env = {"MC_DATA": str(self.data), "MC_COUNT": "1", "MC_TOPIC": "fallback topic"}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch("research.gemini_dispatcher.generate_content", side_effect=gemini), \
             mock.patch("scripts.pipeline_guards.probe_candidate_url", return_value=(True, "ok_2000")), \
             contextlib.redirect_stdout(out):
            runpy.run_path(str(ROOT / "scripts" / "enqueue_batch.py"), run_name="__topics__")
        return out.getvalue()

    def _tool(self, slug):
        return [{"name": slug.title(), "slug": slug, "url": f"https://{slug}.example/"}]

    def test_first_run_seeds_file_and_uses_first_active_topic(self):
        out = self._run(self._tool("fresh-one"))
        pool = self._read_pool()
        self.assertEqual(len(pool["items"]), len(dt.SEED_TOPICS))
        self.assertIn(dt.SEED_TOPICS[0], self.calls[0])
        self.assertEqual(pool["items"][0]["runs"], 1)
        self.assertEqual(pool["items"][0]["added"], 1)
        self.assertEqual(pool["items"][1]["runs"], 0)
        self.assertIn("ENQUEUE_STATS:", out)

    def test_next_run_picks_least_run_topic(self):
        items = [dt.new_item(t) for t in dt.SEED_TOPICS]
        items[0]["runs"] = 2
        items[1]["runs"] = 1
        self._write_pool(items)
        self._run(self._tool("fresh-two"))
        self.assertIn(dt.SEED_TOPICS[2], self.calls[0])  # runs == 0, первая по порядку
        self.assertEqual(self._read_pool()["items"][2]["runs"], 1)

    def test_empty_streak_two_exhausts_topic_in_enqueue(self):
        items = [dt.new_item(t) for t in dt.SEED_TOPICS]
        items[0]["empty_streak"] = 1
        self._write_pool(items)
        self._run([])  # ничего не добавлено
        self.assertEqual(self._read_pool()["items"][0]["status"], "exhausted")

    def test_single_expansion_request_when_fewer_than_five_active(self):
        items = [dt.new_item(t) for t in dt.SEED_TOPICS]
        for it in items[3:]:
            it["status"] = "exhausted"
        self._write_pool(items)
        expansion = [
            "Новая тема × 5–7 лет × учить цифры",
            dt.SEED_TOPICS[0],                       # дубликат существующей
            "учить цифры × 5–7 лет × новая тема",     # перефразировка новой (то же множество слов)
        ]
        self._run(self._tool("fresh-three"), expansion=expansion)
        expansion_calls = [c for c in self.calls if "НОВЫЕ ПОДТЕМЫ" in c]
        self.assertEqual(len(expansion_calls), 1)
        topics = [it["topic"] for it in self._read_pool()["items"]]
        self.assertIn("Новая тема × 5–7 лет × учить цифры", topics)
        self.assertEqual(topics.count(dt.SEED_TOPICS[0]), 1)
        self.assertEqual(sum(1 for t in topics if "учить цифры" in t), 1)

    def test_expansion_error_does_not_break_run(self):
        items = [dt.new_item(t) for t in dt.SEED_TOPICS]
        for it in items[2:]:
            it["status"] = "exhausted"
        self._write_pool(items)
        out = self._run(self._tool("fresh-four"), expansion_error=RuntimeError("network down"))
        self.assertIn("DISCOVERY_TOPICS_EXPAND_FAILED: RuntimeError", out)
        self.assertIn("ENQUEUE_STATS:", out)
        self.assertEqual(len([c for c in self.calls if "НОВЫЕ ПОДТЕМЫ" in c]), 1)
        queue = json.loads((self.data / "discovery" / "queue.json").read_text(encoding="utf-8"))
        self.assertEqual([x["slug"] for x in queue["items"]], ["fresh-four"])

    def test_invalid_expansion_response_is_ignored(self):
        items = [dt.new_item(t) for t in dt.SEED_TOPICS]
        for it in items[1:]:
            it["status"] = "exhausted"
        self._write_pool(items)
        out = self._run(self._tool("fresh-five"), expansion="not a list")
        self.assertIn("DISCOVERY_TOPICS_EXPANDED: 0", out)
        self.assertEqual(sum(1 for it in self._read_pool()["items"] if it["status"] == "active"), 1)

    def test_no_expansion_when_enough_active(self):
        self._run(self._tool("fresh-six"))
        self.assertEqual([c for c in self.calls if "НОВЫЕ ПОДТЕМЫ" in c], [])


if __name__ == "__main__":
    unittest.main()

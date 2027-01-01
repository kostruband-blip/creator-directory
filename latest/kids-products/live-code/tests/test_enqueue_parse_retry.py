"""Повтор запроса кандидатов в scripts/enqueue_batch.py при сбое разбора ответа модели.

Настоящий enqueue_batch.py запускается в подпроцессе. Диспетчер Gemini (research.gemini_dispatcher.
generate_content) и проба URL (scripts.pipeline_guards.probe_candidate_url) подменяются заранее,
поэтому сети и модели нет. Ответы модели отдаются по порядку вызовов.

Проверяется:
  * первый ответ обрезан внутри записи (Unterminated string), второй валиден -> кандидат в очереди;
  * оба ответа битые -> контролируемый код выхода 3, без traceback, без фиктивных кандидатов;
  * валидный первый ответ -> ровно один запрос (повтор не нужен);
  * добор (refill): обрезанный ответ, затем валидный -> кандидат добавлен.

Запуск: из MegaCatalog-v2:  python3 -m unittest tests.test_enqueue_parse_retry -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Обрыв внутри первой записи: parse_json_resilient не восстанавливает ни одной полной записи.
TRUNCATED = '[{"name":"Tool A","slug":"tool-a","url":"https://tool-a.exam'
VALID_A = '[{"name":"Tool A","slug":"tool-a","url":"https://tool-a.example.com"}]'
EMPTY = "[]"

RUNNER = r"""
import json, os, runpy, sys
root = os.environ["MC_TEST_ROOT"]
sys.path.insert(0, root)
import research.gemini_dispatcher as gd
import scripts.pipeline_guards as pg

responses = json.loads(os.environ["FAKE_RESPONSES"])
calls = []

def fake_generate(prompt, **kwargs):
    i = len(calls)
    calls.append(kwargs)
    text = responses[i] if i < len(responses) else "[]"
    return {"text": text}

gd.generate_content = fake_generate
pg.probe_candidate_url = lambda url, *a, **k: (True, "ok")
try:
    runpy.run_path(os.path.join(root, "scripts", "enqueue_batch.py"), run_name="__main__")
finally:
    print("FAKE_CALLS:" + str(len(calls)), file=sys.stderr)
"""


class EnqueueParseRetryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name) / "data"
        self.data.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def run_enqueue(self, responses):
        env = {k: v for k, v in os.environ.items() if k not in ("MC_TOPIC", "MC_COUNT")}
        env.update({
            "MC_TEST_ROOT": str(ROOT),
            "PYTHONPATH": str(ROOT),
            "MC_DATA": str(self.data),
            "MC_EXPORTS_DIR": str(self.data / "exports"),
            "MC_COUNT": "1",
            "MC_TOPIC": "test topic",
            "FAKE_RESPONSES": json.dumps(responses),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        return subprocess.run([sys.executable, "-c", RUNNER], env=env, cwd=str(ROOT),
                              capture_output=True, text=True, timeout=120)

    def queue_slugs(self):
        qp = self.data / "discovery" / "queue.json"
        if not qp.exists():
            return []
        raw = json.loads(qp.read_text(encoding="utf-8"))
        return [x.get("slug") for x in raw.get("items", []) if isinstance(x, dict)]

    def test_truncated_first_reply_then_valid_is_queued(self):
        r = self.run_enqueue([TRUNCATED, VALID_A])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("FAKE_CALLS:2", r.stderr)
        self.assertIn("ENQUEUE_PARSE_RETRY", r.stdout + r.stderr)
        self.assertIn("BATCH QUEUED: 1", r.stdout)
        self.assertEqual(self.queue_slugs(), ["tool-a"])

    def test_both_replies_broken_fails_controlled_without_fake_candidates(self):
        r = self.run_enqueue([TRUNCATED, TRUNCATED])
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        self.assertIn("ENQUEUE_PARSE_FAILED", r.stderr)
        self.assertIn("FAKE_CALLS:2", r.stderr)
        self.assertNotIn("BATCH QUEUED", r.stdout)
        self.assertEqual(self.queue_slugs(), [])
        # В диагностике нет фрагментов ответа модели.
        self.assertNotIn("tool-a.exam", r.stdout + r.stderr)

    def test_valid_first_reply_makes_exactly_one_request(self):
        r = self.run_enqueue([VALID_A])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("FAKE_CALLS:", r.stderr)
        self.assertNotIn("FAKE_CALLS:2", r.stderr)
        self.assertNotIn("ENQUEUE_PARSE_RETRY", r.stdout + r.stderr)
        self.assertEqual(self.queue_slugs(), ["tool-a"])

    def test_refill_truncated_then_valid_is_queued(self):
        # Первый шаг: пустой список — добор обязателен. Добор: обрыв, затем валидный ответ.
        r = self.run_enqueue([EMPTY, TRUNCATED, VALID_A])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("ENQUEUE_PARSE_RETRY", r.stdout + r.stderr)
        self.assertEqual(self.queue_slugs(), ["tool-a"])


if __name__ == "__main__":
    unittest.main()

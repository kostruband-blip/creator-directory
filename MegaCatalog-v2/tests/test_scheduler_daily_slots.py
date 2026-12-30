"""scheduler.py: ежедневные слоты с {date}, идемпотентность, SCHEDULER_SKIP, прежние слоты."""
import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

_HERE = pathlib.Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location(
    "mc_scheduler", _HERE.parent / "scripts" / "scheduler.py")
sched = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(sched)

UTC = dt.timezone.utc
DAILY_SLOT = {
    "id": "daily-{date}-kids-01",
    "catalog": "kids-products",
    "profile": "kids-products",
    "topic": "kids apps, learning platforms, subscriptions and parental controls",
    "count": 4,
    "at": "02:07",
}


def _at(day: str, hm: str) -> dt.datetime:
    h, m = hm.split(":")
    return dt.datetime.fromisoformat(f"{day}T{h}:{m}:30").replace(tzinfo=UTC)


class SchedulerTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.schedule = self.root / "schedule.json"
        self.state = self.root / ".scheduler-state.json"
        self.batch = self.root / "batch-request.json"
        self.catalog_data = self.root / "kids-data"
        self.catalog_data.mkdir()
        self._env = mock.patch.dict(os.environ, {"MC_CATALOG_DATA": str(self.catalog_data)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def _write_schedule(self, slots):
        self.schedule.write_text(json.dumps({"slots": slots}, ensure_ascii=False), encoding="utf-8")

    def _run(self, now):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = sched.main(batch_req_path=self.batch, now=now,
                            schedule_path=self.schedule, state_path=self.state)
        self.assertEqual(rc, 0)
        return buf.getvalue().strip()

    def _batch(self):
        return json.loads(self.batch.read_text(encoding="utf-8"))

    def _mark_done(self, request_id):
        """Имитирует завершение прогона: pipeline пишет .last-batch-request-id."""
        (self.catalog_data / ".last-batch-request-id").write_text(request_id + "\n", encoding="utf-8")


class DailyDateSlotTests(SchedulerTestBase):
    def setUp(self):
        super().setUp()
        self._write_schedule([DAILY_SLOT])

    def test_render_substitutes_utc_date_only_when_token_present(self):
        now = _at("2026-12-30", "02:07")
        self.assertEqual(sched.render_slot_id("daily-{date}-kids-01", now), "daily-2026-12-30-kids-01")
        self.assertEqual(sched.render_slot_id("2026-12-24-kids-10", now), "2026-12-24-kids-10")

    def test_not_due_at_0206_utc(self):
        out = self._run(_at("2026-12-30", "02:06"))
        self.assertEqual(out, "SCHEDULER_IDLE")
        self.assertFalse(self.batch.exists())

    def test_fires_at_0207_utc_with_substituted_date(self):
        out = self._run(_at("2026-12-30", "02:07"))
        self.assertIn("SCHEDULER_DISPATCHED: daily-2026-12-30-kids-01", out)
        data = self._batch()
        self.assertEqual(data["id"], "daily-2026-12-30-kids-01")
        self.assertEqual(data["catalog"], "kids-products")
        self.assertEqual(data["profile"], "kids-products")
        self.assertEqual(data["count"], 4)
        self.assertEqual(data["topic"], DAILY_SLOT["topic"])

    def test_same_day_repeat_is_skipped_via_dispatched(self):
        self._run(_at("2026-12-30", "02:07"))
        self._mark_done("daily-2026-12-30-kids-01")
        out = self._run(_at("2026-12-30", "03:30"))
        self.assertEqual(out, "SCHEDULER_IDLE")
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(state["dispatched"], ["daily-2026-12-30-kids-01"])

    def test_next_day_fires_again_with_new_date(self):
        self._run(_at("2026-12-30", "02:07"))
        self._mark_done("daily-2026-12-30-kids-01")
        out = self._run(_at("2026-12-31", "02:07"))
        self.assertIn("SCHEDULER_DISPATCHED: daily-2026-12-31-kids-01", out)
        self.assertEqual(self._batch()["id"], "daily-2026-12-31-kids-01")
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(state["dispatched"], ["daily-2026-12-30-kids-01", "daily-2026-12-31-kids-01"])


class ManualRequestProtectionTests(SchedulerTestBase):
    def test_active_manual_request_is_not_overwritten(self):
        self._write_schedule([DAILY_SLOT])
        manual = {"id": "manual-2026-12-30-x", "catalog": "", "profile": "saas", "topic": "t", "count": 2}
        self.batch.write_text(json.dumps(manual), encoding="utf-8")
        before = self.batch.read_text(encoding="utf-8")
        out = self._run(_at("2026-12-30", "02:07"))
        self.assertIn("SCHEDULER_SKIP: pending request manual-2026-12-30-x blocks slot daily-2026-12-30-kids-01", out)
        self.assertEqual(self.batch.read_text(encoding="utf-8"), before)
        self.assertFalse(self.state.exists(), "skipped slot must not be marked dispatched")

    def test_finished_manual_request_does_not_block(self):
        self._write_schedule([DAILY_SLOT])
        self.batch.write_text(json.dumps({"id": "manual-old", "catalog": ""}), encoding="utf-8")
        self._mark_done("manual-old")
        out = self._run(_at("2026-12-30", "02:07"))
        self.assertIn("SCHEDULER_DISPATCHED: daily-2026-12-30-kids-01", out)


class LegacySlotBehaviourTests(SchedulerTestBase):
    LEGACY = [
        {"id": "2026-12-24-kids-10", "catalog": "kids-products", "profile": "kids-products",
         "topic": "kids", "count": 3, "at": "04:09"},
        {"id": "2026-12-24-batch-18", "catalog": "", "profile": "saas",
         "topic": "AI video", "count": 2, "at": "05:09"},
    ]

    def test_legacy_id_without_token_is_used_verbatim(self):
        self._write_schedule(self.LEGACY)
        out = self._run(_at("2026-12-30", "04:10"))
        self.assertIn("SCHEDULER_DISPATCHED: 2026-12-24-kids-10 at 04:09 catalog=kids-products", out)
        self.assertEqual(self._batch()["id"], "2026-12-24-kids-10")

    def test_legacy_not_due_before_at(self):
        self._write_schedule(self.LEGACY)
        self.assertEqual(self._run(_at("2026-12-30", "04:08")), "SCHEDULER_IDLE")
        self.assertFalse(self.batch.exists())

    def test_only_one_slot_per_call_in_time_order(self):
        self._write_schedule(self.LEGACY)
        out = self._run(_at("2026-12-30", "06:00"))
        self.assertEqual(out.count("SCHEDULER_DISPATCHED"), 1)
        self.assertIn("2026-12-24-kids-10", out)
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["dispatched"], ["2026-12-24-kids-10"])

    def test_legacy_and_daily_slots_coexist(self):
        self._write_schedule(self.LEGACY + [DAILY_SLOT])
        out = self._run(_at("2026-12-30", "02:07"))
        self.assertIn("SCHEDULER_DISPATCHED: daily-2026-12-30-kids-01", out)


if __name__ == "__main__":
    unittest.main()

"""AUD-01: атомарный quarantine CandidateQueue, reconciliation, идемпотентность."""
import json
import tempfile
import unittest
from pathlib import Path

from discovery.candidate_queue import (
    CandidateQueue,
    QuarantineConflictError,
    QuarantineIntegrityError,
)


class QuarantineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.queue = CandidateQueue(self.dir / "queue.json")

    def tearDown(self):
        self.tmp.cleanup()

    def _item(self, cid="cid-1", **extra):
        item = {"candidate_id": cid, "name": "n", "url": "https://example.com",
                "canonical_url": "https://example.com", "status": "processing",
                "attempts": 1}
        item.update(extra)
        return item

    def test_item_without_candidate_id_removed_from_queue(self):
        item = {"name": "no-id", "url": "https://x.example",
                "canonical_url": "https://x.example", "status": "processing"}
        self.queue._write({"schema": "candidate-queue-v1",
                           "items": [item]})
        rec = self.queue.quarantine_item(item, reason="no_candidate_id")
        # Запись удалена из активной очереди.
        self.assertEqual(self.queue.list_items(), [])
        # Исходная запись целиком в quarantine.
        self.assertEqual(rec["item"], item)
        self.assertEqual(rec["reason"], "no_candidate_id")
        self.assertIsNotNone(rec["original_index"])
        self.assertEqual(rec["original_index"], 0)

    def test_original_index_saved_before_filter(self):
        good = self._item("cid-good")
        damaged = self._item("cid-bad")
        self.queue._write({"schema": "candidate-queue-v1",
                           "items": [good, damaged]})
        rec = self.queue.quarantine_item(damaged, reason="bad")
        self.assertEqual(rec["original_index"], 1)
        # Удалён именно второй элемент, первый остался.
        remaining = self.queue.list_items()
        self.assertEqual([x["candidate_id"] for x in remaining], ["cid-good"])

    def test_identical_reprocess_no_duplicate(self):
        item = self._item()
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        self.queue.quarantine_item(item, reason="r1")
        # Повторная обработка идентичного элемента — идемпотентный успех.
        rec2 = self.queue.quarantine_item(item, reason="r2")
        self.assertEqual(rec2["quarantine_id"], "cid-1")
        qfiles = list((self.queue.quarantine_dir()).glob("*.json"))
        self.assertEqual(len(qfiles), 1)

    def test_conflicting_content_raises(self):
        item = self._item()
        self.queue.quarantine_item(item, reason="r1")
        # Другое содержимое с тем же qid — явный конфликт, без перезаписи.
        with self.assertRaises(QuarantineConflictError):
            self.queue.quarantine_item(
                {**item, "name": "tampered"}, reason="r2")
        qfiles = list((self.queue.quarantine_dir()).glob("*.json"))
        self.assertEqual(len(qfiles), 1)
        saved = json.loads(qfiles[0].read_text(encoding="utf-8"))
        self.assertEqual(saved["item"]["name"], "n")  # исходное сохранено

    def test_crash_between_quarantine_and_queue_write_recovered(self):
        item = self._item()
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        # Авария после durable quarantine, но до удаления из очереди:
        # для симуляции — записали quarantine напрямую, очередь не меняли.
        self.queue.quarantine_item(item, reason="crash-sim")
        self.queue._write({"schema": "candidate-queue-v1",
                           "items": [item]})  # будто удаление не произошло
        # reconciliation убирает запись из активной очереди.
        n = self.queue.reconcile_quarantine()
        self.assertEqual(n, 1)
        self.assertEqual(self.queue.list_items(), [])

    def test_reconcile_idempotent(self):
        item = self._item()
        self.queue.quarantine_item(item, reason="r")
        self.assertEqual(self.queue.reconcile_quarantine(), 1)
        self.assertEqual(self.queue.reconcile_quarantine(), 1)
        self.assertEqual(self.queue.list_items(), [])

    def test_reconcile_keeps_unrelated_items(self):
        keep = self._item("cid-keep")
        gone = self._item("cid-gone")
        self.queue.quarantine_item(gone, reason="r")
        self.queue._write({"schema": "candidate-queue-v1",
                           "items": [keep, gone]})
        self.queue.reconcile_quarantine()
        remaining = self.queue.list_items()
        self.assertEqual([x["candidate_id"] for x in remaining], ["cid-keep"])

    def test_no_item_stuck_in_processing_after_quarantine(self):
        item = self._item()
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        self.queue.quarantine_item(item, reason="r")
        stats = self.queue.stats()
        self.assertEqual(stats.get("processing", 0), 0)
        self.assertEqual(stats["total"], 0)


class DurabilityContractTests(unittest.TestCase):
    """AUD-06: явный Windows-контракт durability."""

    def test_strict_rejects_windows_at_construction(self):
        import tempfile, unittest.mock as mock
        from discovery.candidate_queue import CandidateQueue
        from scripts.atomic_io import DurabilityError
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("discovery.candidate_queue._SUPPORTS_DIR_FSYNC", False):
                with self.assertRaises(DurabilityError):
                    CandidateQueue(path=f"{d}/q.json",
                                   require_dir_fsync=True)

    def test_weak_mode_allows_windows(self):
        import tempfile, unittest.mock as mock
        from discovery.candidate_queue import CandidateQueue
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("discovery.candidate_queue._SUPPORTS_DIR_FSYNC", False):
                q = CandidateQueue(path=f"{d}/q.json",
                                   require_dir_fsync=False)
                self.assertFalse(q.require_dir_fsync)

    def test_strict_posix_ok(self):
        import tempfile, os
        from discovery.candidate_queue import CandidateQueue
        if os.name == "nt":
            self.skipTest("POSIX path")
        with tempfile.TemporaryDirectory() as d:
            q = CandidateQueue(path=f"{d}/q.json", require_dir_fsync=True)
            self.assertTrue(q.require_dir_fsync)


class Aud01RegressionTests(unittest.TestCase):
    """AUD-01: регрессии дефектов восстановления карантина."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.queue = CandidateQueue(self.dir / "queue.json")

    def tearDown(self):
        self.tmp.cleanup()

    def _item(self, cid="cid-1", **extra):
        item = {"candidate_id": cid, "name": "n", "url": "https://example.com",
                "canonical_url": "https://example.com", "status": "processing",
                "attempts": 1}
        item.update(extra)
        return item

    def test_idempotent_quarantine_still_removes_from_queue(self):
        """Регрессия: идентичный qid не должен рано вернуть без удаления.

        Сценарий сбоя: карантин уже создан, но запись осталась в очереди.
        Повторный вызов должен исключить кандидата из очереди.
        """
        item = self._item()
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        self.queue.quarantine_item(item, reason="r1")
        # Симуляция незавершённой транзакции: кандидат снова в очереди.
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        # Повторный идентичный вызов — идемпотентно, но удаляет из очереди.
        rec = self.queue.quarantine_item(item, reason="r2")
        self.assertEqual(rec["quarantine_id"], "cid-1")
        self.assertEqual(self.queue.list_items(), [])

    def test_damaged_quarantine_does_not_remove_candidate(self):
        """Повреждённый карантин-файл — кандидат НЕ удаляется из очереди."""
        item = self._item()
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        qroot = self.queue.quarantine_dir()
        qroot.mkdir(parents=True, exist_ok=True)
        (qroot / "cid-1.json").write_text("{not valid json", encoding="utf-8")
        with self.assertRaises(QuarantineIntegrityError):
            self.queue.reconcile_quarantine()
        # Кандидат остался в активной очереди.
        self.assertEqual(len(self.queue.list_items()), 1)

    def test_claim_next_reconciles_before_selection(self):
        """claim_next восстанавливает карантин до выбора кандидата."""
        item = self._item()
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        self.queue.quarantine_item(item, reason="r")
        # Кандидат снова в очереди (незавершённая транзакция).
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        # claim_next должен его восстановить, а не выдать как active.
        self.assertIsNone(self.queue.claim_next())
        self.assertEqual(self.queue.list_items(), [])

    def test_bootstrap_reconciles(self):
        item = self._item()
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        self.queue.quarantine_item(item, reason="r")
        self.queue._write({"schema": "candidate-queue-v1", "items": [item]})
        self.assertEqual(self.queue.bootstrap(), 1)
        self.assertEqual(self.queue.list_items(), [])

    def test_reconcile_matches_by_content_not_only_candidate_id(self):
        """Несовпадающее содержимое карантин-записи — ошибка, не удаление."""
        keep = self._item("cid-keep")
        gone = self._item("cid-gone")
        self.queue._write({"schema": "candidate-queue-v1",
                           "items": [keep, gone]})
        self.queue.quarantine_item(gone, reason="r")
        # Восстановим gone в активной очереди (сценарий сбоя), чтобы
        # reconcile сравнил содержимое карантин-записи с кандидатом.
        self.queue._write({"schema": "candidate-queue-v1",
                           "items": [keep, gone]})
        # Заменим карантин-запись на другое содержимое с тем же candidate_id.
        qroot = self.queue.quarantine_dir()
        tampered = {"quarantine_id": "cid-gone", "candidate_id": "cid-gone",
                    "item": {**gone, "name": "tampered"}}
        (qroot / "cid-gone.json").write_text(json.dumps(tampered),
                                             encoding="utf-8")
        with self.assertRaises(QuarantineIntegrityError):
            self.queue.reconcile_quarantine()
        # Обе записи остались.
        self.assertEqual(len(self.queue.list_items()), 2)


if __name__ == "__main__":
    unittest.main()

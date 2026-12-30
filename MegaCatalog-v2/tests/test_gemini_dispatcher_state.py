"""Межпроцессное сохранение пауз pcd/kcd в research/gemini_dispatcher.py.

Проверяется: раздельное хранение pcd (key_tag+model) и kcd (key_tag), отсутствие
секретов в файле, переживание перезагрузки состояния, max(old, new) без
затирания более свежей метки, игнорирование истёкших, нечисловых и битых
записей. Сетевых вызовов нет: urlopen и время сна подменены.
"""

import io
import json
import math
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import research.gemini_dispatcher as gd  # noqa: E402

NOW = 1_000_000.0
SECRET_A = "AIza-TEST-SECRET-KEY-AAAA"
SECRET_B = "AIza-TEST-SECRET-KEY-BBBB"
SECRET_C = "AIza-TEST-SECRET-KEY-CCCC"


def _reset_memory():
    gd._ST.update(cells=[], ts=0.0, cur=0, nxt=0.0, pcd={}, kcd={})


class _Resp:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def _http_error(code):
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(b"{}"))


class _FakeApi:
    """Подмена urlopen: ответ по API-ключу из заголовка запроса."""

    def __init__(self, codes_by_key):
        self.codes_by_key = codes_by_key
        self.seen_keys = []

    def __call__(self, req, timeout=None):
        key = req.get_header("X-goog-api-key")
        self.seen_keys.append(key)
        code = self.codes_by_key.get(key, 200)
        if code != 200:
            raise _http_error(code)
        body = json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
        return _Resp(body.encode("utf-8"))


def _cell(secret, model):
    return {"key": secret, "tag": gd._ktag(secret), "model": model}


class DispatcherStateTests(unittest.TestCase):
    def setUp(self):
        _reset_memory()
        self.tmp = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.tmp.name, "state", "gemini-state.json")

    def tearDown(self):
        self.tmp.cleanup()
        _reset_memory()

    def _generate(self, cells, api):
        with patch.dict(os.environ, {"MC_GEMINI_STATE_FILE": self.state_path}), \
                patch.object(gd, "_cells", lambda: cells), \
                patch.object(gd.urllib.request, "urlopen", api), \
                patch.object(gd.time, "sleep", lambda s: None):
            return gd.generate_content("prompt")

    def test_pcd_and_kcd_saved_separately_without_secrets(self):
        cells = [_cell(SECRET_A, "model-one"), _cell(SECRET_B, "model-two"),
                 _cell(SECRET_C, "model-one")]
        # A: 503 — модельная пауза pcd; B: 401 — ключевая пауза kcd; C успешен.
        api = _FakeApi({SECRET_A: 503, SECRET_B: 401})
        result = self._generate(cells, api)
        self.assertEqual(result["model"], "model-one")

        raw = Path(self.state_path).read_text(encoding="utf-8")
        for secret in (SECRET_A, SECRET_B, SECRET_C):
            self.assertNotIn(secret, raw)
        data = json.loads(raw)
        self.assertEqual(set(data), {"version", "pcd", "kcd"})
        self.assertEqual(list(data["pcd"]), [f"{gd._ktag(SECRET_A)}|model-one"])
        self.assertEqual(list(data["kcd"]), [gd._ktag(SECRET_B)])
        # модельная пауза не попала в ключевую и наоборот
        self.assertNotIn(gd._ktag(SECRET_A), data["kcd"])
        self.assertNotIn(f"{gd._ktag(SECRET_B)}|model-two", data["pcd"])
        self.assertGreater(data["pcd"][f"{gd._ktag(SECRET_A)}|model-one"]["expires_at"], 0)

    def test_pauses_survive_reload_in_new_instance(self):
        cells = [_cell(SECRET_A, "model-one"), _cell(SECRET_B, "model-two"),
                 _cell(SECRET_C, "model-one")]
        self._generate(cells, _FakeApi({SECRET_A: 503, SECRET_B: 401}))

        # «Новый экземпляр»: память пуста, паузы должны подтянуться из файла.
        _reset_memory()
        api = _FakeApi({})
        result = self._generate(cells, api)
        self.assertEqual(result["model"], "model-one")
        # уже приостановленные A (pcd) и B (kcd) не вызываются повторно
        self.assertEqual(api.seen_keys, [SECRET_C])

    def test_newer_timestamp_in_file_is_not_overwritten(self):
        gd.write_pause_state(self.state_path, {}, {"tag-x": NOW + 1000}, now=NOW)
        gd.write_pause_state(self.state_path, {}, {"tag-x": NOW + 10}, now=NOW)
        _pcd, kcd = gd.read_pause_state(self.state_path, now=NOW)
        self.assertEqual(kcd["tag-x"], NOW + 1000)

        gd.write_pause_state(self.state_path, {("tag-x", "m"): NOW + 500}, {}, now=NOW)
        gd.write_pause_state(self.state_path, {("tag-x", "m"): NOW + 5}, {}, now=NOW)
        pcd, _kcd = gd.read_pause_state(self.state_path, now=NOW)
        self.assertEqual(pcd[("tag-x", "m")], NOW + 500)

    def test_expired_and_invalid_entries_are_ignored(self):
        payload = {
            "version": 1,
            "pcd": {
                "t|m_expired": {"expires_at": NOW - 1},
                "t|m_equal_now": {"expires_at": NOW},
                "t|m_string": {"expires_at": "soon"},
                "t|m_bool": {"expires_at": True},
                "t|m_nan": {"expires_at": float("nan")},
                "no-separator": {"expires_at": NOW + 50},
                "t|m_flat": NOW + 50,
                "t|m_ok": {"expires_at": NOW + 50},
            },
            "kcd": {
                "tag_ok": {"expires_at": NOW + 60},
                "tag_expired": {"expires_at": NOW - 5},
                "tag_bad": {"expires_at": None},
                "": {"expires_at": NOW + 60},
            },
        }
        Path(self.state_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.state_path).write_text(json.dumps(payload), encoding="utf-8")
        pcd, kcd = gd.read_pause_state(self.state_path, now=NOW)
        self.assertEqual(pcd, {("t", "m_ok"): NOW + 50})
        self.assertEqual(kcd, {"tag_ok": NOW + 60})
        self.assertFalse(any(math.isnan(v) for v in list(pcd.values()) + list(kcd.values())))

    def test_bool_timestamps_are_rejected_on_load_and_save(self):
        # При now=0.5 значение True (== 1) было бы «активной» меткой, если бы
        # bool не исключался явно. Поэтому здесь проверяется именно тип.
        now = 0.5
        payload = {
            "version": 1,
            "pcd": {"t|m_true": {"expires_at": True}, "t|m_false": {"expires_at": False},
                    "t|m_num": {"expires_at": 5}},
            "kcd": {"tag_true": {"expires_at": True}, "tag_num": {"expires_at": 5}},
        }
        Path(self.state_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.state_path).write_text(json.dumps(payload), encoding="utf-8")
        pcd, kcd = gd.read_pause_state(self.state_path, now=now)
        self.assertEqual(pcd, {("t", "m_num"): 5.0})
        self.assertEqual(kcd, {"tag_num": 5.0})
        self.assertNotIn(("t", "m_true"), pcd)
        self.assertNotIn("tag_true", kcd)

        # на запись bool тоже не попадает
        self.assertTrue(gd.write_pause_state(self.state_path, {("t", "m_w"): True},
                                             {"tag_w": True, "tag_ok": 9.0}, now=now))
        pcd, kcd = gd.read_pause_state(self.state_path, now=now)
        self.assertNotIn(("t", "m_w"), pcd)
        self.assertNotIn("tag_w", kcd)
        # слияние с уже записанным файлом: прежняя запись сохраняется, bool — нет
        self.assertEqual(kcd, {"tag_num": 5.0, "tag_ok": 9.0})

    def test_broken_or_missing_file_is_ignored_without_stopping(self):
        self.assertEqual(gd.read_pause_state(self.state_path, now=NOW), ({}, {}))
        Path(self.state_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.state_path).write_text("{not json", encoding="utf-8")
        self.assertEqual(gd.read_pause_state(self.state_path, now=NOW), ({}, {}))
        Path(self.state_path).write_text("[1, 2, 3]", encoding="utf-8")
        self.assertEqual(gd.read_pause_state(self.state_path, now=NOW), ({}, {}))

        # генерация при битом файле состояния не останавливается
        result = self._generate([_cell(SECRET_A, "m")], _FakeApi({}))
        self.assertEqual(result["text"], "ok")

    def test_write_failure_does_not_raise_and_leaves_no_temp_files(self):
        blocked = Path(self.tmp.name) / "blocker"
        blocked.write_text("file, not directory", encoding="utf-8")
        self.assertFalse(gd.write_pause_state(str(blocked / "state.json"), {}, {"t": NOW + 5}, now=NOW))

        target = os.path.join(self.tmp.name, "ok.json")
        with patch.object(gd.os, "replace", side_effect=OSError("boom")):
            self.assertFalse(gd.write_pause_state(target, {}, {"t": NOW + 5}, now=NOW))
        leftovers = [p for p in Path(self.tmp.name).iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_atomic_write_produces_readable_file(self):
        self.assertTrue(gd.write_pause_state(self.state_path, {("t", "m"): NOW + 5},
                                             {"t": NOW + 9}, now=NOW))
        pcd, kcd = gd.read_pause_state(self.state_path, now=NOW)
        self.assertEqual(pcd, {("t", "m"): NOW + 5})
        self.assertEqual(kcd, {"t": NOW + 9})
        names = [p.name for p in Path(self.state_path).parent.iterdir()]
        self.assertEqual(names, [Path(self.state_path).name])


if __name__ == "__main__":
    unittest.main()

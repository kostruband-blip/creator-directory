"""ТЗ4: изолированная фикстура целостности (source-materials, raw-http, доказательство). Сети нет."""
import hashlib, json
from pathlib import Path

RUN = "20261229-100000-abc"
URL = "https://example.com/card-a"
TEXT = ("Карточка А является тестовым элементом каталога. " * 40).strip()
BODY = ("<html><body><p>" + TEXT + "</p></body></html>").encode("utf-8")
QUOTE = "Карточка А является тестовым элементом каталога."

def build(run_dir: Path, body: bytes = BODY):
    run_dir.mkdir(parents=True, exist_ok=True)
    raw = run_dir / "raw-http"; raw.mkdir(exist_ok=True)
    (raw / "bodies").mkdir(exist_ok=True)
    (raw / "bodies" / "b1.html").write_bytes(body)
    sha = hashlib.sha256(BODY).hexdigest()   # хэш ЭТАЛОННОГО тела: при подмене файла не совпадёт
    rec = {"run_id": RUN, "request_id": "req-1", "attempt_id": "att-1", "requested_url": URL,
           "final_url": URL, "url": URL, "target_http_status": 200, "proxy_http_status": 200,
           "via": "direct", "headers": {}, "outcome": "ok", "body_file": "bodies/b1.html",
           "body_representation": "response_bytes", "sha256": sha, "bytes": len(BODY),
           "charset": "utf-8", "content_type": "text/html", "usable": True}
    (raw / "index.jsonl").write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
    mat = {"material_id": "m1", "request_id": "req-1", "url": URL, "requested_url": URL, "final_url": URL,
           "run_id": RUN, "text": TEXT[:12000], "raw_http": {"attempt_id": "att-1"}, "usable": True}
    (run_dir / "source-materials.json").write_text(json.dumps([mat], ensure_ascii=False), encoding="utf-8")
    bundle = {"schema_version": 1,
              "sources": [{"id": "s1", "url": URL}],
              "evidence": [{"id": "e1", "sourceId": "s1", "excerpt": QUOTE}],
              "claims": [{"id": "c1", "statement": "Тест.", "evidenceIds": ["e1"]}]}
    (run_dir / "evidence-store-bundle.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    return bundle

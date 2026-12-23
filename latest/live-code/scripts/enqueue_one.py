from scripts.paths_cfg import mc_data, mc_root
import hashlib, json, os, pathlib, re
from datetime import datetime, timezone
from scripts.pipeline_guards import probe_candidate_url

qp = mc_data() / "discovery" / "queue.json"
raw = json.loads(qp.read_text(encoding="utf-8"))
xs = raw if isinstance(raw, list) else (raw.get("items") or raw.get("queue") or raw.get("candidates") or [])

name = os.environ["MC_NEW_NAME"].strip()
slug = re.sub(r"[^a-z0-9-]+", "-", os.environ["MC_NEW_SLUG"].strip().lower()).strip("-")
url = os.environ["MC_NEW_URL"].strip()

for x in xs:
    if (x.get("slug") or "").lower() == slug or (x.get("name") or "").strip().lower() == name.lower() or (x.get("url") or "").strip().lower() == url.lower():
        raise SystemExit(f"ALREADY EXISTS: {x.get('name') or x.get('candidate_id')} [{x.get('status')}]")

ok, reason = probe_candidate_url(url)
if not ok and reason != "http_403":
    raise SystemExit(f"REJECTED_URL: {url} ({reason})")

cid = hashlib.sha1(f"{slug}|{url}".encode("utf-8")).hexdigest()[:20]
xs.append({
    "candidate_id": cid,
    "slug": slug,
    "name": name,
    "url": url,
    "status": "queued",
    "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "discovered_data": {"source_record": {"id": slug, "slug": slug, "name": name, "url": url}},
})
qp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
print("QUEUED:", name, slug, cid, f"probe={reason}")

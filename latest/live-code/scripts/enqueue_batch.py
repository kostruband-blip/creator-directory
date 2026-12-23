from scripts.paths_cfg import mc_data, mc_root
import hashlib, json, os, pathlib, re
from datetime import datetime, timezone
from research.gemini_dispatcher import generate_content
from scripts.pipeline_guards import parse_json_resilient, probe_candidate_url

qp = mc_data() / "discovery" / "queue.json"
raw = json.loads(qp.read_text(encoding="utf-8"))
xs = raw if isinstance(raw, list) else (raw.get("items") or raw.get("queue") or raw.get("candidates") or [])
existing = {(x.get("slug") or "").lower() for x in xs} | {(x.get("name") or "").strip().lower() for x in xs}
n = int(os.environ["MC_COUNT"])
_lt_path = mc_data() / "discovery" / "legacy-targets.json"
_lt_pick = []
if _lt_path.exists():
    _lt_raw = json.loads(_lt_path.read_text(encoding="utf-8"))
    _lt_pick = [m for m in (_lt_raw.get("missing") or []) if m.get("slug") not in existing and str(m.get("name") or "").strip().lower() not in existing][:max(n * 3, n + 4)]
if _lt_pick:
    prompt = (
        f"Provide the official homepage URL for these exact tools: {json.dumps(_lt_pick, ensure_ascii=False)}. "
        'Keep each exact name and slug. Return JSON array only: [{"name":"...","slug":"lowercase-hyphen","url":"https://..."}]'
    )
else:
    prompt = (
        f"Suggest {max(n * 3, n + 4)} real, distinct tools for: {os.environ['MC_TOPIC']}. "
        f"Exclude all of these: {sorted(existing)}. "
        'Return JSON array only: [{"name":"...","slug":"lowercase-hyphen","url":"https://..."}]'
    )
res = generate_content(prompt, temperature=0.3, max_output_tokens=2048, system_instruction="Return valid JSON array only.")
parsed = parse_json_resilient(res["text"])
if isinstance(parsed, dict):
    parsed = parsed.get("items") or parsed.get("tools") or [parsed]

added = 0
for it in parsed:
    if not isinstance(it, dict):
        continue
    name = str(it.get("name", "")).strip()
    slug = re.sub(r"[^a-z0-9-]+", "-", str(it.get("slug", "")).strip().lower()).strip("-")
    url = str(it.get("url", "")).strip()
    if not (name and slug and url.startswith("http")) or slug in existing or name.lower() in existing:
        continue
    ok, reason = probe_candidate_url(url)
    if not ok and reason != "http_403":
        print("SKIP_URL:", slug, url, reason)
        continue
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
    existing.update({slug, name.lower()})
    added += 1
    if added >= n:
        break
if _lt_path.exists() and added:
    _lt_cur = json.loads(_lt_path.read_text(encoding="utf-8"))
    _att = _lt_cur.setdefault("attempted", [])
    _queued_now = {(x.get("slug") or "").lower() for x in xs}
    _keep = []
    for _m in _lt_cur.get("missing") or []:
        if (_m.get("slug") or "").lower() in _queued_now:
            if _m not in _att:
                _att.append(_m)
        else:
            _keep.append(_m)
    _lt_cur["missing"] = _keep
    _lt_path.write_text(json.dumps(_lt_cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
qp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
print("BATCH QUEUED:", added)

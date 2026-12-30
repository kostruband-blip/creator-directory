"""Fail-closed validation for saved source-materials; never upgrades old archives.

A saved usable flag or URL is not provenance. Recover metadata only from a
unique current-run raw index record whose full hash and actual body verify.
Historical data is read, never rewritten by this module.
"""
import hashlib
import json
import re
from pathlib import Path


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _key(url):
    from research.research_engine import canonicalize_url
    try:
        return canonicalize_url(url)
    except (ValueError, TypeError):
        return None


def load_run_materials(run_dir):
    from research.automatic_pipeline import TextExtractor
    from research.content_validator import classify_page_cached
    root = Path(run_dir).resolve()
    path = root / "source-materials.json"
    try:
        materials = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], [{"reason": "source_materials_missing_or_invalid"}]
    if not isinstance(materials, list):
        return [], [{"reason": "source_materials_not_list"}]
    # Два штатных пути индекса: <run_dir>/raw-http/index.jsonl (или manifest-алиас)
    # и <MC_DATA>/raw-http/<YYYY-MM-DD>/index.jsonl. Каждая запись помнит каталог
    # своего индекса: тело обязано лежать внутри него.
    index_sources = []
    run_index = root / "raw-http/index.jsonl"
    if not run_index.exists():
        run_index = root / "raw-http/raw-http-manifest.jsonl"
    if run_index.exists():
        index_sources.append((run_index, root / "raw-http"))
    try:
        from scripts.paths_cfg import mc_data
        daily_root = mc_data() / "raw-http"
        if daily_root.is_dir():
            for day_index in sorted(daily_root.glob("*/index.jsonl")):
                index_sources.append((day_index, day_index.parent))
    except (OSError, ImportError):
        pass
    records = []
    try:
        for index_path, base in index_sources:
            for line in index_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                if not isinstance(rec, dict):
                    return [], [{"reason": "raw_index_invalid_record"}]
                records.append((rec, base))
    except (OSError, ValueError):
        return [], [{"reason": "raw_index_missing_or_invalid"}]
    try:
        excluded = json.loads((root/"rejected-source-materials.json").read_text())
    except FileNotFoundError:
        excluded = []
    except (OSError,ValueError):
        return [], [{"reason":"rejected_materials_invalid"}]
    if not isinstance(excluded,list):
        return [], [{"reason":"rejected_materials_invalid"}]
    excluded_ids = {m.get("material_id") for m in excluded if isinstance(m,dict) and m.get("material_id")}
    excluded_requests = {m.get("request_id") for m in excluded if isinstance(m,dict) and m.get("request_id")}
    valid, rejected = [], []
    for material in materials:
        reason = None
        record = None
        if not isinstance(material, dict):
            rejected.append({"reason": "invalid_material"})
            continue
        if (material.get("material_id") in excluded_ids or material.get("request_id") in excluded_requests):
            rejected.append({"reason":"material_previously_excluded","material_id":material.get("material_id")})
            continue
        ref = material.get("raw_http") or {}
        if not isinstance(ref,dict):
            rejected.append({"reason":"invalid_raw_reference"})
            continue
        matches = [(r, b) for r, b in records if r.get("run_id") == root.name
                   and _key(r.get("requested_url")) is not None
                   and _key(r.get("requested_url")) == _key(material.get("requested_url") or material.get("url"))
                   and (not ref.get("attempt_id") or ref["attempt_id"] == r.get("attempt_id"))
                   and (not material.get("request_id") or material["request_id"] == r.get("request_id"))]
        # Identical append-only records from an idempotent retry are not versions.
        unique = {json.dumps(r, sort_keys=True): (r, b) for r, b in matches}
        if len(unique) != 1:
            reason = "raw_origin_missing_or_ambiguous"
        else:
            record, record_base = next(iter(unique.values()))
            try:
                body_path = Path(record.get("body_file", ""))
                if not body_path.is_absolute():
                    body_path = record_base / body_path
                body_path = body_path.resolve()
                if not body_path.is_relative_to(record_base.resolve()):
                    raise ValueError("body_outside_run")
                body = body_path.read_bytes()
                if (not re.fullmatch(r"[0-9a-f]{64}", str(record.get("sha256") or ""))
                        or record["sha256"] != _sha(body) or record.get("bytes") != len(body)):
                    raise ValueError("body_integrity_failed")
                if not all(k in record for k in ("run_id","request_id","target_http_status","proxy_http_status","via","headers")):
                    raise ValueError("http_provenance_fields_missing")
                if record.get("outcome") in {"http_error","connection_error","response_rejected","fetch_failed"}:
                    raise ValueError("attempt_not_successful_material")
                if record.get("body_truncated"):
                    raise ValueError("body_truncated")
                if record.get("usable") is False:
                    raise ValueError("raw_record_explicitly_unusable")
                if record.get("body_representation") != "response_bytes":
                    raise ValueError("historical_response_bytes_unverified")
                if material.get("run_id") not in (None, root.name):
                    raise ValueError("cross_run_material")
                if not record.get("request_id") or not record.get("final_url"):
                    raise ValueError("source_provenance_missing")
                text = body.decode(record.get("charset") or "utf-8", errors="replace")
                page = {**record, "raw_text": text, "text": re.sub(r"\s+", " ", text).strip()}
                if record.get("via") == "direct" and not str(record.get("content_type") or "").startswith("text/plain"):
                    parser = TextExtractor()
                    parser.feed(text)
                    page["html"] = text
                    page["text"] = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()[:12000]
                elif record.get("via") == "direct":
                    page["text"] = page["text"][:12000]
                if page["text"] != material.get("text"):
                    raise ValueError("material_text_does_not_match_archived_body")
                check = classify_page_cached(page, root)
                if not check["usable"]:
                    raise ValueError(check["reason"])
                if material.get("usable") is False:
                    raise ValueError("material_explicitly_unusable")
                for key,value in (("body_sha256",record["sha256"]),("final_url",record["final_url"]),
                                  ("target_http_status",record.get("target_http_status")),
                                  ("proxy_http_status",record.get("proxy_http_status"))):
                    if key in material and material[key] != value:
                        raise ValueError("material_metadata_mismatch:"+key)
                valid.append({**material, **check, "request_id": record["request_id"],
                              "body_sha256":record["sha256"],"raw_http":record,
                              "run_id": root.name, "final_url": record["final_url"]})
            except (OSError, ValueError, TypeError, LookupError) as error:
                reason = str(error) if isinstance(error, ValueError) else type(error).__name__
        if reason:
            rejected.append({"material_id": material.get("material_id"),
                             "request_id": material.get("request_id"),
                             "url": material.get("url"), "reason": reason, "usable": False})
    groups = {}
    for material in valid:
        groups.setdefault(_key(material.get("final_url")), []).append(material)
    conflicts = {key for key, versions in groups.items()
                 if len({_sha(m["text"].encode()) for m in versions}) > 1}
    for material in valid:
        if _key(material.get("final_url")) in conflicts:
            rejected.append({"material_id": material.get("material_id"), "usable": False,
                             "reason": "conflicting_canonical_url_versions"})
    return [m for m in valid if _key(m.get("final_url")) not in conflicts], rejected


def trusted_claim_ids(bundle, run_dir, loaded=None):
    """Claims may only reuse quotations from verified current-run bodies.

    loaded — необязательный готовый результат load_run_materials(run_dir)
    (materials, diagnostics); передаётся, чтобы не проверять SHA-256 повторно.
    """
    materials, diagnostics = loaded if loaded is not None else load_run_materials(run_dir)
    pages = {}
    for material in materials:
        for url in (material.get("url"),material.get("requested_url"),material.get("final_url")):
            if _key(url): pages.setdefault(_key(url),[]).append(material)
    sources = {s["id"]: _key(s.get("url")) for s in bundle.get("sources", [])}
    evidence = {e["id"]: e for e in bundle.get("evidence", [])}
    trusted = set()
    fold = lambda text: re.sub(r"\s+", " ", str(text)).strip()

    def verified_fragment(fragment,material):
        # New bundles bind every fragment to an exact run/request/body version.
        for key in ("request_id","run_id","material_id","body_sha256"):
            if fragment.get(key) is not None and fragment[key] != material.get(key):
                return False
        quote = fold(fragment.get("normalized_quote") or fragment.get("quote") or "")
        return bool(quote) and quote in fold(material["text"])

    def verified_evidence(row,claim):
        candidates = pages.get(sources.get(row.get("sourceId")),[])
        unique = {(m.get("request_id"),m.get("body_sha256")):m for m in candidates}
        if len(unique) != 1:
            return False
        material = next(iter(unique.values()))
        excerpt = fold(row.get("excerpt") or "")
        if not excerpt or excerpt not in fold(material["text"]):
            return False
        fragments = row.get("material_fragments") or []
        if fragments:
            return all(verified_fragment(f,material) for f in fragments)
        spans = [f for f in claim.get("evidence_spans",[])
                 if _key(f.get("source_url"))==sources.get(row.get("sourceId"))
                 and fold(f.get("normalized_quote") or f.get("quote") or "")==excerpt]
        return all(verified_fragment(f,material) for f in spans)

    for claim in bundle.get("claims", []):
        ids = claim.get("evidenceIds") or []
        if ids and all(eid in evidence and verified_evidence(evidence[eid],claim) for eid in ids):
            trusted.add(claim["id"])
    return trusted, diagnostics


if __name__ == "__main__":
    import sys
    run = Path(sys.argv[1])
    bundle = json.loads((run / "evidence-store-bundle.json").read_text())
    trusted, diagnostics = trusted_claim_ids(bundle, run)
    print(json.dumps({"trusted_claim_ids": sorted(trusted), "diagnostics": diagnostics}))

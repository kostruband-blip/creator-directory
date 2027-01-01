from __future__ import annotations
from datetime import date, datetime
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ALLOWED_SOURCE_TYPES = {"official", "docs", "pricing", "independent", "community"}
ALLOWED_CATEGORIES = {"capability", "pricing", "limit", "audience", "alternative", "caveat"}
ALLOWED_ITEM_KINDS = {"ai_service", "tool", "automation_platform"}
DEFAULT_TARGET_KIND = "ai_service"
REQUIRED_SECTIONS = ("capability",)  # pricing/limit/caveat/alternative необязательны (см. src/lib гейты)
TRACKING_EXACT = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref_src", "igshid"}
ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,79}$")
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,3})?(Z|[+-]\d{2}:\d{2})$")


def _require_str(val: Any, name: str, min_len: int = 1) -> str:
    if not isinstance(val, str):
        raise ValueError(f"{name} must be a string")
    stripped = val.strip()
    if len(stripped) < min_len:
        raise ValueError(f"{name} must have length >= {min_len}")
    return stripped


def _require_id(val: Any, name: str) -> str:
    s = _require_str(val, name, 2)
    if not ID_RE.match(s):
        raise ValueError(f"{name} has invalid identifier format: {s}")
    return s


def _is_calendar_date(val: Any) -> bool:
    if not isinstance(val, str):
        return False
    m = DATE_RE.match(val)
    if not m:
        return False
    try:
        date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return True
    except ValueError:
        return False


def _is_iso_timestamp(val: Any) -> bool:
    if not isinstance(val, str):
        return False
    m = ISO_RE.match(val)
    if not m or not _is_calendar_date(f"{m.group(1)}-{m.group(2)}-{m.group(3)}"):
        return False
    if int(m.group(4)) > 23 or int(m.group(5)) > 59 or int(m.group(6)) > 59:
        return False
    try:
        datetime.fromisoformat(val[:-1] + "+00:00" if val.endswith("Z") else val)
        return True
    except ValueError:
        return False


def _is_tracking_param(key: str) -> bool:
    low = key.lower()
    return low.startswith("utm_") or low in TRACKING_EXACT


def _validate_ascii_hostname(ascii_host: str) -> None:
    if not ascii_host or len(ascii_host) > 253:
        raise ValueError(f"Invalid hostname length: {ascii_host}")
    if any(ch.isspace() or ord(ch) <= 32 or ord(ch) >= 127 for ch in ascii_host):
        raise ValueError(f"Invalid characters in hostname: {ascii_host}")
    labels = ascii_host.split(".")
    if labels[-1].isdigit():
        raise ValueError(f"Numeric TLD or malformed IPv4-like hostname rejected: {ascii_host}")
    if len(labels) == 4 and all(lbl.isdigit() for lbl in labels):
        raise ValueError(f"Invalid IPv4-like hostname rejected: {ascii_host}")
    for label in labels:
        if not label or len(label) > 63:
            raise ValueError(f"Empty or overlong DNS label in hostname: {ascii_host}")
        if label.startswith("-") or label.endswith("-"):
            raise ValueError(f"Invalid hyphen position in DNS label: {ascii_host}")
        if not all(c.isalnum() or c == "-" for c in label):
            raise ValueError(f"Unsupported character in DNS label: {ascii_host}")

def canonicalize_url(raw_url: Any) -> str:
    text = _require_str(raw_url, "url", 8)
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or parts.hostname is None or not parts.hostname:
        raise ValueError(f"Invalid http(s) URL: {raw_url}")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError("URLs containing userinfo are rejected")
    if parts.netloc.endswith(":"):
        raise ValueError(f"Empty port in URL is rejected: {raw_url}")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"Invalid port in URL: {raw_url}") from exc
    if port is not None and (port < 1 or port > 65535):
        raise ValueError(f"Port out of range: {port}")
    raw_host = parts.hostname.lower()
    if any(ch.isspace() or ord(ch) < 32 for ch in raw_host):
        raise ValueError(f"Invalid control/whitespace character in hostname: {raw_url}")
    is_ip = False
    try:
        ip_obj = ipaddress.ip_address(raw_host)
        ascii_host = str(ip_obj)
        is_ip = True
    except ValueError:
        pass
    if not is_ip:
        if raw_host.startswith(".") or raw_host.endswith(".") or ".." in raw_host:
            raise ValueError(f"Trailing, leading, or empty DNS label rejected: {raw_url}")
        try:
            ascii_host = raw_host.encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise ValueError(f"Invalid IDN hostname: {raw_url}") from exc
        _validate_ascii_hostname(ascii_host)
    netloc = f"[{ascii_host}]" if ":" in ascii_host else ascii_host
    if port is not None and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{netloc}:{port}"
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _is_tracking_param(k)]
    kept.sort(key=lambda pair: pair[0])
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((scheme, netloc, path, urlencode(kept, doseq=True), ""))

def _stable_id(prefix: str, seed: str) -> str:
    return f"{prefix}-{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:12]}"

def build_dossier(
    *,
    item_id: Any,
    item_name: Any,
    item_kind: Any,
    raw_sources: Any,
    candidate_claims: Any,
    fetched_at: Any,
    review_after: Any,
    ai_quota: Any = 0,
    ai_requested: Any = False,
) -> dict[str, Any]:
    cid = _require_id(item_id, "item_id")
    cname = _require_str(item_name, "item_name", 2)
    ckind = _require_str(item_kind, "item_kind", 2)
    if ckind not in ALLOWED_ITEM_KINDS:
        raise ValueError(f"Stage 4 v1 is scoped to '{DEFAULT_TARGET_KIND}' (allowed: {sorted(ALLOWED_ITEM_KINDS)})")
    if not _is_iso_timestamp(fetched_at):
        raise ValueError("fetched_at must be a valid ISO timestamp")
    if not _is_calendar_date(review_after):
        raise ValueError("review_after must be a valid YYYY-MM-DD calendar date")
    if not isinstance(raw_sources, list):
        raise ValueError("raw_sources must be a list")
    if not isinstance(candidate_claims, list):
        raise ValueError("candidate_claims must be a list")
    if isinstance(ai_quota, bool) or not isinstance(ai_quota, int) or ai_quota < 0:
        raise ValueError("ai_quota must be a non-negative integer")
    if not isinstance(ai_requested, bool):
        raise ValueError("ai_requested must be a boolean")
    if ai_requested and ai_quota <= 0:
        raise RuntimeError("Free AI quota exhausted (quota=0); stopping without paid fallback")

    sources_by_url: dict[str, dict[str, Any]] = {}
    source_conflicts: list[dict[str, Any]] = []
    conflicted_source_ids: set[str] = set()
    evidence_by_key: dict[str, dict[str, Any]] = {}
    gaps: list[str] = []
    for idx, entry in enumerate(raw_sources):
        if not isinstance(entry, dict):
            raise ValueError(f"raw_sources[{idx}] must be a dict")
        canon_url = canonicalize_url(entry.get("url"))
        src_type = _require_str(entry.get("type"), f"raw_sources[{idx}].type", 2)
        if src_type not in ALLOWED_SOURCE_TYPES:
            raise ValueError(f"Unsupported source type: {src_type}")
        publisher = _require_str(entry.get("publisher"), f"raw_sources[{idx}].publisher", 2)
        context = _require_str(entry.get("context"), f"raw_sources[{idx}].context", 5)
        published_at = entry.get("publishedAt")
        if published_at is not None and not (_is_calendar_date(published_at) or _is_iso_timestamp(published_at)):
            raise ValueError(f"raw_sources[{idx}].publishedAt must be null, YYYY-MM-DD, or ISO timestamp")
        snippets = entry.get("snippets")
        if not isinstance(snippets, list):
            raise ValueError(f"raw_sources[{idx}].snippets must be a list")
        candidate_src = {
            "id": _stable_id("src", canon_url), "url": canon_url,
            "publisher": publisher, "type": src_type, "publishedAt": published_at,
            "fetchedAt": fetched_at, "checkedAt": fetched_at, "context": context,
        }
        if canon_url not in sources_by_url:
            sources_by_url[canon_url] = candidate_src
        else:
            existing = sources_by_url[canon_url]
            diff_fields = [f for f in ("publisher", "type", "publishedAt", "context") if existing[f] != candidate_src[f]]
            if diff_fields:
                conflicted_source_ids.add(existing["id"])
                source_conflicts.append({
                    "sourceId": existing["id"], "url": canon_url,
                    "fields": diff_fields, "variants": [existing, candidate_src],
                    "resolution": "unresolved",
                })
        source_id = sources_by_url[canon_url]["id"]
        for s_idx, snippet in enumerate(snippets):
            if not isinstance(snippet, dict):
                raise ValueError(f"raw_sources[{idx}].snippets[{s_idx}] must be a dict")
            excerpt = _require_str(snippet.get("excerpt"), f"snippets[{s_idx}].excerpt", 10)
            locator = _require_str(snippet.get("locator"), f"snippets[{s_idx}].locator", 1)
            ev_key = f"{source_id}|{locator}|{excerpt}"
            if ev_key not in evidence_by_key:
                evidence_by_key[ev_key] = {
                    "id": _stable_id("ev", ev_key), "sourceId": source_id,
                    "excerpt": excerpt, "locator": locator, "capturedAt": fetched_at,
                }
    valid_ev_ids = {ev["id"] for ev in evidence_by_key.values()}
    claims: list[dict[str, Any]] = []
    seen_claim_keys: set[str] = set()
    linked_categories: set[str] = set()
    for c_idx, raw_claim in enumerate(candidate_claims):
        if not isinstance(raw_claim, dict):
            raise ValueError(f"candidate_claims[{c_idx}] must be a dict")
        category = _require_str(raw_claim.get("category"), f"candidate_claims[{c_idx}].category", 2)
        if category not in ALLOWED_CATEGORIES:
            raise ValueError(f"Unsupported claim category: {category}")
        statement = _require_str(raw_claim.get("statement"), f"candidate_claims[{c_idx}].statement", 1)
        raw_ev_ids = raw_claim.get("evidenceIds")
        if not isinstance(raw_ev_ids, list):
            raise ValueError(f"candidate_claims[{c_idx}].evidenceIds must be a list")
        ev_ids: list[str] = []
        seen_ev: set[str] = set()
        for eid in raw_ev_ids:
            checked = _require_id(eid, f"candidate_claims[{c_idx}].evidenceIds[]")
            if checked in seen_ev:
                raise ValueError(f"Duplicate evidenceId '{checked}' in candidate claim '{statement}'")
            if checked not in valid_ev_ids:
                raise ValueError(f"Unknown evidenceId '{checked}' in candidate claim '{statement}'")
            seen_ev.add(checked)
            ev_ids.append(checked)
        volatile_val = raw_claim.get("volatile", category in {"pricing", "limit"})
        if not isinstance(volatile_val, bool):
            raise ValueError(f"candidate_claims[{c_idx}].volatile must be a boolean")
        evidence_class = raw_claim.get("evidenceClass")
        if evidence_class is not None and evidence_class not in {"fact", "experience", "inference"}:
            raise ValueError(f"candidate_claims[{c_idx}].evidenceClass invalid: {evidence_class!r}")
        claim_key = f"{cid}|{category}|{statement.lower()}"
        if claim_key in seen_claim_keys:
            continue
        seen_claim_keys.add(claim_key)
        claim = {
            "id": _stable_id("clm", claim_key), "itemId": cid, "category": category,
            "statement": statement, "volatile": volatile_val,
            "reviewAfter": review_after if volatile_val else None,
            "status": "pending", "evidenceIds": ev_ids, "contradictingEvidenceIds": [],
        }
        if evidence_class is not None:
            claim["evidenceClass"] = evidence_class
        claims.append(claim)
        if ev_ids:
            linked_categories.add(category)
        else:
            gaps.append(f"Candidate claim lacks linked Evidence: {statement}")
    for section in REQUIRED_SECTIONS:
        if section not in linked_categories:
            gaps.append(f"Missing sourced coverage for section: {section}")
    return {
        "schemaVersion": "stage4-dossier-v1", "publishable": False,
        "item": {"id": cid, "name": cname, "kind": ckind},
        "sources": list(sources_by_url.values()), "sourceConflicts": source_conflicts,
        "conflictedSourceIds": sorted(conflicted_source_ids), "evidence": list(evidence_by_key.values()),
        "candidateClaims": claims,
        "evidenceCoverage": {"evidenceCount": len(evidence_by_key), "linkedCategories": sorted(linked_categories), "missingSections": [s for s in REQUIRED_SECTIONS if s not in linked_categories]},
        "claimVerification": {"allPending": True, "verifiedCount": 0, "note": "Research Engine collects pending candidates only; Fact Checker verifies Claims."},
        "gaps": gaps, "aiUsed": False,
    }

def export_store_bundle(dossier: Any) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(dossier, dict):
        raise ValueError("Dossier payload must be a dict")
    required_keys = ("schemaVersion", "publishable", "item", "sources", "sourceConflicts", "evidence", "candidateClaims")
    for req in required_keys:
        if req not in dossier:
            raise ValueError(f"Dossier missing required field: {req}")
    if dossier["schemaVersion"] != "stage4-dossier-v1":
        raise ValueError("Unsupported dossier schemaVersion for Stage 2/3 adapter")
    if dossier["publishable"] is not False:
        raise ValueError("Research dossier publishable must be strictly False")
    item = dossier["item"]
    if not isinstance(item, dict):
        raise ValueError("Dossier item must be a dict")
    item_id = _require_id(item.get("id"), "item.id")
    _require_str(item.get("name"), "item.name", 2)
    item_kind = _require_str(item.get("kind"), "item.kind", 2)
    if item_kind not in ALLOWED_ITEM_KINDS:
        raise ValueError(f"Dossier item.kind must be '{DEFAULT_TARGET_KIND}'")
    conflicts = dossier["sourceConflicts"]
    if not isinstance(conflicts, list):
        raise ValueError("Dossier sourceConflicts must be a list")
    if len(conflicts) > 0:
        raise ValueError("Cannot export dossier with unresolved source metadata conflicts")
    sources = dossier["sources"]
    evidence = dossier["evidence"]
    claims = dossier["candidateClaims"]
    if not isinstance(sources, list) or not isinstance(evidence, list) or not isinstance(claims, list):
        raise ValueError("Dossier sources, evidence, and candidateClaims must be lists")

    source_ids: set[str] = set()
    source_urls: set[str] = set()
    for idx, src in enumerate(sources):
        if not isinstance(src, dict):
            raise ValueError(f"sources[{idx}] must be a dict")
        sid = _require_id(src.get("id"), f"sources[{idx}].id")
        if sid in source_ids:
            raise ValueError(f"Duplicate Source id: {sid}")
        canon_url = canonicalize_url(src.get("url"))
        if canon_url in source_urls:
            raise ValueError(f"Duplicate canonical Source URL: {canon_url}")
        source_ids.add(sid)
        source_urls.add(canon_url)

    evidence_ids: set[str] = set()
    for idx, ev in enumerate(evidence):
        if not isinstance(ev, dict):
            raise ValueError(f"evidence[{idx}] must be a dict")
        eid = _require_id(ev.get("id"), f"evidence[{idx}].id")
        if eid in evidence_ids:
            raise ValueError(f"Duplicate Evidence id: {eid}")
        ref_sid = _require_id(ev.get("sourceId"), f"evidence[{idx}].sourceId")
        if ref_sid not in source_ids:
            raise ValueError(f"Evidence {eid} references unknown Source id: {ref_sid}")
        evidence_ids.add(eid)

    claim_ids: set[str] = set()
    for idx, clm in enumerate(claims):
        if not isinstance(clm, dict):
            raise ValueError(f"candidateClaims[{idx}] must be a dict")
        cid = _require_id(clm.get("id"), f"candidateClaims[{idx}].id")
        if cid in claim_ids:
            raise ValueError(f"Duplicate Claim id: {cid}")
        clm_item_id = _require_id(clm.get("itemId"), f"candidateClaims[{idx}].itemId")
        if clm_item_id != item_id:
            raise ValueError(f"Claim {cid} itemId '{clm_item_id}' does not match item.id '{item_id}'")
        if clm.get("status") != "pending":
            raise ValueError(f"Claim {cid} must have status 'pending'")
        ev_refs = clm.get("evidenceIds")
        if not isinstance(ev_refs, list):
            raise ValueError(f"Claim {cid} evidenceIds must be a list")
        seen_ev: set[str] = set()
        for ref_eid in ev_refs:
            checked_eid = _require_id(ref_eid, f"candidateClaims[{idx}].evidenceIds[]")
            if checked_eid in seen_ev:
                raise ValueError(f"Duplicate evidenceId {checked_eid} in Claim {cid}")
            if checked_eid not in evidence_ids:
                raise ValueError(f"Claim {cid} references unknown Evidence id: {checked_eid}")
            seen_ev.add(checked_eid)
        claim_ids.add(cid)

    return {"sources": list(sources), "evidence": list(evidence), "claims": list(claims)}

def write_dossier(path: Path, dossier: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()}.{secrets.token_hex(6)}"
    tmp = path.parent / f".{path.name}.{token}.tmp"
    fd: int | None = None
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        payload = (json.dumps(dossier, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(tmp), str(path))
    except Exception:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise

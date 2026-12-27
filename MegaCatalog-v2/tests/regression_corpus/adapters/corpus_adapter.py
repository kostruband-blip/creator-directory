"""Adapters for MegaCatalog Regression Data Corpus V1.

Transforms immutable raw corpus files into the working directory layout
consumed by production components (semantic_verifier.verify_run_dir,
claim-gate, editorial-lint, fact-checker). Raw files are NEVER modified:
adapters only read raw/ and build a fresh working copy in a temp dir.

Enrichment follows the production logic from research/research_engine.py:
build_source_record(url, full_text) computes content_hash / source_version_id
from the FULL TEXT of each source (fetched text stored in source-materials.json).
This is exactly what the production dossier build does; the archived legacy
bundles lack those fields, so the adapter recomputes them for the working copy
using the production algorithm (sha256 of normalized text).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

CORPUS_ROOT = Path(__file__).resolve().parent.parent
RAW_ROOT = CORPUS_ROOT / "raw" / "kids-6"

# Production constants (research/research_engine.py) — copied to stay
# deterministic and independent of runtime imports.
_CONTENT_HASH_VERSION = "v1"


def _normalize_text(text: str) -> str:
    """Production _normalize_text: collapse whitespace, lowercase."""
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _content_sha256(text: str) -> str:
    """Production _content_sha256."""
    return "sha256:" + _CONTENT_HASH_VERSION + ":" + hashlib.sha256(
        _normalize_text(text).encode("utf-8")
    ).hexdigest()


def _stable_id(prefix: str, seed: str) -> str:
    return f"{prefix}-{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:12]}"


def build_source_record(url: str, full_text) -> dict:
    """Production build_source_record — content_hash from full text."""
    if not full_text:
        return {
            "content_hash": None,
            "content_hash_status": "unknown",
            "content_hash_version": _CONTENT_HASH_VERSION,
            "source_version_id": None,
        }
    return {
        "content_hash": _content_sha256(str(full_text)),
        "content_hash_status": "verified",
        "content_hash_version": _CONTENT_HASH_VERSION,
        "source_version_id": f"{_stable_id('src', str(url))}-v"
        + _content_sha256(str(full_text)).split(":")[-1][:12],
    }


def _load(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def list_slugs() -> list[str]:
    """Slugs present in the raw corpus (run dir 20261224-155238Z)."""
    run_dir = RAW_ROOT / "20261224-155238Z"
    return sorted(
        p.name for p in run_dir.iterdir() if p.is_dir() and (p / "gemini-runs").exists()
    )


def run_dir_for_slug(slug: str) -> Path:
    """Path to the raw run directory for a slug (immutable)."""
    runs = sorted((RAW_ROOT / "20261224-155238Z" / slug / "gemini-runs").iterdir())
    if not runs:
        raise KeyError(f"no gemini-runs directory for slug {slug}")
    return runs[0]


def build_working_run_dir(slug: str, dest: Path) -> dict:
    """Build a working copy of one slug's run dir, enriched for production.

    Copies every JSON from the raw run dir into dest/gemini-runs/<ts>/, then
    augments the bundle sources with content_hash / source_version_id
    (from source-materials.json full text via production build_source_record),
    and adds evidence_spans to claims (quote = evidence excerpt) exactly as
    the production quote-check step consumes them.

    Returns a dict describing what was built (counts of enriched records).
    """
    src_run = run_dir_for_slug(slug)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    run_ts = src_run.name
    out_run = dest / "gemini-runs" / run_ts
    if out_run.exists():
        shutil.rmtree(out_run)
    out_run.mkdir(parents=True)

    bundle = _load(src_run / "evidence-store-bundle.json")
    materials = _load(src_run / "source-materials.json")
    assessments = _load(src_run / "semantic-assessments.json")

    # Map URL -> full text from fetched source materials (production: the
    # full_text used by build_dossier/build_source_record).
    text_by_url: dict[str, str] = {}
    for m in materials:
        url = m.get("url")
        if url and isinstance(m.get("text"), str):
            text_by_url[url] = m["text"]

    # Enrich each source record with production content_hash fields and the
    # real fetched full text (source-materials.json) so quote validation can
    # run offline against the actual fetched page text. Raw files stay
    # untouched — this enrichment exists only in the working copy, mirroring
    # what the production dossier build keeps on source records.
    for src in bundle["sources"]:
        url = src.get("url")
        full_text = text_by_url.get(url, "")
        src.update(build_source_record(url or "", full_text))
        if full_text:
            src["full_text"] = full_text

    # Evidence spans: production quote check consumes per-claim spans
    # (claim.evidence_spans) — each span carries quote + source_url.
    ev_by_id = {e["id"]: e for e in bundle["evidence"]}
    src_by_id = {s["id"]: s for s in bundle["sources"]}
    for claim in bundle["claims"]:
        spans = []
        for eid in claim.get("evidenceIds") or []:
            ev = ev_by_id.get(eid)
            if not ev:
                continue
            src_id = ev.get("sourceId")
            src = src_by_id.get(src_id) or {}
            spans.append(
                {
                    "quote": ev.get("excerpt") or "",
                    "source_url": src.get("url") or "",
                    "sourceId": src_id,
                    "evidenceId": eid,
                }
            )
        claim["evidence_spans"] = spans

    # Copy every JSON file from the raw run into the working copy, then
    # re-write the enriched bundle and assessments in place.
    for f in sorted(src_run.glob("*.json")):
        shutil.copy2(f, out_run / f.name)
    _write(out_run / "evidence-store-bundle.json", bundle)

    return {
        "slug": slug,
        "run_id": run_ts,
        "sources": len(bundle["sources"]),
        "evidence": len(bundle["evidence"]),
        "claims": len(bundle["claims"]),
        "assessments": len(assessments.get("assessments") or {}),
        "spans_attached": sum(len(c.get("evidence_spans") or []) for c in bundle["claims"]),
        "working_dir": str(dest),
    }


def _write(path: Path, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def make_temp_working_root() -> Path:
    """Fresh temp root for a full corpus run (all slugs)."""
    root = Path(tempfile.mkdtemp(prefix="mc-corpus-run-"))
    (root / "runs").mkdir(parents=True, exist_ok=True)
    return root

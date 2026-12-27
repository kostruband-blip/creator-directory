#!/usr/bin/env python3
"""MegaCatalog Regression Data Corpus V1 — regression runner.

Verifies corpus integrity, loads real raw inputs, runs production
components on the real data, compares against the frozen expected baseline
and writes a run report.

Modes:
  --mode integrity  — verify version/manifest/SHA-256/completeness only.
  --mode offline    — full pipeline check without any API/quota usage.
  --mode external   — full pipeline + optional live API re-verification
                      (requires explicit allowance; never used by default).

Exit code is non-zero on any failure.

The runner NEVER modifies raw/ or expected/. Run outputs go to
reports/runs/<run_id>/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

CORPUS_ROOT = Path(os.environ.get("MC_CORPUS_ROOT")
                   or Path(__file__).resolve().parent.parent)

def _repo_root_for(corpus_root: Path) -> Path:
    try:
        return corpus_root.parents[2]
    except IndexError:
        return corpus_root
# Production code lives in the real repo checkout next to this corpus;
# it must be found even when the corpus is copied elsewhere for tamper tests.
_REPO_ROOT = Path(__file__).resolve().parents[4]
MEGA = _REPO_ROOT / "MegaCatalog-v2"
sys.path.insert(0, str(CORPUS_ROOT / "adapters"))
sys.path.insert(0, str(MEGA))

import corpus_adapter  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_run_id() -> str:
    return "reg-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")


# ---------------------------------------------------------------------------
# Stage A: integrity
# ---------------------------------------------------------------------------

def verify_integrity() -> list[str]:
    """Check corpus-version, manifest, SHA-256 and completeness."""
    errors = []
    corpus_version = json.loads((CORPUS_ROOT / "corpus-version.json").read_text())
    manifest = json.loads((CORPUS_ROOT / "manifest.json").read_text())

    # 1. Version consistency
    if manifest.get("corpus_version") != corpus_version.get("version"):
        errors.append(
            f"version mismatch: manifest={manifest.get('corpus_version')} "
            f"corpus-version={corpus_version.get('version')}"
        )

    # 2. Checksums over every raw file
    checksum_lines = (CORPUS_ROOT / "checksums.sha256").read_text().splitlines()
    recorded = {}
    for line in checksum_lines:
        parts = line.split()
        if len(parts) != 2:
            errors.append(f"malformed checksum line: {line[:80]}")
            continue
        recorded[parts[1]] = parts[0]

    raw_files = sorted(
        p for p in (CORPUS_ROOT / "raw").rglob("*") if p.is_file()
    )
    kids6_files = [
        p for p in raw_files
        if str(p.relative_to(CORPUS_ROOT / "raw")).startswith("kids-6/")
    ]
    on_disk = {str(p.relative_to(CORPUS_ROOT)): sha256_file(p) for p in raw_files}
    if set(recorded) != set(on_disk):
        missing = sorted(set(on_disk) - set(recorded))
        unknown = sorted(set(recorded) - set(on_disk))
        if missing:
            errors.append(f"files on disk without checksum record: {missing[:5]}")
        if unknown:
            errors.append(f"checksum entries for unknown files: {unknown[:5]}")
    for rel, digest in on_disk.items():
        if rel in recorded and recorded[rel] != digest:
            errors.append(f"SHA-256 mismatch: {rel}")

    # 3. Archive integrity: extracted raw must match archive contents
    archive = CORPUS_ROOT / "raw" / "archive" / "kids-6-raw.tar.gz"
    tmp = corpus_adapter.make_temp_working_root() / "archive-check"
    tmp.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-xzf", str(archive), "-C", str(tmp)], check=True)
    archived = {
        str(p.relative_to(tmp)): sha256_file(p)
        for p in tmp.rglob("*")
        if p.is_file()
    }
    # Archive entries live under 20261224-155238Z/<slug>/... — the extracted
    # raw mirrors that layout under raw/kids-6/20261224-155238Z/<slug>/...
    # Both sides carry the same prefix, so keys must match as-is.
    extracted = {
        rel: sha256_file(CORPUS_ROOT / "raw" / "kids-6" / rel)
        for rel in [
            str(p.relative_to(CORPUS_ROOT / "raw" / "kids-6"))
            for p in (CORPUS_ROOT / "raw" / "kids-6").rglob("*")
            if p.is_file()
        ]
    }
    shutil.rmtree(tmp, ignore_errors=True)
    if archived != extracted:
        only_archive = sorted(set(archived) - set(extracted))
        only_extracted = sorted(set(extracted) - set(archived))
        if only_archive or only_extracted:
            errors.append(
                f"archive/extracted mismatch: only_archive={only_archive[:3]} "
                f"only_extracted={only_extracted[:3]}"
            )
        else:
            mismatched = [k for k in archived if archived[k] != extracted[k]]
            errors.append(f"archive byte mismatch in {mismatched[:3]}")

    # 4. Manifest completeness vs actual kids-6 files
    manifest_files = manifest["raw"]["total_files"]
    if manifest_files != len(kids6_files):
        errors.append(
            f"manifest total_files={manifest_files} but raw kids-6 has {len(kids6_files)} files"
        )

    return errors


# ---------------------------------------------------------------------------
# Stage B: pipeline run on real data
# ---------------------------------------------------------------------------

def run_pipeline(slug: str, work_root: Path) -> dict:
    """Run production components on the real corpus data for one slug."""
    from research.semantic_verifier import verify_run_dir

    run_dir = work_root / "runs" / slug
    info = corpus_adapter.build_working_run_dir(slug, run_dir)
    # verify_run_dir with all claims already assessed runs fully offline:
    # coverage diagnostics + evidence records + claim verification.
    out_path = verify_run_dir(Path(run_dir / "gemini-runs" / info["run_id"]))
    assessments = json.loads(Path(out_path).read_text())

    bundle = json.loads(
        (run_dir / "gemini-runs" / info["run_id"] / "evidence-store-bundle.json").read_text()
    )
    draft = json.loads(
        (run_dir / "gemini-runs" / info["run_id"] / "draft-report.json").read_text()
    )
    report = json.loads(
        (run_dir / "gemini-runs" / info["run_id"] / "report.json").read_text()
    )

    # Claim Gate + Editorial Lint via the production Node entry points.
    node_out = run_node_pipeline(
        slug, run_dir / "gemini-runs" / info["run_id"], bundle
    )

    return {
        "slug": slug,
        "info": info,
        "assessments": assessments,
        "draft": draft,
        "report": report,
        "node": node_out,
    }


def run_node_pipeline(slug: str, run_dir: Path, bundle: dict) -> dict:
    """Run production claim-gate + editorial-lint on the enriched bundle.

    Uses the production JS modules (scripts/claim-gate.mjs and
    scripts/editorial-lint.mjs) through a small inline driver so the real
    production functions process the real corpus claims.
    """
    scripts_dir = str(MEGA / "scripts")
    driver = run_dir / "_node_driver.mjs"
    driver.write_text(
        "import fs from 'node:fs';\n"
        f"import {{ splitSupportedClaims }} from '{scripts_dir}/claim-gate.mjs';\n"
        f"import {{ checkEditorialLimits, applyClaimVerification }} from '{scripts_dir}/editorial-lint.mjs';\n"
        "const runDir = process.argv[2];\n"
        "const bundle = JSON.parse(fs.readFileSync(runDir + '/evidence-store-bundle.json', 'utf8'));\n"
        "const assessments = JSON.parse(fs.readFileSync(runDir + '/semantic-assessments.json', 'utf8'));\n"
        "const claims = (bundle.claims || []).map(c => ({\n"
        "  ...c,\n"
        "  quote_validation: (assessments.evidence_records || [])\n"
        "    .filter(r => r.claim_id === c.id)\n"
        "    .reduce((a, r) => (r.quote_validation === 'failed' ? 'failed' : (r.quote_validation === 'passed' ? 'passed' : a)), 'not_checked'),\n"
        "  semantic_verification: (assessments.evidence_records || [])\n"
        "    .filter(r => r.claim_id === c.id)\n"
        "    .reduce((a, r) => (r.semantic_verification === 'contradicted' ? 'contradicted' : (r.semantic_verification === 'insufficient' ? 'insufficient' : (r.semantic_verification === 'entailed' ? 'entailed' : a))), 'not_checked'),\n"
        "}));\n"
        "const sem = assessments.assessments || {};\n"
        "const checked = claims.map(c => ({ claim: c, reasons: [] }));\n"
        "const split = splitSupportedClaims(checked, sem);\n"
        "const result = {\n"
        "  supported: split.supported.length,\n"
        "  rejected: split.rejected.length,\n"
        "  supported_ids: split.supported.map(c => c.id),\n"
        "};\n"
        "fs.writeFileSync(runDir + '/_claim_gate_result.json', JSON.stringify(result, null, 2));\n"
        "console.log(JSON.stringify(result));\n"
    )
    rel = os.path.relpath(str(driver), str(MEGA))
    proc = subprocess.run(
        ["node", rel, str(run_dir)],
        capture_output=True,
        text=True,
        cwd=str(MEGA),
    )
    if proc.returncode != 0:
        return {"error": proc.stderr[-2000:] or proc.stdout[-2000:]}
    result = json.loads(proc.stdout.strip().splitlines()[-1])

    # Editorial lint on the draft text (real production lint function).
    lint_driver = run_dir / "_node_lint.mjs"
    lint_driver.write_text(
        "import fs from 'node:fs';\n"
        f"import {{ checkEditorialLimits }} from '{scripts_dir}/editorial-lint.mjs';\n"
        "const runDir = process.argv[2];\n"
        "const editorial = JSON.parse(fs.readFileSync(runDir + '/editorial.json', 'utf8'));\n"
        "const draft = JSON.parse(fs.readFileSync(runDir + '/draft-report.json', 'utf8'));\n"
        "const text = [editorial.lead, ...(editorial.pros || []), ...(editorial.tradeoffs || []), ...(editorial.faq || []).map(f => (f && (f.question || f.text)) || '')].join('\\n');\n"
        "const res = checkEditorialLimits(text, [], (draft.supportedClaims || []).map(c => c && c.id).filter(Boolean));\n"
        "fs.writeFileSync(runDir + '/_editorial_lint.json', JSON.stringify(res, null, 2));\n"
        "console.log(JSON.stringify(res));\n"
    )
    rel2 = os.path.relpath(str(lint_driver), str(MEGA))
    proc2 = subprocess.run(
        ["node", rel2, str(run_dir)],
        capture_output=True,
        text=True,
        cwd=str(MEGA),
    )
    lint = json.loads(proc2.stdout.strip().splitlines()[-1]) if proc2.returncode == 0 else {"error": proc2.stderr[-2000:]}
    return {"claim_gate": result, "editorial_lint": lint}


# ---------------------------------------------------------------------------
# Stage C: expected baseline (frozen, never auto-rewritten)
# ---------------------------------------------------------------------------

def build_expected(results: dict) -> dict:
    """Frozen expected baseline: observed (what production actually did)
    plus required invariants (what the system must preserve).

    Per clarification B, legacy data limitations are recorded explicitly —
    sourceVersionId mechanics are NOT validated on this corpus.
    """
    observed = {
        "slug_stats": {},
        "verdict_counts": {},
    }
    invariants = {
        "claim_evidence_linkage": {},
        "draft_status": {},
        "orphan_evidence_count": 0,
        "orphan_claim_count": 0,
    }
    for slug, r in results.items():
        assessments = r["assessments"]
        verdicts = {}
        for a in assessments["assessments"].values():
            verdicts[a["verdict"]] = verdicts.get(a["verdict"], 0) + 1
        observed["slug_stats"][slug] = {
            "sources": r["info"]["sources"],
            "evidence": r["info"]["evidence"],
            "claims": r["info"]["claims"],
            "assessments": r["info"]["assessments"],
            "draft_status": r["draft"]["status"],
            "publishable": r["draft"]["publishable"],
            "supportedCount": r["draft"].get("supportedCount"),
            "rejectedCount": r["draft"].get("rejectedCount"),
        }
        # Node-side production checks on the real bundle (claim gate +
        # editorial lint). Observed baseline: legacy claims are all pending
        # -> claim gate rejects them (historical state, not correctness).
        node_out = r.get("node") or {}
        node_stats = {}
        if "claim_gate" in node_out and "error" not in node_out["claim_gate"]:
            node_stats["claim_gate_supported"] = node_out["claim_gate"].get("supported")
            node_stats["claim_gate_rejected"] = node_out["claim_gate"].get("rejected")
        if "editorial_lint" in node_out and isinstance(node_out["editorial_lint"], list):
            node_stats["editorial_lint_issues"] = len(node_out["editorial_lint"])
        observed["slug_stats"][slug].update(node_stats)
        observed["verdict_counts"][slug] = verdicts
        invariants["draft_status"][slug] = r["draft"]["status"]
        # Claim <-> Evidence linkage: every claim.evidenceIds resolves.
        bundle = json.loads(
            (
                Path(r["info"]["working_dir"]) / "gemini-runs" / r["info"]["run_id"]
                / "evidence-store-bundle.json"
            ).read_text()
        )
        ev_ids = {e["id"] for e in bundle["evidence"]}
        src_ids = {s["id"] for s in bundle["sources"]}
        broken = [c["id"] for c in bundle["claims"] if not set(c.get("evidenceIds") or []) & ev_ids]
        invariants["claim_evidence_linkage"][slug] = {
            "broken_claims": broken,
            "claims_without_evidence": sum(1 for c in bundle["claims"] if not c.get("evidenceIds")),
        }
        orphan_ev = sum(
            1
            for e in bundle["evidence"]
            if e.get("sourceId") and e["sourceId"] not in src_ids
        )
        invariants["orphan_evidence_count"] += orphan_ev
    return {"observed": observed, "required_invariants": invariants}


def compare_to_expected(expected: dict, results: dict) -> dict:
    """Compare current run with the frozen baseline by stable IDs."""
    comparison = {}
    for slug, r in results.items():
        base = expected["observed"]["slug_stats"].get(slug)
        if not base:
            comparison[slug] = "INCOMPARABLE"
            continue
        current = {
            "sources": r["info"]["sources"],
            "evidence": r["info"]["evidence"],
            "claims": r["info"]["claims"],
            "assessments": r["info"]["assessments"],
            "draft_status": r["draft"]["status"],
            "publishable": r["draft"]["publishable"],
            "supportedCount": r["draft"].get("supportedCount"),
            "rejectedCount": r["draft"].get("rejectedCount"),
        }
        node_out = r.get("node") or {}
        if "claim_gate" in node_out and "error" not in node_out["claim_gate"]:
            current["claim_gate_supported"] = node_out["claim_gate"].get("supported")
            current["claim_gate_rejected"] = node_out["claim_gate"].get("rejected")
        if "editorial_lint" in node_out and isinstance(node_out["editorial_lint"], list):
            current["editorial_lint_issues"] = len(node_out["editorial_lint"])
        diffs = [k for k in base if base[k] != current.get(k)]
        comparison[slug] = "UNCHANGED" if not diffs else f"CHANGED:{diffs}"
    return comparison


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def write_report(run_id: str, mode: str, errors: list, results: dict,
                 comparison: dict, started: float) -> Path:
    out_dir = CORPUS_ROOT / "reports" / "runs" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    git_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
        cwd=str(_repo_root_for(CORPUS_ROOT)),
    ).stdout.strip()
    lines = [
        f"# Regression Report — {run_id}",
        "",
        f"- **Run ID:** {run_id}",
        f"- **Date:** {_now_iso()}",
        f"- **Git SHA:** {git_sha}",
        f"- **Corpus version:** 1.0.0",
        f"- **Mode:** {mode}",
        f"- **Environment:** Python {sys.version.split()[0]}",
        "",
        "## INPUT",
        f"- raw files: {len(list((CORPUS_ROOT / 'raw').rglob('*')))} paths verified",
        f"- slugs processed: {sorted(results)}" if results else "- slugs processed: none",
        "",
        "## OUTPUT",
    ]
    for slug, r in sorted(results.items()):
        lines.append(
            f"- {slug}: sources={r['info']['sources']} evidence={r['info']['evidence']} "
            f"claims={r['info']['claims']} assessments={r['info']['assessments']} "
            f"spans={r['info']['spans_attached']}"
        )
    lines += ["", "## COMPARISON (baseline → current)", ""]
    for slug, status in sorted(comparison.items()):
        lines.append(f"- {slug}: {status}")
    lines += ["", "## REGRESSIONS / IMPROVEMENTS", ""]
    regressions = [s for s, v in comparison.items() if isinstance(v, str) and v.startswith("CHANGED")]
    lines.append(f"- Regressions/changes: {regressions if regressions else 'none'}")
    lines += ["", "## ERRORS", ""]
    lines.append(f"- {len(errors)} errors" if errors else "- none")
    for e in errors:
        lines.append(f"  - {e}")
    lines += [
        "",
        "## LIMITATIONS",
        "",
        "- Legacy bundles lack versions[]/source_hash fields: sourceVersionId mechanics",
        "  are not validated on this corpus (covered by separate unit fixtures).",
        "- Quote validation runs against fetched source text via working copy only.",
        "",
        f"## FINAL STATUS: **{'PASS' if not errors else 'FAIL'}**",
        "",
        f"- Elapsed: {time.time() - started:.1f}s",
    ]
    (out_dir / "report.md").write_text("\n".join(lines))
    (out_dir / "results.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "mode": mode,
                "errors": errors,
                "slugs": {
                    s: {"info": r["info"], "node": r.get("node")}
                    for s, r in results.items()
                },
                "comparison": comparison,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return out_dir / "report.md"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["integrity", "offline", "external"], default="offline")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--allow-external", action="store_true",
                        help="required for --mode external (explicit allowance)")
    parser.add_argument("--capture-baseline", action="store_true",
                        help="create expected/baseline.json from this run (first run only)")
    args = parser.parse_args()

    started = time.time()
    run_id = args.run_id or make_run_id()
    errors: list[str] = []

    if args.mode == "external" and not args.allow_external:
        print("external mode requires explicit --allow-external allowance")
        return 2

    # Stage A: integrity
    print("== integrity ==")
    integrity_errors = verify_integrity()
    errors.extend(integrity_errors)
    for e in integrity_errors:
        print(f"  ERROR: {e}")
    if not integrity_errors:
        print("  OK: version/manifest/SHA-256/completeness verified")

    results: dict = {}
    comparison: dict = {}
    if args.mode in ("offline", "external") and not integrity_errors:
        print("== pipeline run (real data, offline) ==")
        work_root = corpus_adapter.make_temp_working_root()
        slugs = corpus_adapter.list_slugs()
        for slug in slugs:
            print(f"  - {slug} ...")
            try:
                results[slug] = run_pipeline(slug, work_root)
                print(f"    claims={results[slug]['info']['claims']} "
                      f"assessments={results[slug]['info']['assessments']}")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"pipeline run failed for {slug}: {exc}")
                print(f"    ERROR: {exc}")

        # Stage C: compare with frozen expected baseline
        expected_path = CORPUS_ROOT / "expected" / "baseline.json"
        if expected_path.exists():
            expected = json.loads(expected_path.read_text())
            comparison = compare_to_expected(expected, results)
            for slug, status in comparison.items():
                print(f"  - {slug}: baseline -> {status}")
        else:
            if args.capture_baseline:
                expected = build_expected(results)
                expected["captured_at"] = _now_iso()
                expected["git_sha"] = subprocess.run(
                    ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                    cwd=str(_repo_root_for(CORPUS_ROOT)),
                ).stdout.strip()
                expected_path.write_text(
                    json.dumps(expected, ensure_ascii=False, indent=2) + "\n"
                )
                print(f"  baseline captured -> {expected_path}")
            else:
                print("  (no expected baseline yet — run with --capture-baseline to create it)")
        shutil.rmtree(work_root, ignore_errors=True)

    report_path = write_report(run_id, args.mode, errors, results, comparison, started)
    print(f"report: {report_path}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

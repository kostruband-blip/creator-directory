"""Интеграционные тесты A + B (ТЗ §4): блоки работают вместе.

Сценарий:
1. Source с двумя версиями.
2. Evidence, привязанные к разным версиям.
3. Проверка цитат через _verify_evidence_records (Блок B).
4. Реальные Evidence records → нормализатор блока A.
5. Claim Gate.
6. Editorial Lint.
7. Неподтверждённые утверждения не проходят редакционный контроль.

Особенно важно: цитата существует в старой версии, новая версия
страницы уже не содержит её — Evidence всё ещё ссылается на старую
версию, и Claim сохраняет корректную привязку к старому доказательству
(историческая достоверность, не проверка по новому содержимому).
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research.research_engine import _content_sha256
from research.semantic_verifier import (
    _verify_evidence_records,
    claim_verification_for_claims,
)


def _version(svid, text):
    return {
        "source_version_id": svid,
        "url": "https://a.example/pricing",
        "content_hash": _content_sha256(text),
        "content_hash_status": "verified",
        "content_hash_version": "v1",
        "full_text": text,
    }


def test_historical_quote_old_version_new_page_changed():
    """Цитата из старой версии: новый текст страницы её не содержит,
    Evidence ссылается на старую версию — Claim сохраняет привязку."""
    text_v1 = "The Basic plan costs $7.99 per month. Legacy wording here."
    text_v2 = "The Basic plan costs $9.99 per month. New wording here."
    v1 = _version("v1", text_v1)
    v2 = _version("v2", text_v2)
    source = {
        "id": "src-1", "url": "https://a.example/pricing",
        "full_text": text_v2,  # актуальный текст — новая версия
        "versions": [v1, v2],
        "content_hash": _content_sha256(text_v2),
        "content_hash_status": "verified",
        "content_hash_version": "v1",
    }
    bundle = {
        "sources": [source],
        "evidence": [
            {"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
             "excerpt": "Legacy wording here."},
        ],
        "claims": [
            {
                "id": "c1", "itemId": "item-1", "category": "pricing",
                "statement": "The plan had legacy wording about pricing at $7.99 per month",
                "status": "supported", "evidenceIds": ["ev-1"],
                "contradictingEvidenceIds": [], "conflictingClaimIds": [],
                "evidence_spans": [
                    {"quote": "Legacy wording here.",
                     "source_url": "https://a.example/pricing"},
                ],
            },
        ],
    }
    # Блок B: проверка по указанной версии (старая) — цитата там есть.
    records = _verify_evidence_records(bundle, {
        "c1": {"verdict": "entailed", "reason": "ok"},
    })
    assert len(records) == 1
    assert records[0]["quote_validation"] == "passed"
    assert records[0]["source_version_id"] == "v1"
    assert records[0]["version_resolution"] == "source_version_id"

    # Блок A: нормализация → Claim Gate → Editorial Lint.
    claim_verification = claim_verification_for_claims(bundle["claims"], records)
    assert claim_verification["c1"]["confirmed"] is True

    script = r'''
    import { readFileSync } from "fs";
    const mod = await import(process.argv[1] + "/scripts/editorial-lint.mjs");
    const gate = await import(process.argv[1] + "/scripts/claim-gate.mjs");
    const data = JSON.parse(readFileSync(process.argv[2], "utf-8"));
    const checked = data.claims.map((c) => ({ claim: c, reasons: [] }));
    const { supported, rejected } = gate.splitSupportedClaims(checked, {});
    const enriched = mod.applyClaimVerification(data.claims, data.claim_verification);
    const text = "The plan had legacy wording about pricing at $7.99 per month.";
    const issues = mod.checkEditorialLimits(text, enriched, supported);
    console.log(JSON.stringify({
      rejectedIds: rejected.map((r) => r.id),
      issues,
    }));
    '''
    payload_path = ROOT / "tests" / "_ab_payload.json"
    payload_path.write_text(json.dumps({
        "claims": bundle["claims"],
        "claim_verification": claim_verification,
    }, ensure_ascii=False), encoding="utf-8")
    try:
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script,
             str(ROOT), str(payload_path)],
            capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise RuntimeError(f"JS run failed: {proc.stderr}")
        out = json.loads(proc.stdout)
    finally:
        payload_path.unlink(missing_ok=True)
    # Claim не теряет привязку к старому доказательству: утверждение
    # проходит редакционный контроль без проблем по claim.
    assert "c1" not in out["rejectedIds"]
    assert not any("c1" in i for i in out["issues"]), (
        f"Claim с исторической привязкой к старой версии отклонён: {out['issues']}")


def test_unconfirmed_claim_blocked_after_version_change():
    """Evidence указывает на версию, в которой цитата отсутствует —
    Claim не проходит Claim Gate / Editorial Lint."""
    text_v1 = "The Basic plan costs $7.99 per month. Alpha text here."
    text_v2 = "The Basic plan costs $9.99 per month. Beta text here."
    v1 = _version("v1", text_v1)
    v2 = _version("v2", text_v2)
    source = {
        "id": "src-1", "url": "https://a.example/pricing",
        "full_text": text_v2,
        "versions": [v1, v2],
        "content_hash": _content_sha256(text_v2),
        "content_hash_status": "verified",
        "content_hash_version": "v1",
    }
    bundle = {
        "sources": [source],
        "evidence": [
            # Evidence ссылается на v1, но цитата есть только в v2.
            {"id": "ev-1", "sourceId": "src-1", "sourceVersionId": "v1",
             "excerpt": "Beta text here."},
        ],
        "claims": [
            {
                "id": "c1", "itemId": "item-1", "category": "pricing",
                "statement": "The plan offers beta wording", "status": "supported",
                "evidenceIds": ["ev-1"],
                "contradictingEvidenceIds": [], "conflictingClaimIds": [],
                "evidence_spans": [
                    {"quote": "Beta text here.",
                     "source_url": "https://a.example/pricing"},
                ],
            },
        ],
    }
    records = _verify_evidence_records(bundle, {
        "c1": {"verdict": "entailed", "reason": "ok"},
    })
    assert records[0]["quote_validation"] == "failed"
    assert records[0]["rejection_reason"] == "quote_not_found_in_source"

    claim_verification = claim_verification_for_claims(bundle["claims"], records)
    assert claim_verification["c1"]["confirmed"] is False

    script = r'''
    import { readFileSync } from "fs";
    const mod = await import(process.argv[1] + "/scripts/editorial-lint.mjs");
    const gate = await import(process.argv[1] + "/scripts/claim-gate.mjs");
    const data = JSON.parse(readFileSync(process.argv[2], "utf-8"));
    const checked = data.claims.map((c) => ({ claim: c, reasons: [] }));
    const { supported, rejected } = gate.splitSupportedClaims(checked, {});
    const enriched = mod.applyClaimVerification(data.claims, data.claim_verification);
    const text = "The plan offers beta wording for subscribers.";
    const issues = mod.checkEditorialLimits(text, enriched, supported);
    console.log(JSON.stringify({
      rejectedIds: rejected.map((r) => r.id),
      issues,
    }));
    '''
    payload_path = ROOT / "tests" / "_ab_payload.json"
    payload_path.write_text(json.dumps({
        "claims": bundle["claims"],
        "claim_verification": claim_verification,
    }, ensure_ascii=False), encoding="utf-8")
    try:
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script,
             str(ROOT), str(payload_path)],
            capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise RuntimeError(f"JS run failed: {proc.stderr}")
        out = json.loads(proc.stdout)
    finally:
        payload_path.unlink(missing_ok=True)
    # Неподтверждённый claim блокируется на уровне editorial-lint.
    assert any("c1" in i for i in out["issues"]), (
        f"неподтверждённый claim не отклонён: {out['issues']}")


if __name__ == "__main__":
    failed = 0
    for fn in [
        test_historical_quote_old_version_new_page_changed,
        test_unconfirmed_claim_blocked_after_version_change,
    ]:
        try:
            fn()
            print("PASS", fn.__name__)
        except AssertionError as e:
            failed += 1
            print("FAIL", fn.__name__, "-", e)
    if failed:
        raise SystemExit(1)
    print("ALL INTEGRATION A+B TESTS PASSED")

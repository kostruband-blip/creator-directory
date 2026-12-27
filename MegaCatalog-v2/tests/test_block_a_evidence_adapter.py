"""Блок A (ТЗ): передача результатов проверки Evidence в editorial-lint.

Адаптер между Evidence records (quote_validation / semantic_verification
на записях доказательств) и редакционным контролем: claims не носят
этих полей в production pipeline. Нормализация агрегирует все
Evidence records Claim по правилам ТЗ A.4; неподтверждённые claims
отклоняются на уровне Claim Gate и Editorial Lint.

A1–A12: сценарии агрегирования. A13: интеграционный тест реальной
последовательности Evidence → нормализация → Claim Gate → Editorial Lint
(без ручного добавления полей в claim).
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research.semantic_verifier import (
    claim_verification_for_claims,
    normalize_claim_verification,
)


def _rec(cid, q="passed", s="entailed", **extra):
    r = {"claim_id": cid, "quote_validation": q, "semantic_verification": s}
    r.update(extra)
    return r


def test_a1_single_confirmed_evidence():
    # A1: Claim с одной подтверждённой Evidence — допускается.
    norm = normalize_claim_verification([_rec("c1")])
    assert norm["c1"]["confirmed"] is True
    assert norm["c1"]["quote_validation"] == "passed"
    assert norm["c1"]["semantic_verification"] == "entailed"
    assert norm["c1"]["rejection_reason"] is None


def test_a2_claim_without_evidence():
    # A2: Claim без Evidence — отклоняется.
    norm = claim_verification_for_claims([{"id": "c2"}], [])
    assert norm["c2"]["confirmed"] is False
    assert norm["c2"]["rejection_reason"] == "no_evidence_records"
    assert norm["c2"]["quote_validation"] == "not_checked"
    assert norm["c2"]["semantic_verification"] == "not_checked"


def test_a3_quote_failed():
    # A3: цитата failed — отклоняется.
    norm = normalize_claim_verification([_rec("c3", q="failed")])
    assert norm["c3"]["confirmed"] is False
    assert norm["c3"]["quote_validation"] == "failed"
    assert norm["c3"]["rejection_reason"] == "quote_validation_failed"


def test_a4_quote_not_checked():
    # A4: цитата not_checked — отклоняется.
    norm = normalize_claim_verification([_rec("c4", q="not_checked")])
    assert norm["c4"]["confirmed"] is False
    assert norm["c4"]["quote_validation"] == "not_checked"
    assert norm["c4"]["rejection_reason"] == "quote_not_checked"


def test_a5_semantic_insufficient():
    # A5: семантика insufficient — отклоняется.
    norm = normalize_claim_verification([_rec("c5", s="insufficient")])
    assert norm["c5"]["confirmed"] is False
    assert norm["c5"]["semantic_verification"] == "insufficient"
    assert norm["c5"]["rejection_reason"] == "semantic_insufficient"


def test_a6_semantic_contradicted():
    # A6: семантика contradicted — отклоняется.
    norm = normalize_claim_verification([_rec("c6", s="contradicted")])
    assert norm["c6"]["confirmed"] is False
    assert norm["c6"]["semantic_verification"] == "contradicted"
    assert norm["c6"]["rejection_reason"] == "semantic_contradicted"


def test_a7_multiple_evidence_all_successful():
    # A7: несколько Evidence, все успешные — допускается.
    norm = normalize_claim_verification([_rec("c7"), _rec("c7")])
    assert norm["c7"]["confirmed"] is True
    assert norm["c7"]["evidence_count"] == 2


def test_a8_multiple_evidence_one_failed():
    # A8: несколько Evidence, одна неуспешная — отклоняется.
    norm = normalize_claim_verification([_rec("c8"), _rec("c8", q="failed")])
    assert norm["c8"]["confirmed"] is False
    assert norm["c8"]["quote_validation"] == "failed"


def test_a9_conflicting_verdicts():
    # A9: несколько Evidence с конфликтующими вердиктами — отклоняется
    # (не выбирается первая или последняя запись).
    norm = normalize_claim_verification([
        _rec("c9", s="entailed"),
        _rec("c9", s="contradicted"),
    ])
    assert norm["c9"]["confirmed"] is False
    assert norm["c9"]["semantic_verification"] == "contradicted"
    norm2 = normalize_claim_verification([
        _rec("c9", s="contradicted"),
        _rec("c9", s="entailed"),
    ])
    assert norm2["c9"]["confirmed"] is False, "порядок записей не должен меняться"


def test_a10_unknown_status_value():
    # A10: неизвестное значение статуса — отклоняется (недостаточность).
    norm = normalize_claim_verification([
        {"claim_id": "c10", "quote_validation": "weird",
         "semantic_verification": "weird2"},
    ])
    assert norm["c10"]["confirmed"] is False


def test_a11_evidence_of_other_claim():
    # A11: Evidence другого Claim — не влияет на проверяемый Claim.
    norm = normalize_claim_verification([_rec("other-claim")])
    assert "c11" not in norm


def test_a12_missing_claim_id():
    # A12: отсутствует claim_id — не может быть привязана к Claim.
    norm = normalize_claim_verification([
        {"quote_validation": "passed", "semantic_verification": "entailed"},
    ])
    assert norm == {}


def test_a13_full_pipeline_without_manual_fields():
    # A13 (главный): реальная последовательность формирования Evidence →
    # нормализация → Claim Gate → Editorial Lint без ручного добавления
    # quote_validation / semantic_verification в claim.
    #
    # 1. Claim и Evidence records в production-структуре (без полей
    #    проверки на claim). 2. Нормализация Evidence (Python).
    # 3. Claim Gate (splitSupportedClaims) + Editorial Lint
    #    (checkEditorialLimits) через Node-скрипт, который получает
    #    claim_verification и применяет адаптер applyClaimVerification.
    claims = [
        {
            "id": "c-confirmed", "itemId": "item-1", "category": "pricing",
            "statement": "The product costs $7.99 per month", "status": "supported",
            "evidenceIds": ["ev-1"], "contradictingEvidenceIds": [],
            "conflictingClaimIds": [],
        },
        {
            "id": "c-rejected", "itemId": "item-1", "category": "pricing",
            "statement": "The product costs $9.99 per month", "status": "supported",
            "evidenceIds": ["ev-2"], "contradictingEvidenceIds": [],
            "conflictingClaimIds": [],
        },
    ]
    evidence_records = [
        # подтверждённое claim: цитата и семантика прошли
        {"claim_id": "c-confirmed", "source_id": "src-1", "quote": "$7.99 per month",
         "quote_validation": "passed", "semantic_verification": "entailed"},
        # неподтверждённый claim: цитата failed
        {"claim_id": "c-rejected", "source_id": "src-1", "quote": "$9.99 per month",
         "quote_validation": "failed", "semantic_verification": "entailed"},
    ]
    claim_verification = claim_verification_for_claims(claims, evidence_records)
    assert claim_verification["c-confirmed"]["confirmed"] is True
    assert claim_verification["c-rejected"]["confirmed"] is False

    script = r'''
    import { readFileSync } from "fs";
    const mod = await import(process.argv[1] + "/scripts/editorial-lint.mjs");
    const gate = await import(process.argv[1] + "/scripts/claim-gate.mjs");
    const data = JSON.parse(readFileSync(process.argv[2], "utf-8"));
    // Claim Gate: все claims считаются проверенными verifyClaim
    // (структурная цепочка валидна), gate разделяет по статусу.
    const checked = data.claims.map((c) => ({ claim: c, reasons: [] }));
    const { supported, rejected } = gate.splitSupportedClaims(checked, {});
    // Адаптер: нормализация Evidence → claim-поля перед Editorial Lint
    const enriched = mod.applyClaimVerification(data.claims, data.claim_verification);
    const allClaims = enriched;
    const supportedOnly = enriched.filter((c) => c.id === "c-confirmed");
    // Редактурный текст с утверждением о цене
    const text = "The product costs $7.99 per month subscription plan.";
    const issues = mod.checkEditorialLimits(text, allClaims, supportedOnly);
    // Неподтверждённый claim не проходит редакционный контроль: его
    // связь с утверждением недостаточно обоснована.
    const bad = issues.filter((i) => i.startsWith("insufficient_claim_in_editorial")
      || i.startsWith("unsupported_assertion_link"));
    const out = {
      rejectedIds: rejected.map((r) => r.id),
      issues,
      bad,
      // c-confirmed должен быть приемлем (нет issue по его id)
      confirmedClean: !issues.some((i) => i.includes("c-confirmed")),
    };
    console.log(JSON.stringify(out));
    '''
    payload_path = ROOT / "tests" / "_ab_a13_payload.json"
    payload_path.write_text(json.dumps({
        "claims": claims,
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
    # Claim Gate: оба claims структурно supported (без конфликтов), gate
    # их не отклоняет — это нормально: отклонение происходит на уровне
    # editorial-lint через нормализованные поля проверки.
    assert "c-confirmed" not in out["rejectedIds"]
    # Неподтверждённый claim приводит к проблеме редакционного контроля
    assert any("c-rejected" in b for b in out["bad"]), (
        f"неподтверждённый claim не отклонён editorial-lint: {out['bad']}")
    # Подтверждённый claim не вызывает проблем по своей привязке
    assert out["confirmedClean"], f"подтверждённый claim отклонён: {out['issues']}"


if __name__ == "__main__":
    failed = 0
    for fn in [
        test_a1_single_confirmed_evidence,
        test_a2_claim_without_evidence,
        test_a3_quote_failed,
        test_a4_quote_not_checked,
        test_a5_semantic_insufficient,
        test_a6_semantic_contradicted,
        test_a7_multiple_evidence_all_successful,
        test_a8_multiple_evidence_one_failed,
        test_a9_conflicting_verdicts,
        test_a10_unknown_status_value,
        test_a11_evidence_of_other_claim,
        test_a12_missing_claim_id,
        test_a13_full_pipeline_without_manual_fields,
    ]:
        try:
            fn()
            print("PASS", fn.__name__)
        except AssertionError as e:
            failed += 1
            print("FAIL", fn.__name__, "-", e)
    if failed:
        raise SystemExit(1)
    print("ALL BLOCK A EVIDENCE ADAPTER TESTS PASSED")

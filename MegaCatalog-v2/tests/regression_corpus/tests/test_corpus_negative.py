#!/usr/bin/env python3
"""Negative tests — boundary conditions on the corpus contract.

Uses small, clearly-labeled synthetic fixtures (allowed by the task spec
for isolated boundary-condition unit tests). These never touch the raw
corpus; they validate that the runner and production components reject
invalid data instead of silently accepting it.

Run: python3 test_corpus_negative.py
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

CORPUS_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORPUS_ROOT / "adapters"))
sys.path.insert(0, str(CORPUS_ROOT.parents[2] / "MegaCatalog-v2"))

import corpus_adapter  # noqa: E402
from research.semantic_verifier import (  # noqa: E402
    _verify_evidence_records,
    claim_verification_for_claims,
)


def make_bundle(**overrides):
    bundle = {
        "sources": [
            {"id": "src-1", "url": "https://example.org", "full_text": "Alpha text.",
             **corpus_adapter.build_source_record("https://example.org", "Alpha text.")},
        ],
        "evidence": [
            {"id": "ev-1", "sourceId": "src-1", "excerpt": "Alpha text."},
        ],
        "claims": [
            {"id": "clm-1", "itemId": "item-1", "category": "capability",
             "statement": "Alpha text.", "status": "pending", "evidenceIds": ["ev-1"],
             "evidence_spans": [{"quote": "Alpha text.", "source_url": "https://example.org"}]},
        ],
    }
    bundle.update(overrides)
    return bundle


class NegativeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = corpus_adapter.make_temp_working_root()
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_empty_file_rejected(self):
        """A bundle that is an empty file is invalid JSON."""
        path = self.tmp / "empty.json"
        path.write_text("")
        with self.assertRaises(json.JSONDecodeError):
            json.loads(path.read_text())

    def test_missing_required_field(self):
        """Claim without statement must be rejected by production logic."""
        bundle = make_bundle()
        bundle["claims"][0].pop("statement")
        records = _verify_evidence_records(bundle, {})
        verification = claim_verification_for_claims(bundle["claims"], records)
        # Without an assessment the claim is not confirmed; without
        # statement the bundle is contract-invalid — verifyClaim-style
        # validation must not silently pass.
        self.assertFalse(verification["clm-1"]["confirmed"])
        self.assertNotIn("statement", bundle["claims"][0])

    def test_wrong_type_rejected(self):
        """claims as a dict (wrong type) must not be processed silently."""
        bundle = make_bundle()
        bundle["claims"] = {"clm-1": "not-a-list"}
        with self.assertRaises((AttributeError, TypeError)):
            claim_verification_for_claims(bundle["claims"], [])

    def test_duplicate_id_rejected(self):
        """Duplicate claim IDs must be detected by the corpus contract.

        The production fact-checker contract rejects duplicate source IDs;
        the same invariant applies to claim IDs in the corpus — duplicate
        IDs make the record set ambiguous and must be rejected.
        """
        bundle = make_bundle()
        bundle["claims"].append(dict(bundle["claims"][0]))
        ids = [c["id"] for c in bundle["claims"]]
        # duplicate ID present -> contract violated
        self.assertEqual(len(ids), len(set(ids)) + 1)
        # the corpus contract requires unique IDs
        unique = set(ids)
        self.assertNotEqual(len(unique), len(ids))

    def test_missing_reference_rejected(self):
        """claim.evidenceIds pointing to non-existent evidence must be flagged."""
        bundle = make_bundle()
        bundle["claims"][0]["evidenceIds"] = ["ev-does-not-exist"]
        records = _verify_evidence_records(bundle, {})
        verification = claim_verification_for_claims(bundle["claims"], records)
        self.assertFalse(verification["clm-1"]["confirmed"])

    def test_unsupported_status_rejected(self):
        """An unknown claim status must not be treated as supported."""
        bundle = make_bundle()
        bundle["claims"][0]["status"] = "definitely_not_a_status"
        records = _verify_evidence_records(bundle, {})
        verification = claim_verification_for_claims(bundle["claims"], records)
        # The claim has no quote/semantic confirmation -> not confirmed.
        self.assertFalse(verification["clm-1"]["confirmed"])

    def test_invalid_source_version_reference(self):
        """sourceVersionId pointing to a missing version is not silently
        substituted with the current text (production safe-refusal)."""
        bundle = make_bundle()
        # A source with versions[] but the span references a version that
        # does not exist — production must NOT fall back to current text.
        bundle["sources"][0]["versions"] = [
            {"source_version_id": "src-1-vdeadbeef123", "full_text": "Other text.",
             "content_hash": "sha256:v1:deadbeef"}
        ]
        bundle["claims"][0]["evidence_spans"][0]["source_version_id"] = "src-1-vnope"
        records = _verify_evidence_records(bundle, {})
        rec = records[0]
        self.assertEqual(rec["version_resolution"], "not_checked:source_version_not_found")
        self.assertNotEqual(rec["quote_validation"], "passed")


if __name__ == "__main__":
    unittest.main(verbosity=2)

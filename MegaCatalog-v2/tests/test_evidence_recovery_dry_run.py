"""Offline dry-run must replay the deterministic verifier guard, not trust stored verdicts."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.dry_run_evidence_recovery import analyze_slug


class EvidenceRecoveryDryRunTests(unittest.TestCase):
    def test_replays_stored_model_verdict_through_current_numeric_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            slug_dir = Path(tmp) / "sample"
            slug_dir.mkdir()
            bundle = {
                "claims": [{
                    "id": "c1",
                    "category": "capability",
                    "statement": "The service supports 1234 users.",
                    "evidenceIds": ["e1"],
                }],
                "evidence": [{
                    "id": "e1",
                    "excerpt": "The service supports 1,234 users.",
                    "context_excerpt": "The page discusses a separate product.",
                }],
            }
            assessments = {
                "assessments": {
                    "c1": {"verdict": "entailed", "reason": "stored model verdict"}
                }
            }
            (slug_dir / "evidence-store-bundle.json").write_text(
                json.dumps(bundle), encoding="utf-8"
            )
            (slug_dir / "semantic-assessments.json").write_text(
                json.dumps(assessments), encoding="utf-8"
            )

            result = analyze_slug("sample", slug_dir)

            self.assertEqual(result["replayed_assessments"], 1)
            self.assertEqual(result["assessments_verdicts"]["c1"], "inconclusive")
            self.assertEqual(len(result["replay_downgraded"]), 1)
            self.assertIn(
                "ambiguous_numbers_in_evidence",
                result["replay_downgraded"][0]["reason"],
            )
            self.assertEqual(result["anchor_context_present"], 1)


if __name__ == "__main__":
    unittest.main()

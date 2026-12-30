import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research"))
from research_engine import build_dossier, canonicalize_url, export_store_bundle, write_dossier

def stable_ev_id(canon_url: str, locator: str, excerpt: str) -> str:
    src_id = "src-" + hashlib.sha256(canon_url.encode("utf-8")).hexdigest()[:12]
    return "ev-" + hashlib.sha256(f"{src_id}|{locator}|{excerpt}".encode("utf-8")).hexdigest()[:12]

class ResearchEngineReworkTests(unittest.TestCase):
    def test_url_canonicalization_rules(self) -> None:
        base = "https://" + "vendor.org"
        self.assertEqual(canonicalize_url(base), base + "/")
        self.assertEqual(canonicalize_url("http://" + "\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444:80/"), "http://" + "xn--e1afmkfd.xn--p1ai/")
        u1 = canonicalize_url("HTTPS://" + "VENDOR.ORG:443/docs/?b=2&utm_source=x&a=1&a=0&fbclid=9#frag")
        u2 = canonicalize_url(base + "/docs?a=1&a=0&b=2")
        self.assertEqual(u1, u2)
        self.assertTrue(u1.endswith("/docs?a=1&a=0&b=2"))
        self.assertTrue(canonicalize_url(base + ":8443/docs/").endswith(":8443/docs"))
        for bad in ("ftp://" + "vendor.org/a", "https://" + "user:pass@vendor.org/a", base + ":abc/a", ""):
            with self.assertRaises(ValueError):
                canonicalize_url(bad)
    def test_source_metadata_conflict_recorded_and_blocks_export(self) -> None:
        excerpt = "Free plan exports 30 minutes per month."
        dossier = build_dossier(
            item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service",
            raw_sources=[
                {"url": "https://vendor.org", "publisher": "Vendor A", "type": "docs", "context": "Primary docs", "snippets": [{"excerpt": excerpt, "locator": "sec#1"}]},
                {"url": "https://vendor.org", "publisher": "Vendor B", "type": "independent", "context": "Mirror page", "snippets": []},
            ],
            candidate_claims=[], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18",
        )
        self.assertEqual(len(dossier["sourceConflicts"]), 1)
        self.assertEqual(dossier["sourceConflicts"][0]["resolution"], "unresolved")
        self.assertIn(dossier["sources"][0]["id"], dossier["conflictedSourceIds"])
        with self.assertRaises(ValueError):
            export_store_bundle(dossier)

    def test_strict_evidence_ids_types_dates_and_quota(self) -> None:
        url = "https://vendor.org"
        excerpt = "Free tier includes 30 minutes per month."
        src = [{"url": url, "publisher": "Vendor", "type": "docs", "context": "Official page", "snippets": [{"excerpt": excerpt, "locator": "sec#1"}]}]
        with self.assertRaises(ValueError):
            build_dossier(item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service", raw_sources=src, candidate_claims=[{"category": "limit", "statement": excerpt, "evidenceIds": ["ev-missing123"]}], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18")
        with self.assertRaises(ValueError):
            build_dossier(item_id="item-ai-1", item_name=123, item_kind="ai_service", raw_sources=src, candidate_claims=[], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18")
        with self.assertRaises(ValueError):
            build_dossier(item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service", raw_sources=src, candidate_claims=[], fetched_at="2026-02-30T12:00:00Z", review_after="2027-01-18")
        with self.assertRaises(RuntimeError):
            build_dossier(item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service", raw_sources=[], candidate_claims=[], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18", ai_quota=0, ai_requested=True)

    def test_safe_write_and_stage2_stage3_integration(self) -> None:
        url = canonicalize_url("https://vendor.org")
        excerpt = "Free tier includes 30 minutes per month."
        ev_id = stable_ev_id(url, "sec#1", excerpt)
        dossier = build_dossier(
            item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service",
            raw_sources=[{"url": url, "publisher": "Vendor", "type": "docs", "context": "Official page", "snippets": [{"excerpt": excerpt, "locator": "sec#1"}]}],
            candidate_claims=[{"category": "limit", "statement": excerpt, "evidenceIds": [ev_id]}],
            fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18",
        )
        self.assertTrue(dossier["claimVerification"]["allPending"])
        self.assertEqual(dossier["claimVerification"]["verifiedCount"], 0)
        bundle = export_store_bundle(dossier)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dossier.json"
            write_dossier(out, {"initial": True})
            with self.assertRaises(TypeError):
                write_dossier(out, {"bad": object()})
            self.assertEqual(json.loads(out.read_text(encoding="utf-8")), {"initial": True})
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])
            write_dossier(out, dossier)
            js = "import { validateSource, validateEvidence, validateClaim } from './src/lib/contracts.mjs'; import { EvidenceStore } from './src/lib/evidence-store.mjs'; const b = JSON.parse(process.argv[1]); const dir = process.argv[2]; if (validateSource(b.sources[0]).length) throw new Error('src'); if (validateEvidence(b.evidence[0], new Set([b.sources[0].id])).length) throw new Error('ev'); if (validateClaim(b.claims[0], new Set([b.evidence[0].id])).length) throw new Error('clm'); const st = new EvidenceStore(dir); st.putSource(b.sources[0], '2026-12-18T12:00:00Z'); st.putEvidence(b.evidence[0], '2026-12-18T12:00:00Z'); st.putClaim(b.claims[0], '2026-12-18T12:00:00Z');"
            res = subprocess.run(["node", "--input-type=module", "-e", js, json.dumps(bundle), str(Path(tmp) / "store")], cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)

    def test_r408_repeated_query_param_order_preserved(self) -> None:
        base = "https://" + "vendor.org/search"
        raw = base + "?sort=price&sort=date&utm_source=ads&filter=free"
        canon = canonicalize_url(raw)
        self.assertTrue(canon.endswith("/search?filter=free&sort=price&sort=date"))

    def test_r409_hostname_ipv4_ipv6_idn_ports_and_unicode(self) -> None:
        self.assertEqual(canonicalize_url("http://" + "127.0.0.1:80/api/"), "http://" + "127.0.0.1/api")
        self.assertEqual(canonicalize_url("https://" + "[::1]:443/v1/"), "https://" + "[::1]/v1")
        self.assertEqual(canonicalize_url("https://" + "vendor.org:8080/x"), "https://" + "vendor.org:8080/x")
        bad_urls = [
            "https:///path",
            "https://" + "a..b.org/x",
            "https://" + ".a.org/x",
            "https://" + "-bad.org/x",
            "https://" + "bad-.org/x",
            "https://" + "vendor.org:0/x",
            "https://" + "vendor.org:70000/x",
            "https://" + "bad host.org/x",
            "https://" + "\u200b\u200c.org/x",
        ]
        for u in bad_urls:
            with self.assertRaises(ValueError, msg=u):
                canonicalize_url(u)

    def test_r410_concurrent_multiprocess_dossier_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "shared-dossier.json"
            worker = "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from research_engine import write_dossier; write_dossier(Path(sys.argv[2]), {'writer': int(sys.argv[3]), 'items': list(range(50))})"
            procs = [subprocess.Popen([sys.executable, "-c", worker, str(ROOT / "research"), str(target), str(i)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(6)]
            for p in procs:
                _, err = p.communicate(timeout=15)
                self.assertEqual(p.returncode, 0, err)
            final_data = json.loads(target.read_text(encoding="utf-8"))
            self.assertIn(final_data["writer"], range(6))
            self.assertEqual(len(final_data["items"]), 50)
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])
            before = target.read_text(encoding="utf-8")
            with self.assertRaises(TypeError):
                write_dossier(target, {"bad": object()})
            self.assertEqual(target.read_text(encoding="utf-8"), before)
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

    def test_r411_validation_matrix_and_conflict_export_block(self) -> None:
        url = "https://" + "vendor.org/docs"
        base_src = {"url": url, "publisher": "Vendor", "type": "docs", "context": "Official docs", "snippets": [{"excerpt": "Exports up to 30 minutes monthly.", "locator": "sec#1"}]}
        for bad_snippets in (None, "text", ["bad-item"]):
            with self.assertRaises(ValueError):
                build_dossier(item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service", raw_sources=[{**base_src, "snippets": bad_snippets}], candidate_claims=[], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18")
        for bad_ev_ids in (None, "ev-123456789012", [123]):
            with self.assertRaises(ValueError):
                build_dossier(item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service", raw_sources=[base_src], candidate_claims=[{"category": "limit", "statement": "Valid statement", "evidenceIds": bad_ev_ids}], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18")
        with self.assertRaises(ValueError):
            build_dossier(item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service", raw_sources=[base_src], candidate_claims=[{"category": "limit", "statement": "Valid statement", "evidenceIds": [], "volatile": "yes"}], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18")
        with self.assertRaises(ValueError):
            build_dossier(item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service", raw_sources=[{**base_src, "publishedAt": "2026-02-30"}], candidate_claims=[], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18")
        dup = build_dossier(item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service", raw_sources=[base_src, base_src], candidate_claims=[{"category": "limit", "statement": "Unlinked claim", "evidenceIds": []}], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18")
        self.assertEqual(len(dup["sources"]), 1)
        self.assertEqual(len(dup["sourceConflicts"]), 0)
        self.assertEqual(dup["candidateClaims"][0]["status"], "pending")
        self.assertTrue(any("lacks linked Evidence" in g for g in dup["gaps"]))
        multi = build_dossier(item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service", raw_sources=[base_src, {**base_src, "publisher": "Mirror 1"}, {**base_src, "publisher": "Mirror 2"}], candidate_claims=[], fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18")
        self.assertEqual(len(multi["sourceConflicts"]), 2)
        with self.assertRaises(ValueError):
            export_store_bundle(multi)

    def test_r412_r413_r414_hostname_port_and_export_integrity(self) -> None:
        base = "https://" + "vendor.org"
        for bad_host in (
            "https://" + "999.999.999.999/docs",
            base + ":/path",
            base + "./path",
        ):
            with self.assertRaises(ValueError, msg=bad_host):
                canonicalize_url(bad_host)

        src = {
            "id": "src-111111111111",
            "url": base + "/docs",
            "publisher": "Vendor",
            "type": "docs",
            "publishedAt": None,
            "fetchedAt": "2026-12-18T12:00:00Z",
            "checkedAt": "2026-12-18T12:00:00Z",
            "context": "Official docs",
        }
        ev = {
            "id": "ev-111111111111",
            "sourceId": src["id"],
            "excerpt": "Free plan includes 30 export minutes.",
            "locator": "sec#1",
            "capturedAt": "2026-12-18T12:00:00Z",
        }
        clm = {
            "id": "clm-111111111111",
            "itemId": "item-ai-1",
            "category": "limit",
            "statement": "Free plan includes 30 export minutes.",
            "volatile": True,
            "reviewAfter": "2027-01-18",
            "status": "pending",
            "evidenceIds": [ev["id"]],
            "contradictingEvidenceIds": [],
        }
        valid = {
            "schemaVersion": "stage4-dossier-v1",
            "publishable": False,
            "item": {"id": "item-ai-1", "name": "Clip AI", "kind": "ai_service"},
            "sources": [src],
            "sourceConflicts": [],
            "evidence": [ev],
            "candidateClaims": [clm],
        }
        self.assertEqual(len(export_store_bundle(valid)["claims"]), 1)

        no_conflicts_field = dict(valid)
        del no_conflicts_field["sourceConflicts"]
        missing_item = dict(valid)
        del missing_item["item"]

        broken_cases = [
            {**valid, "candidateClaims": None},
            {**valid, "candidateClaims": ["not-an-object"]},
            missing_item,
            {**valid, "sources": [src, dict(src)]},
            {**valid, "evidence": [ev, dict(ev)]},
            {**valid, "evidence": [{**ev, "sourceId": "src-999999999999"}]},
            {**valid, "candidateClaims": [{**clm, "evidenceIds": ["ev-999999999999"]}]},
            {**valid, "candidateClaims": [{**clm, "status": "verified"}]},
            {**valid, "publishable": True},
            no_conflicts_field,
        ]
        for broken in broken_cases:
            with self.assertRaises(ValueError):
                export_store_bundle(broken)

    def test_r415_item_identity_and_unique_canonical_source_urls(self) -> None:
        base = "https://" + "vendor.org"
        src = {
            "id": "src-211111111111",
            "url": base + "/docs",
            "publisher": "Vendor",
            "type": "docs",
            "publishedAt": None,
            "fetchedAt": "2026-12-18T12:00:00Z",
            "checkedAt": "2026-12-18T12:00:00Z",
            "context": "Official docs",
        }
        ev = {
            "id": "ev-211111111111",
            "sourceId": src["id"],
            "excerpt": "Free plan includes 30 export minutes.",
            "locator": "sec#1",
            "capturedAt": "2026-12-18T12:00:00Z",
        }
        clm = {
            "id": "clm-211111111111",
            "itemId": "item-ai-1",
            "category": "limit",
            "statement": "Free plan includes 30 export minutes.",
            "volatile": True,
            "reviewAfter": "2027-01-18",
            "status": "pending",
            "evidenceIds": [ev["id"]],
            "contradictingEvidenceIds": [],
        }
        valid = {
            "schemaVersion": "stage4-dossier-v1",
            "publishable": False,
            "item": {"id": "item-ai-1", "name": "Clip AI", "kind": "ai_service"},
            "sources": [src],
            "sourceConflicts": [],
            "evidence": [ev],
            "candidateClaims": [clm],
        }
        exported = export_store_bundle(valid)
        self.assertEqual(len(exported["sources"]), 1)
        self.assertEqual(len(exported["claims"]), 1)

        item_no_id = {"name": "Clip AI", "kind": "ai_service"}
        item_no_name = {"id": "item-ai-1", "kind": "ai_service"}
        clm_no_item_id = dict(clm)
        del clm_no_item_id["itemId"]

        invalid_cases = [
            {**valid, "item": item_no_id},
            {**valid, "item": {**valid["item"], "id": "../bad"}},
            {**valid, "item": item_no_name},
            {**valid, "item": {**valid["item"], "kind": "unknown_kind"}},
            {**valid, "candidateClaims": [clm_no_item_id]},
            {**valid, "candidateClaims": [{**clm, "itemId": "item-other"}]},
            {**valid, "sources": [src, {**src, "id": "src-222222222222"}]},
            {**valid, "sources": [src, {**src, "id": "src-222222222223", "url": "HTTPS://" + "VENDOR.ORG:443/docs/"}]},
            {**valid, "sources": [src, {**src, "id": "src-222222222224", "url": base + "/docs/", "publisher": "Different Publisher"}]},
        ]
        for broken in invalid_cases:
            with self.assertRaises(ValueError):
                export_store_bundle(broken)

        # "tool" — допустимый вид (ALLOWED_ITEM_KINDS, значение по умолчанию в пайплайне).
        accepted = export_store_bundle({**valid, "item": {**valid["item"], "kind": "tool"}})
        self.assertEqual(len(accepted["sources"]), 1)


class UseCaseSemanticWorkflowTests(unittest.TestCase):
    """validate_use_case judges workflow steps via production semantic
    verifier (AUD-08): лексическое покрытие — не доказательство,
    вердикт claim не реиспользуется без явной привязки claim_id."""

    def _ev(self, supports: str, quote: str, claim_id: str = "c1") -> dict:
        return {"source_url": "https://vendor.org/guides", "source_type": "docs",
                "exact_quote": quote, "supports": supports, "claim_id": claim_id}

    @staticmethod
    def _verifier_double(statement: str, excerpt: str, url: str,
                         claim_id=None) -> str | None:
        """Stand-in production verifier: требует явной claim_id.

        entailed только если claim_id задан и значимые токены statement
        покрыты excerpt (тестовая double-модель). Без claim_id — None
        (не подтвердить связь).
        """
        if not claim_id:
            return None
        toks = {t for t in __import__("re").findall(
            r"[a-z0-9а-яё]{4,}", statement.lower())}
        ex = excerpt.lower()
        if not toks:
            return "inconclusive"
        return "entailed" if all(t in ex for t in toks) else "inconclusive"

    def test_strongly_grounded_workflow_is_supported(self) -> None:
        from research.use_case_agent import validate_use_case
        # exact_quote должен быть подстрокой page_text (проверка цитат по исходному тексту)
        pages = ["Подключите проект и выберите шаблон, затем запустите обработку видео".lower()]
        uc = {
            "problem": "Нужен быстрый рендер роликов",
            "workflow": [
                "Подключите проект и выберите шаблон",
                "Запустите обработку видео",
            ],
            "evidence": [
                self._ev("шаг подключения", "Подключите проект и выберите шаблон", "c1"),
                self._ev("шаг запуска", "запустите обработку видео", "c2"),
            ],
        }
        status, missing = validate_use_case(
            uc, pages, verifier=self._verifier_double)
        self.assertEqual(status, "supported")
        self.assertEqual(missing, [])

    def test_ungrounded_step_yields_partial_not_supported(self) -> None:
        from research.use_case_agent import validate_use_case
        pages = ["Подключите проект и выберите шаблон".lower()]
        uc = {
            "problem": "Нужен рендер",
            "workflow": [
                "Подключите проект и выберите шаблон",
                "Запустите облачный реаниматор стека на серверах",
            ],
            "evidence": [self._ev("шаг подключения", "Подключите проект и выберите шаблон")],
        }
        status, missing = validate_use_case(
            uc, pages, verifier=self._verifier_double)
        self.assertEqual(status, "partial")
        self.assertTrue(
            any(m.startswith("partial_workflow_1_of_2") for m in missing))
        self.assertTrue(any(m.startswith("step_not_supported")
                            for m in missing))

    def test_verdict_not_reused_without_claim_id(self) -> None:
        """AUD-08: без claim_id шаг не подтверждается (verdict чужого claim)."""
        from research.use_case_agent import validate_use_case
        pages = ["Подключите проект и выберите шаблон".lower()]
        uc = {
            "problem": "Нужен рендер",
            "workflow": ["Подключите проект и выберите шаблон"],
            # evidence без claim_id — связь не подтверждена.
            "evidence": [{"source_url": "https://vendor.org/guides",
                          "exact_quote": "Подключите проект и выберите шаблон"}],
        }
        status, missing = validate_use_case(
            uc, pages, verifier=self._verifier_double)
        self.assertEqual(status, "partial")
        self.assertTrue(any("claim_id_not_bound" in m for m in missing))

    def test_missing_problem_is_insufficient(self) -> None:
        from research.use_case_agent import validate_use_case
        uc = {"problem": "", "workflow": ["шаг"], "evidence": [self._ev("x", "Подключите проект")]}
        status, missing = validate_use_case(uc, ["Подключите проект"])
        self.assertEqual(status, "insufficient")
        self.assertIn("missing_problem", missing)


class EvidenceClassPropagationTests(unittest.TestCase):
    """A/B/C классификация должна проходить от источника до bundle без потери."""

    def _src(self, url: str, excerpt: str) -> list[dict]:
        return [{"url": url, "publisher": "Vendor", "type": "docs", "context": "Official page",
                 "snippets": [{"excerpt": excerpt, "locator": "sec#1"}]}]

    def test_gemini_mapping_caveat_is_experience(self) -> None:
        from research.gemini_pipeline import _evidence_class_for
        self.assertEqual(_evidence_class_for("caveat"), "experience")
        for cat in ("capability", "limit", "pricing", "audience", "alternative"):
            self.assertEqual(_evidence_class_for(cat), "fact")

    def test_build_dossier_and_bundle_preserve_evidence_class(self) -> None:
        url = canonicalize_url("https://vendor.org")
        excerpt = "Free tier includes 30 minutes per month."
        ev_id = stable_ev_id(url, "sec#1", excerpt)
        dossier = build_dossier(
            item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service",
            raw_sources=self._src(url, excerpt),
            candidate_claims=[
                {"category": "caveat", "statement": excerpt, "evidenceIds": [ev_id], "evidenceClass": "experience"},
                {"category": "limit", "statement": "A separate limit fact.", "evidenceIds": [ev_id], "evidenceClass": "fact"},
            ],
            fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18",
        )
        ec = {c["statement"]: c.get("evidenceClass") for c in dossier["candidateClaims"]}
        self.assertEqual(ec[excerpt], "experience")
        self.assertEqual(ec["A separate limit fact."], "fact")
        bundle = export_store_bundle(dossier)
        bundle_ec = {c["statement"]: c.get("evidenceClass") for c in bundle["claims"]}
        self.assertEqual(bundle_ec[excerpt], "experience")
        self.assertEqual(bundle_ec["A separate limit fact."], "fact")

    def test_build_dossier_rejects_invalid_evidence_class(self) -> None:
        url = canonicalize_url("https://vendor.org")
        excerpt = "Free tier includes 30 minutes per month."
        ev_id = stable_ev_id(url, "sec#1", excerpt)
        with self.assertRaises(ValueError):
            build_dossier(
                item_id="item-ai-1", item_name="Clip AI", item_kind="ai_service",
                raw_sources=self._src(url, excerpt),
                candidate_claims=[{"category": "limit", "statement": excerpt, "evidenceIds": [ev_id], "evidenceClass": "guess"}],
                fetched_at="2026-12-18T12:00:00Z", review_after="2027-01-18",
            )


if __name__ == "__main__":
    unittest.main()

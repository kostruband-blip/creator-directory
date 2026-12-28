"""Integration & regression tests for CHECK-10 audit fixes (Items 1–5).

Uses the REAL 17 saved Sago Mini World source materials (extracted read-only
from server-status b51bca7b0ec0f3414fc37851093b5d7383c2164b).
"""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from discovery.candidate_queue import CandidateQueue
from research import automatic_pipeline as ap
from research import gemini_pipeline as gp
from research.content_validator import EMPTY_CONTENT, SOFT_404, classify_page, detect_empty_content
from research.sitemap_discovery import CATEGORIES, Discovery, Robots
from research.use_case_agent import classify_alternative
from scripts.price_classifier import (
    classify_product_pipeline,
    classify_product_type,
    detect_price,
    resolve_item_kind,
    validate_category_for_profile,
)

REPO = Path(__file__).resolve().parents[1]
SAGO_FIXTURE = REPO / "tests" / "data" / "check10" / "sago-mini-world-source-materials.json"
KIDS_PROFILE = json.loads((REPO / "profiles" / "kids-products.json").read_text(encoding="utf-8-sig"))


class ExactFoldAndSagoMiniWorldTests(unittest.TestCase):
    def test_exact_fold_in_match_types_and_not_evidence(self):
        self.assertIn("exact_fold", gp._MATCH_TYPES)
        self.assertFalse(gp._is_evidence_match("exact_fold"))
        self.assertFalse(gp._is_evidence_match("fuzzy"))
        self.assertTrue(gp._is_evidence_match("exact"))
        self.assertTrue(gp._is_evidence_match("normalized_exact"))

    def test_missing_or_unknown_match_type_raises_diagnostic_error(self):
        counter = {k: 0 for k in gp._MATCH_TYPES}
        with self.assertRaises(ValueError) as ctx_none:
            gp._require_match_type(None, counter)
        self.assertIn("producer=", str(ctx_none.exception))
        self.assertIn("consumer=", str(ctx_none.exception))
        with self.assertRaises(ValueError) as ctx_false:
            gp._require_match_type(False, counter)
        self.assertIn("producer=", str(ctx_false.exception))
        with self.assertRaises(ValueError) as ctx_bad:
            gp._require_match_type("unknown_mode", counter)
        self.assertIn("unknown_mode", str(ctx_bad.exception))

    def test_sago_mini_world_17_real_materials_produce_stage4_dossier(self):
        materials = json.loads(SAGO_FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(len(materials), 17)
        pages = []
        for m in materials:
            p = dict(m)
            p["usable"] = True
            p["content_status"] = "valid_content"
            pages.append(p)
        # Real smart-quote phrase from our-story (material index 4) queried with ASCII apostrophe -> triggers exact_fold.
        our_story = materials[4]
        self.assertIn("We’re a team of designers", our_story["text"])
        fold_quote = "We're a team of designers, developers, thinkers, doers"
        # Real exact phrase from homepage (material index 0).
        home = materials[0]
        exact_quote = "Kids Toys & Toddler Apps | Sago Mini"
        self.assertIn(exact_quote, home["text"])

        def fake_ask_pass(p_mat, p_cat, p_foc, name, item_id="", raw_dir=None):
            if p_cat == "capability":
                return ({
                    "claims": [
                        {
                            "category": "capability",
                            "statement": "Sago Mini is built by a team of designers and developers.",
                            "source_url": our_story["url"],
                            "quote": fold_quote,
                            "volatile": False,
                        },
                        {
                            "category": "capability",
                            "statement": "Sago Mini offers kids toys and toddler apps.",
                            "source_url": home["url"],
                            "quote": exact_quote,
                            "volatile": False,
                        },
                    ]
                }, {"model": "mock"})
            return ({"claims": []}, {"model": "mock"})

        with tempfile.TemporaryDirectory() as tmp:
            os.environ["MC_DATA"] = tmp
            os.environ["MC_PROFILE"] = "kids-products"
            try:
                q_path = Path(tmp) / "discovery" / "queue.json"
                q = CandidateQueue(q_path)
                q.enqueue(
                    url="https://sagomini.com/",
                    name="Sago Mini World",
                    origin="test",
                    discovered_data={"source_record": {"id": "sago-mini-world", "name": "Sago Mini World"}},
                )
                with mock.patch.object(gp, "CandidateQueue", return_value=q), \
                     mock.patch.object(gp, "_collect_run_pages", return_value=(pages, materials, [], [])), \
                     mock.patch.object(gp, "_ask_pass", side_effect=fake_ask_pass):
                    rc = gp.process_one()
                self.assertEqual(rc, 0)
                runs = list((Path(tmp) / "research" / "sago-mini-world" / "gemini-runs").iterdir())
                self.assertEqual(len(runs), 1)
                run_dir = runs[0]
                report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
                self.assertGreaterEqual(report["quote_match_types"]["exact_fold"], 1)
                self.assertGreaterEqual(report["quote_match_types"]["exact"], 1)
                dossier = json.loads((run_dir / "stage4-dossier.json").read_text(encoding="utf-8"))
                self.assertIn("schemaVersion", dossier)
                self.assertIn("item", dossier)
                self.assertEqual(dossier["item"]["id"], "sago-mini-world")
                self.assertIn("sources", dossier)
                self.assertIn("evidence", dossier)
                self.assertIn("candidateClaims", dossier)
                self.assertGreaterEqual(len(dossier["evidence"]), 1)
                self.assertGreaterEqual(len(dossier["candidateClaims"]), 1)
                # exact_fold claim must NOT be promoted into dossier evidence.
                self.assertFalse(any(fold_quote in str(c.get("statement", "")) for c in dossier["candidateClaims"]))
            finally:
                os.environ.pop("MC_DATA", None)
                os.environ.pop("MC_PROFILE", None)


class DiscoveryProfileFallbackRegistryProvenanceTests(unittest.TestCase):
    def test_deterministic_url_id_and_registry_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            d1 = Discovery(Path(tmp1), "run-fixed", "https://example.org/", KIDS_PROFILE, fetch=lambda *a, **k: {})
            d1.add("https://example.org/pricing", "sitemap_index", "https://example.org/sitemap.xml", "https://example.org/sitemap.xml")
            d1.add("https://example.org/about", "html_internal_link", "https://example.org/")
            d1.add("https://example.org/pricing#plans", "html_internal_link", "https://example.org/")
            d1.finish("done")

            d2 = Discovery(Path(tmp2), "run-fixed", "https://example.org/", KIDS_PROFILE, fetch=lambda *a, **k: {})
            d2.add("https://example.org/about", "html_internal_link", "https://example.org/")
            d2.add("https://example.org/pricing", "sitemap_index", "https://example.org/sitemap.xml", "https://example.org/sitemap.xml")
            d2.finish("done")

            r1 = json.loads((Path(tmp1) / "url-registry.json").read_text(encoding="utf-8"))
            r2 = json.loads((Path(tmp2) / "url-registry.json").read_text(encoding="utf-8"))
            ids1 = {e["normalized_url"]: e["url_id"] for e in r1["entries"]}
            ids2 = {e["normalized_url"]: e["url_id"] for e in r2["entries"]}
            self.assertEqual(ids1, ids2)

            pricing_entry = next(e for e in r1["entries"] if e["normalized_url"].endswith("/pricing"))
            self.assertGreaterEqual(len(pricing_entry["discovery_sources"]), 2)
            for src in pricing_entry["discovery_sources"]:
                self.assertIn("discovery_method", src)
                self.assertIn("discovery_source_url", src)
                self.assertIn("source_sitemap_url", src)
                self.assertIn("discovery_seq", src)

            manifest = json.loads((Path(tmp1) / "discovery-manifest.json").read_text(encoding="utf-8"))
            self.assertIn("url-registry.json", manifest["files"])
            self.assertIn("discovery-files.json", manifest["files"])

    def test_profile_paths_fallback_only_for_uncovered_categories_no_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Discovery(Path(tmp), "run-fb", "https://example.org/", KIDS_PROFILE, fetch=lambda *a, **k: {})
            # Cover pricing & limit via sitemap discovery; leave other categories uncovered.
            d.add("https://example.org/pricing", "robots_sitemap", "https://example.org/robots.txt", "https://example.org/sitemap.xml")
            diag = d.apply_profile_path_fallback(["/pricing", "/faq", "/about", "/help"], "https://example.org/")
            self.assertIn("https://example.org/pricing", diag["skipped_existing_urls"])
            added_urls = [x["url"] for x in diag["added_urls"]]
            self.assertNotIn("https://example.org/pricing", added_urls)
            self.assertTrue(any(u.endswith("/about") for u in added_urls))
            d.finish("done")

    def test_provenance_distinguishes_null_from_missing(self):
        page = {
            "url_id": "abc",
            "discovery_method": "initial_url",
            "source_sitemap_url": None,
            "source_origin": "https://example.org",
            "request_id": "req-1",
            "run_id": "run-1",
            "final_url": "https://example.org/",
            "target_http_status": 200,
            "proxy_http_status": None,
            "content_status": "valid_content",
        }
        prov = gp._build_provenance(page, "official")
        self.assertIsNone(prov["source_sitemap_url"])
        self.assertIsNone(prov["proxy_http_status"])
        audited_ok = gp.audit_provenance_fields(prov)
        self.assertIsNone(audited_ok["source_sitemap_url"])
        partial = {k: v for k, v in prov.items() if k != "source_sitemap_url"}
        audited_missing = gp.audit_provenance_fields(partial)
        self.assertEqual(audited_missing["source_sitemap_url"], "MISSING")


class DailyIndexEmptyContentRobotsTests(unittest.TestCase):
    def test_daily_http_index_full_sha_and_filtered_headers(self):
        body = b"hello world"
        digest = hashlib.sha256(body).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            daily = Path(tmp) / "2026-12-28"
            row = ap.append_daily_http_index(daily, {
                "request_id": "req-1",
                "run_id": "run-1",
                "requested_url": "https://example.org/",
                "final_url": "https://example.org/",
                "http_status": 200,
                "target_http_status": 200,
                "proxy_http_status": None,
                "content_status": "valid_content",
                "bytes": len(body),
                "sha256": digest,
                "body_file": "/tmp/foo.body",
                "headers": {
                    "Content-Type": "text/html",
                    "Set-Cookie": "sid=secret",
                    "Cookie": "a=b",
                    "Authorization": "Bearer secret",
                    "X-API-Token": "tok123",
                },
            })
            self.assertEqual(len(row["sha256"]), 64)
            self.assertEqual(row["headers"], {"Content-Type": "text/html"})
            with self.assertRaises(ValueError):
                ap.append_daily_http_index(daily, {"sha256": digest[:12]})

    def test_proxy_warning_404_and_brainpop_empty_content(self):
        warn_page = {
            "text": "Warning: Target URL returned error 404: Not Found\nSome long text " * 20,
            "raw_text": "Warning: Target URL returned error 404: Not Found\n",
            "target_http_status": 200,
            "proxy_http_status": None,
        }
        res_warn = classify_page(warn_page)
        self.assertFalse(res_warn["usable"])
        self.assertEqual(res_warn["content_status"], SOFT_404)

        bp_page = {
            "text": "BrainPOP JR Loading...",
            "html": '<html><head><title>BrainPOP Jr</title></head><body><div id="root">BrainPOP JR Loading...</div><script src="app.js"></script></body></html>',
            "raw_bytes": b"x" * 86652,
            "target_http_status": 200,
            "proxy_http_status": None,
        }
        signals = detect_empty_content(bp_page)
        self.assertTrue(signals["is_empty"])
        self.assertTrue(signals["js_only_shell"])
        self.assertTrue(signals["html_heavy_empty_text"])
        cls = classify_page(bp_page)
        self.assertFalse(cls["usable"])
        self.assertEqual(cls["content_status"], EMPTY_CONTENT)
        self.assertIn("empty_content_signals", cls)

    def test_fetch_page_fallback_has_distinct_request_id_and_parent_request_id(self):
        def fake_direct(url, request_id="", **kwargs):
            return {
                "url": url, "requested_url": url, "final_url": url,
                "http_status": 200, "target_http_status": 200,
                "content_type": "text/html",
                "text": "BrainPOP JR Loading...",
                "html": '<div id="root">BrainPOP JR Loading...</div><script></script>',
                "raw_bytes": b"<html>" + b"x" * 20000 + b"</html>",
                "response_headers": {"Content-Type": "text/html"},
            }

        def fake_fb(url, request_id=""):
            txt = "Final URL: https://jr.brainpop.com/\nMarkdown Content:\n" + ("Substantive kids educational content. " * 40)
            obj = ap.HTTPText(txt, txt.encode("utf-8"), 200, {"Content-Type": "text/plain"})
            obj.charset = "utf-8"
            return obj

        with mock.patch.object(ap, "_fetch_page_direct", side_effect=fake_direct), \
             mock.patch.object(ap, "_jina_fallback_raw", side_effect=fake_fb):
            pg = ap.fetch_page("https://jr.brainpop.com/", request_id="parent-rid-1")
        self.assertEqual(pg["via"], "fallback")
        # Each HTTP attempt MUST carry its own unique request_id linked via parent_request_id / root_request_id.
        self.assertNotEqual(pg["request_id"], "parent-rid-1")
        self.assertEqual(pg["parent_request_id"], "parent-rid-1")
        self.assertEqual(pg["root_request_id"], "parent-rid-1")
        self.assertEqual(pg["attempt_request_id"], pg["request_id"])
        self.assertEqual(len(pg["_attempt_pages"]), 2)
        direct_attempt, fb_attempt = pg["_attempt_pages"]
        self.assertEqual(direct_attempt["via"], "direct")
        self.assertEqual(direct_attempt["request_id"], "parent-rid-1")
        self.assertIsNone(direct_attempt["parent_request_id"])
        self.assertEqual(fb_attempt["via"], "fallback")
        self.assertNotEqual(fb_attempt["request_id"], direct_attempt["request_id"])
        self.assertEqual(fb_attempt["parent_request_id"], direct_attempt["request_id"])
        self.assertEqual(fb_attempt["root_request_id"], "parent-rid-1")

    def test_daily_http_index_written_without_optional_env_and_failure_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_data = os.environ.get("MC_DATA")
            old_daily = os.environ.pop("MC_RAW_HTTP_DAILY_DIR", None)
            os.environ["MC_DATA"] = tmp
            try:
                page = {
                    "requested_url": "https://example.org/",
                    "final_url": "https://example.org/",
                    "via": "direct",
                    "http_status": 200,
                    "target_http_status": 200,
                    "proxy_http_status": None,
                    "content_status": "valid_content",
                    "raw_bytes": b"<html><body>ok</body></html>",
                    "response_headers": {"Content-Type": "text/html", "Set-Cookie": "sid=secret"},
                    "received_at": "2026-12-28T12:00:00Z",
                }
                rec = ap._write_raw_http(Path(tmp) / "run", "req-default-1", page, "received", "run-1")
                self.assertTrue(rec["daily_index_saved"])
                daily_idx = Path(tmp) / "raw-http" / "2026-12-28" / "index.jsonl"
                self.assertTrue(daily_idx.is_file())
                lines = [json.loads(l) for l in daily_idx.read_text(encoding="utf-8").splitlines() if l.strip()]
                self.assertEqual(len(lines), 1)
                self.assertEqual(len(lines[0]["sha256"]), 64)
                self.assertEqual(lines[0]["headers"], {"Content-Type": "text/html"})
                self.assertEqual(lines[0]["request_id"], "req-default-1")
                self.assertEqual(lines[0]["root_request_id"], "req-default-1")

                # When daily index directory cannot be created (path is a regular file), error MUST NOT be silently ignored.
                blocker = Path(tmp) / "blocker-file"
                blocker.write_text("not a dir", encoding="utf-8")
                os.environ["MC_RAW_HTTP_DAILY_DIR"] = str(blocker)
                with self.assertRaises(OSError):
                    ap._write_raw_http(Path(tmp) / "run2", "req-fail-1", page, "received", "run-2")
                res_err = ap.write_raw_http(Path(tmp) / "run3", "req-fail-2", page, "received", "run-3")
                self.assertFalse(res_err["daily_index_saved"])
                self.assertEqual(res_err.get("save_error"), "filesystem_error")
            finally:
                if old_data is not None:
                    os.environ["MC_DATA"] = old_data
                else:
                    os.environ.pop("MC_DATA", None)
                if old_daily is not None:
                    os.environ["MC_RAW_HTTP_DAILY_DIR"] = old_daily
                else:
                    os.environ.pop("MC_RAW_HTTP_DAILY_DIR", None)

    def test_unwrap_proxy_prefix_prevents_double_wrapping(self):
        self.assertEqual(
            ap._unwrap_proxy_prefix("https://r.jina.ai/https://r.jina.ai/https://jr.brainpop.com/about"),
            "https://jr.brainpop.com/about",
        )

    def test_robots_state_table_and_panda_tree_rules(self):
        r_partial = Robots(
            "User-agent: *\nX-Custom-Header: magic\nBROKEN LINE WITHOUT COLON\nDisallow: /private/\nAllow: /public/\n",
            "MegaCatalog-v2-ResearchCollector/1.0",
        )
        self.assertEqual(r_partial.parse_status, "partial")
        self.assertTrue(r_partial.warnings)
        self.assertTrue(r_partial.unknown_directives)
        self.assertFalse(r_partial.allowed("https://www.pandatree.com/private/secret"))
        self.assertTrue(r_partial.allowed("https://www.pandatree.com/public/info"))

        r_bad = Robots("not valid robots syntax\nstill broken\n", "MegaCatalog-v2-ResearchCollector/1.0")
        self.assertEqual(r_bad.parse_status, "malformed")

        with tempfile.TemporaryDirectory() as tmp:
            def net_err(url, **kw):
                raise ConnectionError("network down")
            d_err = Discovery(Path(tmp), "run-net", "https://www.pandatree.com/", KIDS_PROFILE, fetch=net_err)
            parser, state = d_err.load_robots("https://www.pandatree.com")
            self.assertIsNone(parser)
            self.assertEqual(state, "unknown")
            self.assertNotEqual(state, "missing_no_rules")
            self.assertEqual(d_err.files[-1]["robots_state"], "network_error")
            self.assertTrue(d_err.files[-1]["warnings"])
            self.assertFalse(d_err.allowed("https://www.pandatree.com/"))
            d_err.finish("done")


class CuriousUniverseClassificationTests(unittest.TestCase):
    def test_non_product_free_mentions_never_produce_free(self):
        facts = [
            {"category": "pricing", "evidenceClass": "fact", "semantic_verdict": "entailed",
             "quote": "Free UK Mainland delivery on orders over £20", "statement": "Free delivery over £20"},
            {"category": "pricing", "evidenceClass": "fact", "semantic_verdict": "entailed",
             "quote": "Get first dibs on exclusive offers, free giveaways and more!", "statement": "Newsletter free giveaways"},
            {"category": "pricing", "evidenceClass": "fact", "semantic_verdict": "entailed",
             "quote": "benefit from exclusive special offers, free express shipping and more!", "statement": "Free express shipping for club"},
        ]
        self.assertEqual(detect_price({"slug": "curious-universe"}, facts), "unknown")

    def test_curious_universe_ordered_pipeline(self):
        raw = {
            "slug": "curious-universe",
            "name": "Curious Universe",
            "editorial": {"lead": "Creative craft kits and activity kits for kids including lip balms, body scrubs and paint your own rocks."},
        }
        facts = [
            {"category": "capability", "evidenceClass": "fact", "semantic_verdict": "entailed",
             "quote": "Paint your own galaxy rocks craft kit for kids", "statement": "Physical craft kits for children"},
            {"category": "pricing", "evidenceClass": "fact", "semantic_verdict": "entailed",
             "quote": "Free UK Mainland delivery on orders over £20", "statement": "Delivery policy"},
        ]
        res = classify_product_pipeline(raw, facts, profile_tabs=KIDS_PROFILE["storefront"]["tabs"], category="toys")
        self.assertEqual(res["product_type"], "physical_product")
        self.assertNotEqual(res["kind"], "ai_service")
        self.assertEqual(res["kind"], "tool")
        self.assertEqual(res["price"], "unknown")
        self.assertTrue(res["category_check"]["valid"])
        self.assertTrue(res["ok"])
        bad_cat = validate_category_for_profile("shorts", KIDS_PROFILE["storefront"]["tabs"], stage="export")
        self.assertFalse(bad_cat["valid"])

    def test_conflicting_product_type_fails_closed_to_unknown(self):
        res = classify_product_type(
            {"name": "Hybrid"},
            [{"statement": "craft kits for kids and ai generator tool", "quote": "craft kits ai generator"}],
        )
        self.assertEqual(res["product_type"], "unknown")
        self.assertTrue(res["conflict"])

    def test_curious_universe_end_to_end_real_materials_to_final_card(self):
        """Full chain on the 20 REAL Curious Universe materials from b51bca7b:
        source-materials -> claims -> intermediate report/dossier -> export JSON -> build-full-cards.py -> HTML card.
        """
        import subprocess
        import sys
        cu_dir = REPO / "tests" / "data" / "check10" / "curious-universe"
        materials = json.loads((cu_dir / "source-materials.json").read_text(encoding="utf-8"))
        self.assertEqual(len(materials), 20)
        pages = [{**m, "usable": True, "content_status": "valid_content"} for m in materials]
        home = materials[0]
        kit = materials[1]
        kit_quote = "Zap! Extra Paint Your Own Galaxy Rocks"
        giveaway_quote = "Get first dibs on exclusive offers, free giveaways and more!"
        delivery_quote = "Free UK Mainland Delivery On all orders over £20"
        shipping_quote = "benefit from exclusive special offers, free express shipping and more!"
        self.assertIn(kit_quote, kit["text"])
        self.assertIn("free giveaways", home["text"].lower())
        self.assertIn("Free UK Mainland Delivery On all orders over £20", home["text"])
        self.assertIn(shipping_quote, home["text"])

        def fake_ask_pass(p_mat, p_cat, p_foc, name, item_id="", raw_dir=None):
            if p_cat == "capability":
                return ({
                    "claims": [{
                        "category": "capability",
                        "statement": "Curious Universe sells physical craft kits such as Zap! Extra Paint Your Own Galaxy Rocks.",
                        "source_url": kit["url"],
                        "quote": kit_quote,
                        "volatile": False,
                    }]
                }, {"model": "mock"})
            if p_cat == "pricing":
                return ({
                    "claims": [
                        {
                            "category": "pricing",
                            "statement": "Newsletter signup mentions free giveaways.",
                            "source_url": home["url"],
                            "quote": giveaway_quote,
                            "volatile": False,
                        },
                        {
                            "category": "pricing",
                            "statement": "Free UK Mainland Delivery applies on orders over £20.",
                            "source_url": home["url"],
                            "quote": delivery_quote,
                            "volatile": False,
                        },
                        {
                            "category": "pricing",
                            "statement": "Curious Club mentions free express shipping.",
                            "source_url": home["url"],
                            "quote": shipping_quote,
                            "volatile": False,
                        },
                    ]
                }, {"model": "mock"})
            return ({"claims": []}, {"model": "mock"})

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env_patch = {"MC_DATA": tmp, "MC_PROFILE": "kids-products", "MC_EXPORTS_DIR": str(tmp_path / "exports")}
            with mock.patch.dict(os.environ, env_patch, clear=False):
                q_path = tmp_path / "discovery" / "queue.json"
                q = CandidateQueue(q_path)
                q.enqueue(
                    url="https://www.curiousuniverse.co.uk/",
                    name="Curious Universe",
                    origin="test",
                    discovered_data={"source_record": {"id": "curious-universe", "name": "Curious Universe"}},
                )
                with mock.patch.object(gp, "CandidateQueue", return_value=q), \
                     mock.patch.object(gp, "_collect_run_pages", return_value=(pages, materials, [], [])), \
                     mock.patch.object(gp, "_ask_pass", side_effect=fake_ask_pass):
                    rc = gp.process_one()
                self.assertEqual(rc, 0)

                run_dir = next((tmp_path / "research" / "curious-universe" / "gemini-runs").iterdir())
                report_text = (run_dir / "report.json").read_text(encoding="utf-8")
                dossier_text = (run_dir / "stage4-dossier.json").read_text(encoding="utf-8")
                dossier = json.loads(dossier_text)

                # Intermediate artifacts: physical goods -> kind="tool" (!= "ai_service"), no "Shorts и нарезка".
                self.assertEqual(dossier["item"]["kind"], "tool")
                self.assertNotEqual(dossier["item"]["kind"], "ai_service")
                self.assertNotIn("Shorts и нарезка", report_text)
                self.assertNotIn("Shorts и нарезка", dossier_text)

                # Build intermediate export JSON using verified dossier facts.
                facts = []
                ev_by_id = {e["id"]: e for e in dossier["evidence"]}
                src_by_id = {s["id"]: s for s in dossier["sources"]}
                for clm in dossier["candidateClaims"]:
                    ev = ev_by_id.get((clm.get("evidenceIds") or [""])[0], {})
                    src = src_by_id.get(ev.get("sourceId"), {})
                    facts.append({
                        "id": clm["id"],
                        "category": clm["category"],
                        "statement": clm["statement"],
                        "quote": ev.get("excerpt", ""),
                        "excerpt": ev.get("excerpt", ""),
                        "url": src.get("url", ""),
                        "sourceUrl": src.get("url", ""),
                        "evidenceClass": "fact",
                        "semantic_verdict": "entailed",
                    })
                self.assertGreaterEqual(len(facts), 1)
                pipeline_res = classify_product_pipeline(
                    {"slug": "curious-universe", "name": "Curious Universe", "kind": dossier["item"]["kind"]},
                    facts,
                    profile_tabs=KIDS_PROFILE["storefront"]["tabs"],
                    category="toys",
                )
                self.assertEqual(pipeline_res["product_type"], "physical_product")
                self.assertEqual(pipeline_res["kind"], "tool")
                self.assertEqual(pipeline_res["price"], "unknown")
                self.assertTrue(pipeline_res["category_check"]["valid"])

                exports_dir = tmp_path / "exports"
                exports_dir.mkdir(parents=True, exist_ok=True)
                export_item = {
                    "slug": "curious-universe",
                    "name": "Curious Universe",
                    "kind": dossier["item"]["kind"],
                    "category": "toys",
                    "runId": run_dir.name,
                    "evaluatedAt": "2026-12-28T20:07:13Z",
                    "editorial": {
                        "lead": "Creative craft kits and activity kits for kids including paint your own galaxy rocks.",
                    },
                    "facts": facts,
                    "sources": [{"type": s["type"], "publisher": s["publisher"], "url": s["url"]} for s in dossier["sources"]],
                }
                export_text = json.dumps({"approvedCount": 0, "items": [export_item]}, ensure_ascii=False, indent=2)
                self.assertNotIn("Shorts и нарезка", export_text)
                (exports_dir / "auto-approved-dataset.json").write_text(export_text, encoding="utf-8")

                # Execute REAL scripts/build-full-cards.py under MC_PROFILE=kids-products.
                run_env = {
                    **os.environ,
                    "MC_ROOT": str(REPO),
                    "MC_DATA": tmp,
                    "MC_PROFILE": "kids-products",
                    "MC_EXPORTS_DIR": str(exports_dir),
                    "MC_SITE_ORIGIN": "https://example.org",
                    "PYTHONPATH": str(REPO),
                }
                proc = subprocess.run(
                    [sys.executable, str(REPO / "scripts" / "build-full-cards.py")],
                    cwd=str(REPO),
                    env=run_env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(proc.returncode, 0, f"build-full-cards failed: {proc.stderr}\n{proc.stdout}")

                card_paths = [
                    exports_dir / "site-live" / "ru" / "items" / "curious-universe" / "index.html",
                    exports_dir / "site-live" / "uk" / "items" / "curious-universe" / "index.html",
                    exports_dir / "site-live" / "en" / "items" / "curious-universe" / "index.html",
                ]
                index_paths = [
                    exports_dir / "site-live" / "index.html",
                    exports_dir / "site-live" / "ru" / "index.html",
                    exports_dir / "site-live" / "uk" / "index.html",
                    exports_dir / "site-live" / "en" / "index.html",
                ]
                for cp in card_paths:
                    self.assertTrue(cp.is_file(), f"missing card html: {cp}")
                    html = cp.read_text(encoding="utf-8")
                    self.assertNotIn("Shorts и нарезка", html, f"'Shorts и нарезка' leaked into {cp}")
                    self.assertNotIn('data-cat="shorts"', html, f"shorts category leaked into {cp}")
                    self.assertIn("Curious Universe", html)
                    self.assertNotIn("Бесплатно", html)
                for ip in index_paths:
                    self.assertTrue(ip.is_file(), f"missing index html: {ip}")
                    html = ip.read_text(encoding="utf-8")
                    self.assertNotIn("Shorts и нарезка", html, f"'Shorts и нарезка' leaked into {ip}")
                    self.assertNotIn('data-cat="shorts"', html, f"shorts category leaked into {ip}")
                self.assertIn('data-cat="toys"', (exports_dir / "site-live" / "ru" / "index.html").read_text(encoding="utf-8"))


class AlternativeEvidenceSchemaTests(unittest.TestCase):
    def test_no_hardcoded_brands_and_structured_decision_fields(self):
        # Without explicit official ownership statement, even Piknik / Sago Mini / Toca Boca
        # are NOT rejected via hardcoded brand lists; marked independence_unverified.
        res = classify_alternative(
            {"name": "Toca Boca", "exact_quote": "Toca Boca is included with Piknik subscription", "source_url": "https://sagomini.com/"},
            "Sago Mini World",
            "Sago Mini",
            {"https://sagomini.com/": "Toca Boca is included with Piknik subscription."},
            source_checked_at={"https://sagomini.com/": "2026-12-28T20:08:35Z"},
        )
        self.assertEqual(res["diagnostic_basis"], "independence_unverified")
        self.assertEqual(res["checked_at"], "2026-12-28T20:08:35Z")
        self.assertEqual(res["final_decision"], "pending_review")
        self.assertNotEqual(res["diagnostic_basis"], "same_company_product")

    def test_explicit_same_company_evidence_with_separate_final_decision(self):
        text = "AlphaKid is a product of ParentCo. BetaKid is a product of ParentCo."
        res = classify_alternative(
            {"name": "BetaKid", "exact_quote": "BetaKid is a product of ParentCo", "source_url": "https://alphakid.example/about"},
            "AlphaKid",
            "AlphaKid",
            {"https://alphakid.example/about": text},
            source_checked_at={"https://alphakid.example/about": "2026-12-28T10:00:00Z"},
        )
        self.assertEqual(res["diagnostic_basis"], "same_company_product")
        self.assertEqual(res["relationship_type"], "same_company_product")
        self.assertEqual(res["final_decision"], "exclude")
        self.assertEqual(res["checked_at"], "2026-12-28T10:00:00Z")
        self.assertTrue(res["relationship_evidence"])


if __name__ == "__main__":
    unittest.main()

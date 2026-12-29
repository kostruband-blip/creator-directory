"""CHECK-08 regressions on production functions with mocked urllib transport.

Not a live crawl; model calls are either forbidden or mocked. No paid APIs.
"""
import hashlib
import io
import os
import json
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest import mock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research import automatic_pipeline as ap, gemini_pipeline as gp
from research.content_validator import classify_page
from research.source_materials import load_run_materials
from research.use_case_agent import classify_alternative

URL = "https://product.example/about"
TEXT = "The product provides documented educational tools and exercises for families. " * 35


class Response(io.BytesIO):
    def __init__(self, body, url=URL, status=200, content_type="text/plain; charset=utf-8"):
        super().__init__(body)
        self.status, self.url = status, url
        self.headers = Message()
        self.headers["Content-Type"] = content_type
        self.headers["Set-Cookie"] = "session=must-not-persist"
        self.headers["Authorization"] = "Bearer must-not-persist"
        self.headers["X-API-Key"] = "must-not-persist"
        self.headers["Content-Length"] = str(len(body))

    def geturl(self):
        return self.url


class FlowTests(unittest.TestCase):
    def setUp(self):
        # This suite's historical transport fixtures contain no robots/XML.
        # Keep exercising the unchanged legacy/proxy path and all old evidence
        # assertions. Enabled discovery is covered by test_sitemap_discovery.
        patcher = mock.patch.dict(os.environ, {"MC_SITEMAP_DISCOVERY": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def proxy(self, text=TEXT):
        return "URL Source: " + URL + "\n" + text

    def transport(self, direct_status=404, body=None):
        if body is None:
            body = self.proxy("Warning: Target URL returned error 404: Not Found\nMarkdown Content:\n"+TEXT)
        def request(req, **kwargs):
            if req.full_url.startswith("https://r.jina.ai/"):
                return Response(body.encode(), req.full_url)
            if isinstance(direct_status, Exception):
                raise direct_status
            raise urllib.error.HTTPError(URL, direct_status, "error", Message(), io.BytesIO(b"direct error bytes"))
        return mock.patch("urllib.request.urlopen", side_effect=request)

    def collect(self, root, direct=404, body=None):
        with self.transport(direct, body), mock.patch.object(gp, "_collect_candidate_urls", return_value=[URL]):
            return gp._collect_run_pages({"candidate_id":"candidate","url":URL}, {"id":"item"}, root, root.name)

    def test_full_process_404_warning_excludes_material_before_claims(self):
        class Queue:
            def claim_next(self):
                return {"candidate_id":"candidate", "name":"Product", "url":URL,
                        "discovered_data":{"source_record":{"id":"product"}}}
            def set_status(self, *args, **kwargs):
                pass
        with tempfile.TemporaryDirectory() as directory:
            with self.transport(), mock.patch.object(gp,"CandidateQueue",return_value=Queue()), \
                 mock.patch.object(gp,"app_data_root",return_value=Path(directory)), \
                 mock.patch.object(gp,"_collect_candidate_urls",return_value=[URL]), \
                 mock.patch.object(gp,"_ask_pass") as extract, \
                 mock.patch.object(gp,"_match_claim_spans") as quote_check:
                self.assertEqual(gp.process_one(),1)
                extract.assert_not_called()
                quote_check.assert_not_called()
            root = next((Path(directory)/"product/gemini-runs").iterdir())
            report = json.loads((root/"report.json").read_text())
            self.assertEqual(report["fetch_summary"]["soft_404"],1)
            self.assertEqual(report["claims_accepted_after_exact_quote_check"],0)
            self.assertEqual(json.loads((root/"source-materials.json").read_text()),[])
            rejected = json.loads((root/"rejected-source-materials.json").read_text())
            self.assertEqual(len(rejected),1)
            result = report["fetch_results"][0]
            self.assertEqual((result["target_http_status"],result["proxy_http_status"]),(404,200))
            self.assertEqual(result["content_status"],"soft_404")
            self.assertFalse(result["usable"])
            self.assertEqual(result["final_url"],URL)
            self.assertEqual(result["request_id"],rejected[0]["request_id"])
            records = [json.loads(line) for line in (root/"raw-http/index.jsonl").read_text().splitlines()]
            self.assertEqual(len(records),2)
            self.assertEqual([r["http_status"] for r in records],[404,200])
            self.assertNotEqual(records[0]["request_id"],records[1]["request_id"])
            self.assertEqual(records[1]["parent_request_id"],records[0]["request_id"])
            self.assertEqual(records[1]["request_id"],result["request_id"])
            for record in records:
                self.assertEqual(record["root_request_id"],records[0]["request_id"])
                self.assertEqual(record["run_id"],root.name)
                data=Path(record["body_file"]).read_bytes()
                self.assertRegex(record["sha256"],r"^[0-9a-f]{64}$")
                self.assertEqual(hashlib.sha256(data).hexdigest(),record["sha256"])
                self.assertEqual(len(data),record["bytes"])
                self.assertIsInstance(record["headers"],dict)
                self.assertNotIn("must-not-persist",json.dumps(record))
            self.assertEqual((root/"raw-http/index.jsonl").read_bytes(),(root/"raw-http/raw-http-manifest.jsonl").read_bytes())

    def test_proxy_warning_without_known_target_status_is_soft404(self):
        with tempfile.TemporaryDirectory() as d:
            pages,materials,results,_=self.collect(Path(d),urllib.error.URLError("connection lost"))
            self.assertFalse(pages)
            self.assertFalse(materials)
            self.assertIsNone(results[0]["target_http_status"])
            self.assertEqual(results[0]["content_status"],"soft_404")

    def test_403_valid_proxy_body_is_allowed_and_traceable(self):
        with tempfile.TemporaryDirectory() as d:
            pages,materials,results,_=self.collect(Path(d),403,self.proxy("Markdown Content:\n"+TEXT))
            self.assertEqual(len(pages),1)
            self.assertEqual((materials[0]["target_http_status"],materials[0]["proxy_http_status"]),(403,200))
            for key in ("request_id","run_id","final_url","raw_http","content_status","usable"):
                self.assertEqual(results[0][key],materials[0][key])
            valid,rejected=load_run_materials(Path(d))
            self.assertEqual(len(valid),1)
            self.assertEqual(rejected,[])

    def test_403_proxy_captcha_is_not_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            pages,materials,results,_=self.collect(Path(d),403,self.proxy("Markdown Content:\nCAPTCHA verify you are human. "+TEXT))
            self.assertFalse(pages)
            self.assertFalse(materials)
            self.assertEqual(results[0]["reason"],"challenge_or_access_denied")

    def test_connection_failure_not_inferred_from_message_digits(self):
        with tempfile.TemporaryDirectory() as d:
            _,materials,results,_=self.collect(Path(d),urllib.error.URLError("timeout after 404 seconds"),self.proxy(TEXT))
            self.assertIsNone(results[0]["target_http_status"])
            self.assertEqual(results[0]["proxy_http_status"],200)
            self.assertEqual(len(materials),1)

    def test_proxy_404_article_is_not_404_response(self):
        article=self.proxy("Markdown Content:\nThis article explains HTTP 404 error handling. "+TEXT)
        with tempfile.TemporaryDirectory() as d:
            pages,_,results,_=self.collect(Path(d),403,article)
            self.assertEqual(len(pages),1)
            self.assertEqual(results[0]["content_status"],"valid_content")

    def test_unknown_proxy_final_url_is_not_fabricated(self):
        with self.transport(403,TEXT):
            page=ap.fetch_page(URL)
        self.assertIsNone(page["final_url"])
        self.assertFalse(classify_page(page)["usable"])

    def test_full_failure_keeps_target_and_proxy_error_codes(self):
        errors=[urllib.error.HTTPError(URL,404,"not found",Message(),io.BytesIO(b"missing")),
                urllib.error.HTTPError("https://r.jina.ai/"+URL,503,"unavailable",Message(),io.BytesIO(b"proxy down"))]
        with mock.patch("urllib.request.urlopen",side_effect=errors):
            with self.assertRaises(RuntimeError) as raised:ap.fetch_page(URL)
        self.assertEqual(raised.exception.target_http_status,404)
        self.assertEqual(raised.exception.proxy_http_status,503)
        self.assertEqual(len(raised.exception.page["_attempt_pages"]),2)

    def test_conflicting_versions_never_overwrite_or_support_claims(self):
        urls=["https://product.example/a","https://product.example/b"]
        def request(req,**kwargs):
            return Response((req.full_url+" "+TEXT).encode(),url=URL)
        with tempfile.TemporaryDirectory() as d, mock.patch("urllib.request.urlopen",side_effect=request), \
             mock.patch.object(gp,"_collect_candidate_urls",return_value=urls):
            pages,materials,results,rejected=gp._collect_run_pages({"url":urls[0]}, {},Path(d),Path(d).name)
            self.assertEqual(pages,[])
            self.assertEqual(materials,[])
            self.assertEqual(len(rejected),2)
            self.assertEqual(len({r["material_id"] for r in rejected}),2)
            self.assertTrue(all(r["content_status"]=="source_conflict" for r in results))
            self.assertEqual(len(list((Path(d)/"raw-http").glob("*.body"))),2)

    def test_reuse_revalidates_body_and_never_upgrades_short_hash(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.collect(root,403,self.proxy(TEXT))
            valid,_=load_run_materials(root)
            self.assertEqual(len(valid),1)
            path=root/"raw-http/index.jsonl"
            records=[json.loads(line) for line in path.read_text().splitlines()]
            records[-1]["sha256"]=records[-1]["sha256"][:12]
            path.write_text("".join(json.dumps(r)+"\n" for r in records))
            before=path.read_bytes()
            valid,rejected=load_run_materials(root)
            self.assertFalse(valid)
            self.assertEqual(rejected[0]["reason"],"body_integrity_failed")
            self.assertEqual(before,path.read_bytes())

    def test_unattributed_old_source_cannot_use_cached_entailed_verdict(self):
        from research.semantic_verifier import verify_run_dir
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"source-materials.json").write_text(json.dumps([{"url":URL,"text":TEXT}]))
            (root/"evidence-store-bundle.json").write_text(json.dumps({"sources":[{"id":"s","url":URL}],
                "evidence":[{"id":"e","sourceId":"s","excerpt":TEXT[:80]}],
                "claims":[{"id":"c","statement":"documented tools","evidenceIds":["e"]}]}))
            cached=json.dumps({"assessments":{"c":{"verdict":"entailed"}}})
            (root/"semantic-assessments.json").write_text(cached)
            with mock.patch("research.semantic_verifier.generate_content") as generate:
                with self.assertRaisesRegex(ValueError,"source_materials_unverified"):verify_run_dir(root)
                generate.assert_not_called()
            self.assertEqual((root/"semantic-assessments.json").read_text(),cached)

    def test_raw_bytes_not_decode_encode_round_trip(self):
        body=b"<html>\xff\xfe"+TEXT.encode()+b"</html>"
        with mock.patch("urllib.request.urlopen",return_value=Response(body,content_type="text/html; charset=utf-8")):
            page=ap.fetch_page(URL)
        with tempfile.TemporaryDirectory() as d:
            record=ap.write_raw_http(Path(d),page["request_id"],page,"collected","run")
            self.assertEqual(Path(record["body_file"]).read_bytes(),body)
            self.assertEqual(record["sha256"],hashlib.sha256(body).hexdigest())

    def test_shared_production_profiles_success_and_reusable_fragment_provenance(self):
        from research.source_materials import trusted_claim_ids
        quote = "The product offers educational activities for families."
        content = quote + " " + TEXT
        class Queue:
            def claim_next(self):
                return {"candidate_id":"candidate","name":"Product","url":URL,
                        "discovered_data":{"source_record":{"id":"product"}}}
            def set_status(self,*args,**kwargs): pass
        def ask(material,category,*args,**kwargs):
            claims = [{"category":"capability","statement":"Educational activities for families",
                       "source_url":URL,"quote":quote}] if category=="capability" else []
            return {"claims":claims},{"model":"mock"}
        for profile in ("kids-products","kids-stories","music","saas"):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as d, \
                 mock.patch.dict(os.environ,{"MC_PROFILE":profile}), \
                 mock.patch.object(gp,"CandidateQueue",return_value=Queue()), \
                 mock.patch.object(gp,"app_data_root",return_value=Path(d)), \
                 mock.patch.object(gp,"_collect_candidate_urls",return_value=[URL]), \
                 mock.patch.object(gp,"_ask_pass",side_effect=ask), \
                 mock.patch("urllib.request.urlopen",side_effect=lambda *a,**k:Response(content.encode())):
                gp._STAGE1_DROPPED.clear()
                self.assertEqual(gp._active_profile()["profile_id"],profile)
                self.assertEqual(gp.process_one(),0)
                root=next((Path(d)/"product/gemini-runs").iterdir())
                bundle=json.loads((root/"evidence-store-bundle.json").read_text())
                self.assertEqual(len(bundle["claims"]),1)
                trusted,_=trusted_claim_ids(bundle,root)
                self.assertEqual(trusted,{bundle["claims"][0]["id"]})
                for evidence in bundle["evidence"]:
                    for fragment in evidence.get("material_fragments",[]):
                        self.assertEqual(fragment["run_id"],root.name)
                        self.assertRegex(fragment["body_sha256"],r"^[0-9a-f]{64}$")
                fragments=[e for e in bundle["evidence"] if e.get("material_fragments")]
                self.assertTrue(fragments)
                fragments[0]["material_fragments"][0]["body_sha256"]="0"*64
                trusted,_=trusted_claim_ids(bundle,root)
                self.assertEqual(trusted,set())

    def test_rejected_use_case_fetches_are_archived_too(self):
        from research.use_case_agent import _collect_pages
        with tempfile.TemporaryDirectory() as d, self.transport(), mock.patch("research.use_case_agent._SUBPATHS",[]):
            root=Path(d)
            pages=_collect_pages(URL,{"sources":[{"url":URL}]},run_dir=root)
            self.assertEqual(pages,[])
            records=[json.loads(line) for line in (root/"raw-http/index.jsonl").read_text().splitlines()]
            self.assertEqual(len(records),2)
            self.assertTrue(all(record["usable"] is False for record in records))
            diagnostics=json.loads((root/"use-case-fetch-results.json").read_text())
            self.assertEqual(diagnostics[0]["content_status"],"soft_404")

    def test_archive_durability_failure_is_not_reclassified_as_network_failure(self):
        from scripts.atomic_io import DurabilityError
        with tempfile.TemporaryDirectory() as d, self.transport(), \
             mock.patch.object(gp,"_collect_candidate_urls",return_value=[URL]), \
             mock.patch("scripts.atomic_io.atomic_create",side_effect=DurabilityError("fsync failed")):
            with self.assertRaises(DurabilityError):
                gp._collect_run_pages({"url":URL},{},Path(d),Path(d).name)
            self.assertFalse((Path(d)/"source-materials.json").exists())

    def test_received_unsupported_direct_body_preserves_real_200_and_bytes(self):
        data=b"binary response"
        def request(req,**kwargs):
            if req.full_url.startswith("https://r.jina.ai/"):
                return Response(self.proxy(TEXT).encode(),req.full_url)
            return Response(data,content_type="application/octet-stream")
        with mock.patch("urllib.request.urlopen",side_effect=request):
            page=ap.fetch_page(URL)
        self.assertEqual(page["target_http_status"],200)
        self.assertEqual(page["_attempt_pages"][0]["raw_bytes"],data)
        self.assertEqual(page["_attempt_pages"][0]["outcome"],"response_rejected")



class AlternativeTests(unittest.TestCase):
    def classify(self,name,relationship,quote=None,item="DragonBox"):
        quote=quote or name+" is an alternative to "+item+"."
        source={"https://official.example":relationship+"\n"+quote}
        return classify_alternative({"name":name,"exact_quote":quote,"source_url":"https://official.example"},
                                    item,item,source,official_sources=set(source))

    def test_common_parent_products_require_two_bound_official_statements(self):
        for name in ("Poio","Drops","Kahoot! Kids","Kahoot! Academy"):
            with self.subTest(name=name):
                result=self.classify(name,"DragonBox is a Kahoot! company. "+name+" is a product of Kahoot!.")
                self.assertEqual(result["reason"],"same_company_product")
                self.assertEqual(len(result["relationship_evidence"]),2)

    def test_no_product_name_blacklist(self):
        result=self.classify("Drops","Drops is a product of OtherOwner. DragonBox is a product of ParentOwner.")
        self.assertEqual(result["decision"],"accepted")

    def test_explicit_feature_white_label_and_partner_program(self):
        for reason,sentence in (("own_feature","Studio is a feature of Platform."),
                                ("white_label","Studio is a white-label solution for Platform."),
                                ("partner_program","Studio is part of Platform partner program.")):
            with self.subTest(reason=reason):
                self.assertEqual(self.classify("Studio",sentence,item="Platform")["reason"],reason)

    def test_independent_alternative_similar_name_integration_common_partner_preserved(self):
        result=self.classify("Platform Studio","Platform Studio integrates with Platform. Both use VendorCloud and partner with VendorCo.",item="Platform")
        self.assertEqual(result["decision"],"accepted")

    def test_unverified_not_falsely_same_company(self):
        result=self.classify("Other","Other integrates with DragonBox.",quote="Other integrates with DragonBox.")
        self.assertEqual(result["reason"],"independence_unverified")
        self.assertNotIn("relationship",result)

    def test_third_party_directory_not_official_ownership_evidence(self):
        source={"https://directory.example":"Other is a product of DragonBox."}
        result=classify_alternative({"name":"Other","exact_quote":source[next(iter(source))],
            "source_url":next(iter(source))},"DragonBox","DragonBox",source,official_sources=set())
        self.assertEqual(result["reason"],"independence_unverified")

    def test_primary_gemini_alternative_claims_use_shared_relationship_classifier(self):
        quotes={"Poio":"Poio is an alternative to DragonBox.",
                "IndependentTool":"IndependentTool is an alternative to DragonBox."}
        content="DragonBox is a product of ParentCo. Poio is a product of ParentCo. "+" ".join(quotes.values())+" "+TEXT
        class Queue:
            def claim_next(self):
                return {"candidate_id":"candidate","name":"DragonBox","url":URL,
                        "discovered_data":{"source_record":{"id":"product"}}}
            def set_status(self,*args,**kwargs):pass
        claims=[{"category":"alternative","alternative_name":name,"source_url":URL,
                 "quote":quote,"statement":name+" alternative"} for name,quote in quotes.items()]
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(gp,"CandidateQueue",return_value=Queue()), \
             mock.patch.object(gp,"app_data_root",return_value=Path(d)), \
             mock.patch.object(gp,"_collect_candidate_urls",return_value=[URL]), \
             mock.patch.object(gp,"_active_profile",return_value={"passes":[["alternative",["official"],"alternatives"]]}), \
             mock.patch.object(gp,"_ask_pass",return_value=({"claims":claims},{"model":"mock"})), \
             mock.patch("urllib.request.urlopen",side_effect=lambda *a,**k:Response(content.encode())):
            gp._STAGE1_DROPPED.clear()
            self.assertEqual(gp.process_one(),0)
            root=next((Path(d)/"product/gemini-runs").iterdir())
            report=json.loads((root/"report.json").read_text())
            decisions={decision["candidate_name"]:decision for decision in report["alternative_diagnostics"]}
            self.assertEqual(decisions["Poio"]["reason"],"same_company_product")
            self.assertEqual(decisions["IndependentTool"]["decision"],"accepted")
            bundle=json.loads((root/"evidence-store-bundle.json").read_text())
            self.assertEqual([claim["statement"] for claim in bundle["claims"]],["IndependentTool alternative"])



if __name__=="__main__":unittest.main()

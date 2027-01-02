"""Synthetic isolated tests, never represented as a real-site sitemap crawl."""
import gzip
import hashlib
import io
import json
import os
import socket
import shutil
import xml.etree.ElementTree as ET
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock
from email.message import Message

from research import automatic_pipeline as ap, gemini_pipeline as gp
from research.discovery_safety import NetworkPolicy, UnsafeURL, normalize_url, guarded_open
from research.sitemap_discovery import BRANCH_PREFIX_QUOTA, Discovery, Robots, branch_prefix, classify, settings, sitemap_entries, record_claim_coverage

BASE = "https://product.example"
PUBLIC = [(socket.AF_INET,socket.SOCK_STREAM,6,"",("93.184.215.14",443))]
TEXT = "Families can use the documented service to create educational exercises and export project files. " * 30


class Response(io.BytesIO):
    def __init__(self, data, url, mime="text/plain", status=200):
        super().__init__(data)
        self.url, self.status = url, status
        self.headers = Message()
        self.headers["Content-Type"] = mime
    def geturl(self):
        return self.url


def xml(*urls):
    return ("<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>"+"".join("<url><loc>"+u+"</loc></url>" for u in urls)+"</urlset>").encode()


class UnitTests(unittest.TestCase):
    def test_normalize_is_conservative(self):
        self.assertEqual(normalize_url("HTTPS://EXAMPLE.COM:443/%7ehi#part"),"https://example.com/~hi")
        for a,b in [("/a","/a/"),("/en/a","/uk/a"),("/?plan=one","/?plan=two"),("/a%2Fb","/a/b")]:
            self.assertNotEqual(normalize_url(BASE+a),normalize_url(BASE+b))

    def test_unsafe_addresses_and_credentials(self):
        for value in ["http://127.0.0.1/","http://[::1]/","http://10.0.0.1/","file:///tmp/a","http://localhost/","http://host.internal/","http://a:b@example.com/",BASE+"/?api_key=redacted",BASE+"/%zz"]:
            with self.subTest(url=value), self.assertRaises(UnsafeURL):
                normalize_url(value)

    def test_dns_rebinding_private_mixed_and_no_proxy(self):
        for ips in [["127.0.0.1"],["93.184.215.14","192.168.0.1"],["169.254.169.254"],["::ffff:127.0.0.1"]]:
            policy=NetworkPolicy({"product.example"},resolver=lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,"",(ip,443)) for ip in ips])
            with self.assertRaises(UnsafeURL):
                policy.resolve(BASE)
        policy=NetworkPolicy({"product.example"},resolver=lambda *a,**k:PUBLIC)
        with self.assertRaises(UnsafeURL):
            policy.resolve("https://attacker.example/")
        with mock.patch("urllib.request.OpenerDirector.open") as request:
            policy=NetworkPolicy({"product.example"},resolver=lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,"",("127.0.0.1",443))])
            with self.assertRaises(UnsafeURL):
                guarded_open(urllib.request.Request(BASE),policy,1)
            request.assert_not_called()

    def test_guarded_transport_pins_connection_and_rejects_redirect_before_socket(self):
        connected=[]
        class FakeSocket:
            response=b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"
            def settimeout(self,value):pass
            def setsockopt(self,*args):pass
            def connect(self,address):connected.append(address)
            def sendall(self,data):pass
            def makefile(self,*a,**k):return io.BytesIO(self.response)
            def close(self):pass
        policy=NetworkPolicy({"product.example"},resolver=lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,"",("93.184.215.14",a[1]))])
        with mock.patch("socket.socket",side_effect=lambda *a,**k:FakeSocket()):
            with guarded_open(urllib.request.Request("http://product.example/a"),policy,1) as response:
                self.assertEqual(response.status,200)
        self.assertEqual(connected,[("93.184.215.14",80)])
        connected.clear()
        FakeSocket.response=b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/private\r\nContent-Length: 0\r\n\r\n"
        with mock.patch("socket.socket",side_effect=lambda *a,**k:FakeSocket()):
            with self.assertRaises(UnsafeURL):
                guarded_open(urllib.request.Request("http://product.example/a"),policy,1)
        self.assertEqual(len(connected),1)


    def test_redirect_responses_join_existing_raw_attempt_archive(self):
        body=TEXT.encode()
        responses=[b"HTTP/1.1 302 Found\r\nLocation: http://product.example/final\r\nContent-Length: 0\r\n\r\n",
                   b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: "+str(len(body)).encode()+b"\r\n\r\n"+body]
        class FakeSocket:
            def __init__(self):self.response=responses.pop(0)
            def settimeout(self,value):pass
            def setsockopt(self,*args):pass
            def connect(self,address):pass
            def sendall(self,data):pass
            def makefile(self,*a,**k):return io.BytesIO(self.response)
            def close(self):pass
        policy=NetworkPolicy({"product.example"},resolver=lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,"",("93.184.215.14",a[1]))])
        with mock.patch("socket.socket",side_effect=lambda *a,**k:FakeSocket()),tempfile.TemporaryDirectory() as tmp:
            page=ap.fetch_page("http://product.example/start",request_id="redirect-test",network_policy=policy)
            ap.write_raw_http(Path(tmp),"redirect-test",page,"received",Path(tmp).name)
            records=[json.loads(l) for l in (Path(tmp)/"raw-http/index.jsonl").read_text().splitlines()]
            self.assertEqual([r["http_status"] for r in records],[302,200])
            self.assertEqual(records[-1]["transport_url"],"http://product.example/final")
            self.assertEqual(len({r["request_id"] for r in records}),1)


    def test_robots_groups_wildcards_specificity_allow_tie(self):
        r=Robots("""User-agent: *
Disallow: /
User-agent: MegaCatalog
Disallow: /hidden
Allow: /hidden/public
Disallow: /*.pdf$
User-agent: MegaCatalog
Allow: /equal
Disallow: /equal
Sitemap: https://product.example/map.xml # comment
SITEMAP: https://maps.example/map.xml
""",ap.USER_AGENT)
        self.assertFalse(r.allowed(BASE+"/hidden/a"))
        self.assertTrue(r.allowed(BASE+"/hidden/public/a"))
        self.assertFalse(r.allowed(BASE+"/a.pdf"))
        self.assertTrue(r.allowed(BASE+"/a.pdf/html"))
        self.assertTrue(r.allowed(BASE+"/equal"))
        self.assertEqual(len(r.sitemaps),2)

    def test_robots_sitemap_is_not_allow(self):
        r=Robots("User-agent: *\nDisallow: /\nSitemap: "+BASE+"/sitemap.xml",ap.USER_AGENT)
        self.assertFalse(r.allowed(BASE+"/sitemap.xml"))

    def test_xml_gzip_lastmod_bad_elements(self):
        data=b"<urlset><url/><url><loc>https://product.example/odd</loc><lastmod>2025-01-01</lastmod></url></urlset>"
        entries=list(sitemap_entries(gzip.compress(data),1000))
        self.assertEqual(entries[0]["lastmod"],"2025-01-01")
        self.assertEqual(len(entries),1)

    def test_xml_security_html_and_expansion_limit(self):
        for data,limit in [(b'<!DOCTYPE a [<!ENTITY x "bomb">]><urlset/>',1000),(b'<html>not XML sitemap</html>',1000),(gzip.compress(b" "*10000),100),(b'\xff\xfe<\x00!\x00D\x00O\x00C\x00T\x00Y\x00P\x00E\x00',1000)]:
            with self.subTest(data=data[:20]), self.assertRaises((ValueError, ET.ParseError)):
                list(sitemap_entries(data,limit))

    def test_metadata_not_slug_only_and_blog_price_not_pricing(self):
        self.assertEqual(classify(BASE+"/x7",{"title":"Subscriptions and membership"})[0],"plans")
        self.assertEqual(classify(BASE+"/blog/price-of-change")[0],"blog")
        self.assertEqual(classify(BASE+"/unknown")[0],"unknown")
        self.assertTrue(classify(BASE+"/pricing")[2])

    def test_config_clamps_and_all_profiles(self):
        for name in ("kids-products","saas","kids-stories","music"):
            profile=json.loads((Path(__file__).resolve().parents[1]/"profiles"/(name+".json")).read_text(encoding="utf-8-sig"))
            self.assertTrue(settings(profile)["enabled"])
            self.assertEqual(settings(profile)["base_fetch_budget"],16)
        self.assertEqual(settings({"discovery":{"max_urls":999999999}})["max_urls"],500000)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.responses={BASE+"/robots.txt":b"User-agent: *\nAllow: /\nSitemap: "+BASE.encode()+b"/map.xml"}
        self.calls=[]
        self.d=None

    def tearDown(self):
        if self.d:
            self.d.finish("test_end")
        self.temp.cleanup()

    def fetch(self,url,**kwargs):
        self.calls.append(url)
        value=self.responses.get(url,404)
        if isinstance(value,Exception):
            raise value
        if isinstance(value,int):
            page={"target_http_status":value,"proxy_http_status":None,"raw_bytes":b"not found","final_url":url}
            err=RuntimeError("not exposed")
            err.page=page
            raise err
        return {"target_http_status":200,"http_status":200,"proxy_http_status":None,"raw_bytes":value,"final_url":url,"via":"direct"}

    def make(self,config=None):
        self.d=Discovery(self.root,"test-run",BASE,{"discovery":config or {}},fetch=self.fetch,resolver=lambda *a,**k:PUBLIC)
        return self.d

    def rows(self):
        return [json.loads(r[0]) for r in self.d.registry.execute("SELECT payload FROM urls")]

    def test_nested_cycle_partial_errors_and_external(self):
        self.responses[BASE+"/map.xml"]=("<sitemapindex><sitemap><loc>"+BASE+"/child.xml</loc></sitemap><sitemap><loc>"+BASE+"/missing.xml</loc></sitemap><sitemap><loc>"+BASE+"/map.xml</loc></sitemap></sitemapindex>").encode()
        self.responses[BASE+"/child.xml"]=xml(BASE+"/odd",BASE+"/odd","https://untrusted.example/pricing")
        d=self.make();d.discover()
        self.assertEqual(d.count,2)
        self.assertEqual(sum(u==BASE+"/map.xml" for u in self.calls),1)
        self.assertEqual(next(r for r in self.rows() if "untrusted" in r["normalized_url"])["exclusion_reason"],"non_official_host")
        self.assertTrue(any(f["status"]=="unavailable" for f in d.files))

    def test_large_registry_ranks_late_relevant_not_first_fifty(self):
        self.responses[BASE+"/map.xml"]=xml(*[BASE+"/blog/post-"+str(i) for i in range(20000)],BASE+"/pricing")
        d=self.make();d.discover()
        self.assertEqual(d.count,20001)
        self.assertEqual(d.next_url(set()),BASE+"/pricing")
        self.assertFalse(any("post-" in u for u in self.calls))

    def test_origins_survive_duplicates(self):
        d=self.make()
        d.add(BASE+"/a#one","profile_path",BASE)
        d.add(BASE+"/a#two","robots_sitemap",BASE+"/map.xml",BASE+"/map.xml")
        self.assertEqual(d.count,1)
        self.assertEqual(d.registry.execute("SELECT COUNT(*) FROM origins").fetchone()[0],2)

    def test_resource_errors_and_bad_xml_do_not_kill_other_maps(self):
        for status in (403,404,500):
            self.responses[BASE+"/map.xml"]=status
            d=self.make();d.discover()
            self.assertEqual(d.count,0)
            self.assertEqual(next(f for f in d.files if f["url"]==BASE+"/map.xml")["target_http_status"],status)
            d.finish("test_end");self.d=None
            for p in self.root.iterdir():
                if p.is_dir(): shutil.rmtree(p)
                else: p.unlink()
        self.responses[BASE+"/map.xml"]=b"<html>captcha</html>"
        self.responses[BASE+"/sitemap.xml"]=xml(BASE+"/features")
        d=self.make();d.discover()
        self.assertEqual(d.count,1)

    def test_missing_forbidden_unreachable_and_invalid_robots(self):
        for value,state in [(404,"missing_no_rules"),(403,"denied"),(503,"unknown"),(urllib.error.URLError("timeout"),"unknown"),(b"<html>all good</html>","unknown"),(b"# no restrictions here", "parsed"),(b"", "parsed")]:
            self.responses[BASE+"/robots.txt"]=value
            d=self.make()
            _,actual=d.load_robots(BASE)
            self.assertEqual(actual,state)
            self.assertEqual(d.allowed(BASE+"/a"),state in {"parsed","missing_no_rules"})
            d.finish("test_end");self.d=None
            for p in self.root.iterdir():
                if p.is_dir(): shutil.rmtree(p)
                else: p.unlink()

    def test_coverage_dynamic_anchor_and_no_claim_inference(self):
        d=self.make();d.add(BASE,"initial_url",BASE)
        d.observe(BASE,{"usable":True,"html":'<title>Product</title><a href="/x9">Subscription plans</a><a href="/y7">Quota limits</a>',"final_url":BASE})
        self.assertIn(d.next_url({BASE+"/"}),[BASE+"/x9",BASE+"/y7"])
        d.finish("budget");self.d=None
        coverage=json.loads((self.root/"discovery-coverage.json").read_text())
        self.assertEqual(coverage["pricing"]["candidates"],1)
        self.assertEqual(coverage["pricing"]["claim_support"],[])

    def test_limits_registry_depth_and_model_failure(self):
        d=self.make({"max_urls":2,"max_model_batches":1,"model_batch_size":2})
        for i in range(5):d.add(BASE+"/x"+str(i),"profile_path",BASE)
        self.assertEqual(d.count,2)
        callback=mock.Mock(side_effect=RuntimeError("not logged"))
        d.model_hints(callback);d.model_hints(callback)
        self.assertEqual(callback.call_count,1)

    def test_html_canonical_observation_not_merge(self):
        d=self.make();d.add(BASE+"/a","profile_path",BASE);d.add(BASE+"/b","profile_path",BASE)
        for url in (BASE+"/a",BASE+"/b"):
            d.observe(url,{"usable":True,"html":'<link rel="canonical" href="/same"><h1>Features</h1>'})
        self.assertEqual(d.count,2)
        self.assertTrue(all(r.get("observed_canonical")==BASE+"/same" for r in self.rows()))

    def test_external_allowlisted_sitemap_and_own_robots(self):
        self.responses[BASE+"/robots.txt"]=b"User-agent: *\nSitemap: https://maps.example/map.xml"
        self.responses["https://maps.example/robots.txt"]=b"User-agent: *\nAllow: /"
        self.responses["https://maps.example/map.xml"]=gzip.compress(xml(BASE+"/opaque"))
        d=self.make({"external_sitemap_hosts":["maps.example"]});d.discover()
        self.assertEqual(d.count,1)
        self.assertIn("https://maps.example/robots.txt",self.calls)
        self.assertEqual(self.rows()[0]["source_sitemap_url"],"https://maps.example/map.xml")

    def test_depth_limit_keeps_siblings_and_repeated_run_fails_closed(self):
        self.responses[BASE+"/map.xml"]=("<sitemapindex><sitemap><loc>"+BASE+"/a.xml</loc></sitemap></sitemapindex>").encode()
        self.responses[BASE+"/a.xml"]=("<sitemapindex><sitemap><loc>"+BASE+"/b.xml</loc></sitemap></sitemapindex>").encode()
        self.responses[BASE+"/b.xml"]=xml(BASE+"/too-deep")
        self.responses[BASE+"/sitemap.xml"]=xml(BASE+"/features")
        d=self.make({"max_sitemap_depth":1});d.discover()
        self.assertEqual(d.count,1)
        self.assertNotIn(BASE+"/b.xml",self.calls)
        with self.assertRaises(__import__("sqlite3").OperationalError):
            Discovery(self.root,"test-run",BASE,{})

    def test_model_classification_cache_and_no_claim_authority(self):
        d=self.make({"max_model_batches":2,"model_batch_size":2})
        d.add(BASE+"/opaque","profile_path",BASE)
        callback=mock.Mock(return_value=[{"url":BASE+"/opaque","classification":"pricing"}])
        d.model_hints(callback);d.model_hints(callback)
        self.assertEqual(callback.call_count,1)
        self.assertEqual(self.rows()[0]["classification"],"unknown")
        self.assertEqual(self.rows()[0]["model_hint_scope"],"candidate_only_not_evidence")



SHELL_HTML = ('<html><head><title>Product</title></head><body><div id="root"></div>'
              '<a href="/help/about/">About</a><a href="/help/parents/">Parents</a></body></html>')


class ShellLinkAndSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.d = None

    def tearDown(self):
        if self.d:
            self.d.finish("test_end")
        self.temp.cleanup()

    def make(self, sub="main"):
        root = self.root / sub
        root.mkdir()
        self.d = Discovery(root, "shell-run", BASE, {"discovery": {}}, fetch=lambda *a, **k: {}, resolver=lambda *a, **k: PUBLIC)
        return self.d

    def registered(self, d):
        return {json.loads(p[0])["normalized_url"]: json.loads(p[0]) for p in d.registry.execute("SELECT payload FROM urls")}

    def test_shell_links_register_candidates_but_page_is_not_evidence(self):
        d = self.make()
        d.add(BASE, "initial_url", BASE)
        d.observe(BASE, {"usable": False, "content_status": "empty_content", "reason": "js_only_shell_text_too_short_40",
                         "target_http_status": 200, "proxy_http_status": None, "via": "direct",
                         "final_url": BASE, "html": SHELL_HTML, "text": ""})
        rows = self.registered(d)
        for u in (BASE + "/help/about/", BASE + "/help/parents/"):
            self.assertIn(u, rows)
            self.assertEqual(rows[u]["fetch_status"], "pending")
            self.assertEqual(rows[u]["discovery_method"], "html_link_from_unusable_page")
        self.assertEqual(rows[normalize_url(BASE)]["fetch_status"], "empty_content")
        self.assertTrue(all(not v for v in d.checked.values()))

    def test_error_challenge_and_htmlless_pages_never_yield_links(self):
        d = self.make()
        d.add(BASE, "initial_url", BASE)
        cases = [
            {"usable": False, "content_status": "http_error", "reason": "target_http_503", "target_http_status": 503, "via": "direct", "final_url": BASE, "html": SHELL_HTML},
            {"usable": False, "content_status": "soft_404", "reason": "target_http_404_explicit", "target_http_status": 404, "via": "direct", "final_url": BASE, "html": SHELL_HTML},
            {"usable": False, "content_status": "empty_content", "reason": "js_only_shell_text_too_short_9", "target_http_status": 200, "via": "direct",
             "final_url": BASE, "html": SHELL_HTML.replace("</body>", "<p>Just a moment...</p></body>")},
            {"usable": False, "content_status": "empty_content", "reason": "empty_page_text", "target_http_status": 200, "via": "direct",
             "final_url": BASE, "html": "", "text": 'Error <a href="/err/">x</a>'},
            {"usable": False, "content_status": "empty_content", "reason": "js_only_shell_text_too_short_9", "target_http_status": 200, "via": "fallback",
             "final_url": BASE, "html": SHELL_HTML},
        ]
        for page in cases:
            d.observe(BASE, page)
        self.assertEqual(set(self.registered(d)), {normalize_url(BASE)})

    def test_shell_page_is_not_in_pages_but_its_links_are_fetched(self):
        profile = {"url_suffixes": [], "discovery": {"enabled": True, "base_fetch_budget": 4, "additional_fetch_budget": 0}}
        def transport(req, policy, timeout):
            u = req.full_url
            if u.endswith("/robots.txt"):
                return Response(b"User-agent: *\nAllow: /", u)
            if u.endswith(".xml"):
                raise urllib.error.HTTPError(u, 404, "missing", Message(), io.BytesIO(b"missing"))
            if u.rstrip("/") == BASE:
                return Response(SHELL_HTML.encode(), u, "text/html")
            return Response(('<html><title>Help</title><h1>About</h1><p>' + TEXT + '</p></html>').encode(), u, "text/html")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"MC_SITEMAP_DISCOVERY": "1"}), \
             mock.patch.object(gp, "_active_profile", return_value=profile), \
             mock.patch("research.discovery_safety.guarded_open", side_effect=transport):
            root = Path(tmp)
            pages, materials, results, rejected = gp._collect_run_pages({"url": BASE}, {}, root, root.name)
        page_urls = [p["url"] for p in pages]
        self.assertFalse(any(u.rstrip("/") == BASE for u in page_urls))
        self.assertTrue(any(u.endswith("/help/about/") for u in page_urls))
        self.assertTrue(any(r["url"].endswith("/help/about/") for r in results))

    def selection_run(self, sub):
        d = self.make(sub)
        for i in range(1, 31):
            d.add(BASE + "/chess/terms/item-" + str(i), "html_internal_link", BASE)
        for path in ("/terms", "/super", "/about"):
            d.add(BASE + path, "html_internal_link", BASE)
        attempted, order = set(), []
        for i in range(24):
            url = d.next_url(attempted, i >= 16)
            if not url:
                break
            attempted.add(url)
            order.append(url)
        return order

    def test_tiers_and_branch_quota_select_high_priority_before_budget_ends(self):
        first = self.selection_run("first")
        second = self.selection_run("second")
        self.assertEqual(first, second)
        self.assertEqual(first[0], BASE + "/super")
        self.assertEqual(first[1], BASE + "/about")
        self.assertIn(BASE + "/terms", first)
        self.assertLessEqual(sum("/chess/terms/" in u for u in first), BRANCH_PREFIX_QUOTA)
        self.assertLessEqual(len(first), 24)


class IntegrationTests(unittest.TestCase):
    def test_shared_fetch_sitemap_material_claim_trace_and_no_bad_evidence(self):
        profile={"url_suffixes":["/help"],"external_sources":[],"discovery":{"enabled":True,"base_fetch_budget":4,"additional_fetch_budget":2}}
        calls=[]
        def transport(req,**kwargs):
            u=req.full_url;calls.append(u)
            if u==BASE+"/robots.txt":
                return Response(b"User-agent: *\nDisallow: /blocked\nSitemap: "+BASE.encode()+b"/maps.xml",u)
            if u==BASE+"/maps.xml":return Response(xml(BASE+"/x9",BASE+"/bad",BASE+"/blocked"),u,"application/xml")
            if u.endswith((".xml",".gz")):
                raise urllib.error.HTTPError(u,404,"missing",Message(),io.BytesIO(b"not found"))
            if u==BASE+"/bad":return Response(("<html><title>404 Not Found</title><p>"+TEXT+"</p></html>").encode(),u,"text/html")
            body=('<html><title>Subscription plans</title><h1>Quota limits '+u.rsplit('/',1)[-1]+'</h1><p>'+TEXT+'</p></html>').encode()
            return Response(body,u,"text/html")
        # Replace only the socket-opening boundary, while retaining Fetch,
        # resource/robots parsing, validators, archive, material and span code.
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ,{"MC_SITEMAP_DISCOVERY":"1"}), \
             mock.patch.object(gp,"_active_profile",return_value=profile), \
             mock.patch("research.discovery_safety.guarded_open",side_effect=lambda req,policy,timeout:transport(req)), \
             mock.patch.object(ap,"_jina_fallback_raw") as proxy:
            root=Path(tmp)/"run-1"
            root.mkdir()
            pages,materials,results,bad=gp._collect_run_pages({"url":BASE,"candidate_id":"c"},{"extra_urls":[BASE+"/extra"]},root,"run-1")
            self.assertTrue(materials)
            self.assertNotIn(BASE+"/blocked",calls)
            self.assertFalse(any(m["requested_url"]==BASE+"/bad" for m in materials))
            proxy.assert_not_called()
            sm=next(m for m in materials if m["requested_url"]==BASE+"/x9")
            self.assertTrue(sm["url_id"])
            self.assertEqual(sm["run_id"],"run-1")
            self.assertEqual(hashlib.sha256(Path(sm["raw_http"]["body_file"]).read_bytes()).hexdigest(),sm["body_sha256"])
            from research.source_materials import load_run_materials
            cached,errors=load_run_materials(root)
            self.assertTrue(cached,errors)
            quote="Families can use the documented service to create educational exercises and export project files."
            pg=next(p for p in pages if p["material_id"]==sm["material_id"])
            match=gp._match_claim_spans({"quote":quote},{sm["url"]:pg},source_url=sm["url"])
            self.assertIsNotNone(match)
            self.assertEqual(match[1][0]["url_id"],sm["url_id"])
            self.assertEqual(match[1][0]["discovery_method"],"robots_sitemap")
            record_claim_coverage(root,[{"category":"pricing","statement":"Example quote match","evidence_spans":match[1]}])
            self.assertTrue(json.loads((root/"discovery-coverage.json").read_text())["pricing"]["claim_support"])
            registry=[json.loads(l) for l in (root/"discovery-urls.jsonl").read_text().splitlines()]
            sitemap_row=next(r for r in registry if r["normalized_url"]==BASE+"/x9")
            self.assertEqual(sitemap_row["discovery_method"],"robots_sitemap")
            self.assertEqual(sitemap_row["source_sitemap_url"],BASE+"/maps.xml")
            self.assertIn(BASE+"/extra",calls)
            self.assertIn(BASE+"/help",calls)  # классифицированный путь: generic probe для unknown удалён

    def test_all_active_profiles_collect_through_enabled_discovery(self):
        for name in ("kids-products","saas","kids-stories","music"):
            profile=json.loads((Path(__file__).resolve().parents[1]/"profiles"/(name+".json")).read_text(encoding="utf-8-sig"))
            def transport(req,policy,timeout):
                if req.full_url.endswith("/robots.txt"):
                    return Response(b"User-agent: *\nAllow: /",req.full_url)
                if req.full_url.endswith(".xml"):
                    return Response(xml(BASE+"/discovered"),req.full_url,"application/xml")
                return Response(("<html><title>Features</title><p>"+TEXT+"</p></html>").encode(),req.full_url,"text/html")
            with self.subTest(profile=name), tempfile.TemporaryDirectory() as tmp, \
                 mock.patch.dict(os.environ,{"MC_SITEMAP_DISCOVERY":"1"}), \
                 mock.patch.object(gp,"_active_profile",return_value=profile), \
                 mock.patch("research.discovery_safety.guarded_open",side_effect=transport):
                pages,materials,results,rejected=gp._collect_run_pages({"url":BASE},{},Path(tmp),Path(tmp).name)
                self.assertTrue(materials)
                self.assertTrue(all(m.get("url_id") for m in materials))
                self.assertTrue((Path(tmp)/"discovery-coverage.json").exists())


    def test_dynamic_expansion_uses_extra_budget_and_conflicts_fail_closed(self):
        profile={"url_suffixes":[],"discovery":{"enabled":True,"base_fetch_budget":1,"additional_fetch_budget":2}}
        def transport(req,policy,timeout):
            u=req.full_url
            if u.endswith("/robots.txt"):
                return Response(b"User-agent: *\nAllow: /",u)
            if u.endswith(".xml"):
                raise urllib.error.HTTPError(u,404,"missing",Message(),io.BytesIO(b"missing"))
            links='<a href="/opaque">Subscription plans</a>' if u==BASE+"/" else '<a href="/deep">Usage limits</a>'
            return Response(('<html><link rel="canonical" href="/same"><h1>'+u.rsplit('/',1)[-1]+'</h1>'+links+'<p>'+TEXT+'</p></html>').encode(),u,"text/html")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ,{"MC_SITEMAP_DISCOVERY":"1"}), \
             mock.patch.object(gp,"_active_profile",return_value=profile), \
             mock.patch("research.discovery_safety.guarded_open",side_effect=transport):
            root=Path(tmp)
            pages,materials,results,rejected=gp._collect_run_pages({"url":BASE},{},root,root.name)
            self.assertEqual(sum(r["status"]=="source_conflict" for r in results),3)
            self.assertEqual(materials,[])
            self.assertEqual(len(rejected),3)
            coverage=json.loads((root/"discovery-coverage.json").read_text())
            self.assertEqual(coverage["pricing"]["claim_support"],[])
            self.assertTrue(all(not c["checked_pages"] for c in coverage.values()))
            self.assertIn("budget_exhausted",coverage["pricing"]["stop_reason"])


    def test_direct_resource_failure_never_falls_back(self):
        with mock.patch.object(ap,"_fetch_page_direct",side_effect=urllib.error.HTTPError(BASE,403,"deny",Message(),io.BytesIO(b"deny"))),mock.patch.object(ap,"_jina_fallback_raw") as proxy:
            with self.assertRaises(RuntimeError) as failure:
                ap.fetch_page(BASE,resource_kind="sitemap",direct_only=True)
            self.assertEqual(failure.exception.page["target_http_status"],403)
            proxy.assert_not_called()


if __name__=="__main__":
    unittest.main()


class BranchLocaleQuotaTests(unittest.TestCase):
    """branch_prefix(): ведущая локаль не разделяет квоту ветки; внутренние сегменты не трогаются."""

    def test_leading_locale_is_stripped_case_and_region_insensitive(self):
        base = "https://www.roblox.com"
        self.assertEqual(branch_prefix(base + "/ar/premium/membership"), "www.roblox.com/premium")
        self.assertEqual(branch_prefix(base + "/de/premium/membership"), "www.roblox.com/premium")
        self.assertEqual(branch_prefix(base + "/EN-US/premium/membership"), "www.roblox.com/premium")
        self.assertEqual(branch_prefix(base + "/pt-br/premium/membership"), "www.roblox.com/premium")
        self.assertEqual(branch_prefix(base + "/zh_cn/premium/membership"), "www.roblox.com/premium")
        self.assertEqual(branch_prefix(base + "/es-419/premium/membership"), "www.roblox.com/premium")

    def test_arbitrary_two_letter_segments_are_not_locales(self):
        base = "https://site.example"
        self.assertEqual(branch_prefix(base + "/ai/premium/membership"), "site.example/ai/premium")
        self.assertEqual(branch_prefix(base + "/go/premium/membership"), "site.example/go/premium")
        self.assertEqual(branch_prefix(base + "/tv/premium/membership"), "site.example/tv/premium")

    def test_internal_locale_segment_is_kept(self):
        self.assertEqual(branch_prefix("https://site.example/product/en/download"), "site.example/product/en")

    def test_empty_remainder_returns_root_key(self):
        self.assertEqual(branch_prefix("https://site.example/"), "/")
        self.assertEqual(branch_prefix("https://site.example/en"), "/")
        self.assertEqual(branch_prefix("https://site.example/EN-us"), "/")

    def test_locale_branches_share_one_quota(self):
        urls = [
            "https://www.roblox.com/ar/premium/membership",
            "https://www.roblox.com/de/premium/membership",
            "https://www.roblox.com/EN-US/premium/membership",
            "https://www.roblox.com/pt-br/premium/membership",
        ]
        self.assertEqual(BRANCH_PREFIX_QUOTA, 3)
        d = Discovery(Path(tempfile.mkdtemp()), "locale-quota", "https://www.roblox.com/",
                      {"discovery": {}}, fetch=lambda url, **kw: {"target_http_status": 404}, resolver=lambda *a, **k: PUBLIC)
        for url in urls:
            d.add(url, "html_internal_link", "https://www.roblox.com/")
        attempted = set()
        for _ in range(10):
            url = d.next_url(attempted)
            if not url:
                break
            attempted.add(url)
        selected = [u for u in urls if u in attempted]
        self.assertEqual(len(selected), BRANCH_PREFIX_QUOTA)
        self.assertEqual(len(attempted & set(urls)), BRANCH_PREFIX_QUOTA)


class HomepageFallbackTests(unittest.TestCase):
    """[0.1.20] Резервный старт по главной и внутренним ссылкам: только при 403/404 всех sitemap."""

    HOME_HTML = (b"<html><body><a href='/pricing'>Pricing</a>"
                 b"<a href='https://untrusted.example/x'>ext</a>"
                 b"<a href='/help/specs'>Specs</a></body></html>")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.responses = {BASE + "/robots.txt": b"User-agent: *\nAllow: /\nSitemap: " + BASE.encode() + b"/map.xml",
                          BASE + "/": self.HOME_HTML}
        self.calls = []

    def tearDown(self):
        self.temp.cleanup()

    def fetch(self, url, **kwargs):
        self.calls.append(url)
        value = self.responses.get(url, 404)
        if isinstance(value, BaseException):
            raise value
        if isinstance(value, int):
            page = {"target_http_status": value, "proxy_http_status": None,
                    "raw_bytes": b"x", "final_url": url}
            err = RuntimeError("not exposed")
            err.page = page
            raise err
        return {"target_http_status": 200, "http_status": 200, "proxy_http_status": None,
                "raw_bytes": value, "final_url": url, "via": "direct"}

    def make(self, config=None):
        return Discovery(self.root, "fallback-run", BASE, {"discovery": config or {}},
                         fetch=self.fetch, resolver=lambda *a, **k: PUBLIC)

    def rows(self, d):
        return [json.loads(r[0]) for r in d.registry.execute("SELECT payload FROM urls")]

    def test_all_sitemaps_403_or_404_triggers_same_host_links_only(self):
        d = self.make({"standard_sitemaps": True})
        d.discover()
        self.assertIn(BASE + "/", self.calls)
        urls = {r["normalized_url"] for r in self.rows(d)}
        self.assertIn(BASE + "/pricing", urls)
        self.assertIn(BASE + "/help/specs", urls)
        self.assertFalse(any("untrusted" in u for u in urls))
        self.assertTrue(any(r["discovery_method"] == "homepage_fallback" for r in self.rows(d)))
        d.finish("test_end")
        events = [json.loads(l) for l in (self.root / "discovery-events.jsonl").read_text().splitlines()]
        self.assertTrue(any(e.get("reason") == "homepage_fallback_started" for e in events))

    def test_403_sitemaps_also_trigger(self):
        self.responses[BASE + "/map.xml"] = 403
        self.responses[BASE + "/sitemap.xml"] = 403
        d = self.make()
        d.discover()
        self.assertIn(BASE + "/", self.calls)
        d.finish("test_end")

    def test_server_error_does_not_trigger(self):
        self.responses[BASE + "/map.xml"] = 503
        d = self.make()
        d.discover()
        self.assertNotIn(BASE + "/", self.calls)
        d.finish("test_end")

    def test_network_error_does_not_trigger(self):
        self.responses[BASE + "/map.xml"] = OSError("connection reset")
        d = self.make()
        d.discover()
        self.assertNotIn(BASE + "/", self.calls)
        d.finish("test_end")

    def test_broken_xml_200_does_not_trigger(self):
        self.responses[BASE + "/map.xml"] = b"<urlset><url>"
        d = self.make()
        d.discover()
        self.assertNotIn(BASE + "/", self.calls)
        d.finish("test_end")

    def test_empty_sitemap_list_does_not_trigger(self):
        self.responses[BASE + "/robots.txt"] = b"User-agent: *\nAllow: /"
        d = self.make({"standard_sitemaps": False})
        d.discover()
        self.assertNotIn(BASE + "/", self.calls)
        d.finish("test_end")

    def test_robots_disallowing_start_does_not_trigger(self):
        self.responses[BASE + "/robots.txt"] = b"User-agent: *\nDisallow: /"
        d = self.make()
        d.discover()
        self.assertNotIn(BASE + "/", self.calls)
        d.finish("test_end")

    def test_mixed_codes_do_not_trigger(self):
        self.responses[BASE + "/map.xml"] = 404
        self.responses[BASE + "/sitemap.xml"] = 500
        d = self.make()
        d.discover()
        self.assertNotIn(BASE + "/", self.calls)
        d.finish("test_end")

    def test_disabled_flag_does_not_trigger(self):
        d = self.make({"homepage_fallback": False})
        d.discover()
        self.assertNotIn(BASE + "/", self.calls)
        d.finish("test_end")

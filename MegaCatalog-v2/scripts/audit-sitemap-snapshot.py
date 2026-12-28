"""Read-only CHECK08 discovery audit. Missing sitemaps are NOT fake HTTP404.

No live network and no model requests. Use downloaded immutable inputs and
previous exact-body offline recheck; new URLs remain NOT FETCHED/BLOCKED.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research.sitemap_discovery import Discovery, normalize_url

SNAPSHOT = "cd5c3aa8f7914dc46a0a5d22cd43ee4aa83772b2"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")


def blocked(*args, **kwargs):
    raise RuntimeError("network_not_permitted_in_saved_data_audit")


def audit(source, derived, out, full_index, commit):
    rows = [json.loads(line) for line in full_index.read_text().splitlines()]
    global_resources = [r for r in rows if any(s in r.get("requested_url", "").lower() for s in ("robots.txt", "sitemap"))]
    profile = load(Path(__file__).resolve().parents[1]/"profiles/kids-products.json")
    summary = []
    for original in sorted(source.glob("*/*/*")):
        if not (original/"report.json").exists():
            continue
        slug = original.parent.name
        historical = load(original/"report.json")
        old_urls = list(dict.fromkeys(r.get("requested_url") or r["url"] for r in historical["fetch_results"]))
        root = out/slug
        root.mkdir(parents=True,exist_ok=False)
        run_id = "sitemap-offline-audit-"+original.name
        d = Discovery(root,run_id,old_urls[0],profile,fetch=blocked)
        for i,url in enumerate(old_urls):
            d.add(url,"initial_url" if i==0 else "input_url","original_CHECK08_fetch_results")
        # No d.discover(): no saved resource response exists. Do not substitute a
        # manufactured HTTP error or network call forbidden by this sandbox.
        d.files.append({"resource_kind":"robots_and_sitemap","status":"MISSING_IN_SNAPSHOT",
                        "checked_original_index_rows":len(rows),"new_network":"BLOCKED_HOST_ALLOWLIST"})
        material_file = derived/slug/original.name/"source-materials.json"
        materials = load(material_file)
        source_checks = []
        for material in materials:
            ref = material.get("raw_http") or {}
            body_path = Path(ref["body_file"])
            data = body_path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            valid = digest == material["body_sha256"]
            source_checks.append({"material_id":material["material_id"],"observed_sha256":digest,"matches_recheck_material":valid})
            if not valid:
                continue
            text = data.decode("utf-8", errors="replace")
            # Proxy markdown is not HTML. Do not invent hrefs from prose.
            html = text if material.get("via")=="direct" and "html" in str(material.get("content_type")) else ""
            url = material["requested_url"]
            page = {**material,"html":html,"usable":True}
            d.observe(url,page)
            d.update(url,validation_origin="saved_CHECK08_material_not_new_fetch")
        # Preserve old result statuses separately from a new HTTP operation.
        for result in historical["fetch_results"]:
            u = result.get("requested_url") or result["url"]
            d.update(u, historical_fetch_status=result.get("status"),
                     historical_target_http_status=result.get("target_http_status"),
                     historical_proxy_http_status=result.get("proxy_http_status"))
        ranked = []
        attempted = set()
        for i in range(24):
            u = d.next_url(attempted,i>=16)
            if not u:break
            attempted.add(u);ranked.append(u)
        count = d.count
        d.finish("new_fetch_blocked_no_saved_robots_or_sitemap")
        registry = [json.loads(line) for line in (root/"discovery-urls.jsonl").read_text().splitlines()]
        old = {normalize_url(u) for u in old_urls}
        new = [r for r in registry if r["normalized_url"] not in old]
        result = {"slug":slug,"run_id":run_id,"original_run_id":original.name,"snapshot_sha":SNAPSHOT,
                  "commit_sha":commit,"kind":"saved_data_audit_not_new_network_crawl",
                  "original_report_sha256":hashlib.sha256((original/"report.json").read_bytes()).hexdigest(),
                  "original_url_count":len(old_urls),"registry_count":count,
                  "new_html_candidates":len(new),"eligible_new_html_candidates":sum(r["exclusion_reason"] != "non_official_host" for r in new),"new_sitemap_candidates":0,
                  "robots_saved":False,"sitemap_saved":False,"global_saved_resource_records":len(global_resources),
                  "new_network":"BLOCKED: sandbox outbound allowlist excludes original sites",
                  "new_fetch_results":[],"new_source_materials":[],"new_claims":[],
                  "selected_if_network_available":ranked,
                  "historical_source_reference":str(material_file),"material_checks":source_checks,
                  "claim_status":"no_new_extraction_or_semantic_verification",
                  "coverage":"candidate_and_saved_page_observations_only; no new confirmed facts"}
        save(root/"comparison.json",result)
        save(root/"original-urls.json",old_urls)
        save(root/"new-url-candidates.json",new)
        summary.append({k:result[k] for k in ("slug","original_url_count","registry_count","new_html_candidates","new_sitemap_candidates","robots_saved","sitemap_saved","new_network")})
    save(out/"summary.json",summary)
    save(out/"index-audit.json",{"snapshot_sha":SNAPSHOT,"index_rows":len(rows),
                                "index_sha256":hashlib.sha256(full_index.read_bytes()).hexdigest(),
                                "robots_or_sitemap_records":len(global_resources)})
    return summary


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",type=Path,required=True)
    parser.add_argument("--derived",type=Path,required=True)
    parser.add_argument("--index",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--commit",required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    print(json.dumps(audit(args.input,args.derived,args.out,args.index,args.commit),indent=2))

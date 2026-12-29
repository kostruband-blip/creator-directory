"""Offline orchestration of production functions over immutable saved HTTP bytes.

No target network or model generation. Historical short hashes stay short;
observed full hashes belong to this derived recheck, not the historical index.
"""
import argparse
import copy
import hashlib
import io
import json
import re
import socket
import subprocess
import sys
import urllib.error
from datetime import datetime
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research import automatic_pipeline as ap, gemini_pipeline as gp
from research.source_materials import trusted_claim_ids
from research.use_case_agent import classify_alternative, validate_use_case
from research.research_engine import canonicalize_url

SNAPSHOT = "cd5c3aa8f7914dc46a0a5d22cd43ee4aa83772b2"


def load(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n")


class MissingSavedResponse(RuntimeError):
    pass


class SavedResponse(io.BytesIO):
    def __init__(self, record, body):
        super().__init__(body)
        self.status = record["status"]
        self.headers = Message()
        # This is the archived content_type field, NOT recovered response headers.
        if record.get("content_type"):
            self.headers["Content-Type"] = record["content_type"]
        self.url = record.get("final_url")
    def geturl(self):
        return self.url


class SavedTransport:
    def __init__(self, index, directory, cutoff):
        self.index, self.directory, self.cutoff = index, directory, cutoff
        self.used = []
    def open(self, request, **kwargs):
        url = request.full_url
        rows = [r for r in self.index if r.get("requested_url") == url and r.get("ts", "") <= self.cutoff]
        # Replay the last recorded response of this actual request before the
        # original run's fetched_at; do not replace errors with made-up success.
        if not rows:
            raise MissingSavedResponse("saved_response_missing")
        record = max(rows,key=lambda r:r["ts"])
        filename = Path(record.get("file", "")).name
        file = self.directory/filename
        if not file.is_file():
            raise MissingSavedResponse("saved_body_missing")
        data = file.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if record.get("bytes") != len(data) or not digest.startswith(record.get("sha256") or "impossible"):
            raise MissingSavedResponse("historical_body_integrity_mismatch")
        self.used.append({**record,"observed_body_sha256":digest,"historical_sha256":record.get("sha256"),
                          "headers_available":False,"run_id_available":False})
        response = SavedResponse(record,data)
        if record.get("status") is None:
            raise MissingSavedResponse("historical_http_status_missing")
        if record["status"] >= 400:
            raise urllib.error.HTTPError(url,record["status"],"saved_http_error",response.headers,response)
        return response


def no_network(*args, **kwargs):
    raise RuntimeError("live_network_blocked_in_saved_recheck")


def recheck(source, output, raw_dir):
    original_report = load(source/"report.json")
    original_bundle = load(source/"evidence-store-bundle.json")
    original_draft = load(source/"draft-report.json")
    slug = source.parent.name
    out = output/slug/source.name
    out.mkdir(parents=True,exist_ok=False)
    cutoff = datetime.fromisoformat(original_report["fetched_at"].replace("Z","+00:00")).strftime("%Y%m%dT%H%M%SZ")
    index = [json.loads(line) for line in (raw_dir/"index.jsonl").read_text().splitlines() if line.strip()]
    transport = SavedTransport(index,raw_dir,cutoff)
    urls = list(dict.fromkeys(row.get("requested_url") or row.get("url") for row in original_report["fetch_results"]))
    item = {"candidate_id":original_report.get("candidate_id",slug),"name":original_report["item_name"],"url":urls[0]}
    with patch("urllib.request.urlopen",side_effect=transport.open), patch("socket.socket",side_effect=no_network), \
         patch.object(gp,"_collect_candidate_urls",return_value=urls.copy()), \
         patch.object(gp,"_extract_discoverable_links",return_value=[]), \
         patch.object(gp,"_active_profile",return_value={"url_suffixes":[]}), \
         patch.object(gp,"MAX_TOTAL_FETCH",len(urls)):
        pages, materials, fetch, rejected = gp._collect_run_pages(item,{"id":slug},out,out.name)
    for path in ("index.jsonl","raw-http-manifest.jsonl"):
        records=[json.loads(line) for line in (out/"raw-http"/path).read_text().splitlines()]
        for r in records:
            r.update(origin_snapshot_sha=SNAPSHOT, historical_headers_available=False,
                     metadata_origin="derived offline replay; Content-Type from historical index, no original headers")
        (out/"raw-http"/path).write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in records))
    save(out/"historical-attempts.json",transport.used)
    all_attempts=[]
    logical=set(urls)
    for row in index:
        request=row.get("requested_url", "")
        target=request.removeprefix("https://r.jina.ai/")
        if target not in logical or row.get("ts", "")>cutoff:
            continue
        path=raw_dir/Path(row.get("file", "")).name
        body=path.read_bytes() if path.is_file() else None
        digest=hashlib.sha256(body).hexdigest() if body is not None else None
        all_attempts.append({"requested_url":request,"final_url":row.get("final_url"),"ts":row.get("ts"),
            "status":row.get("status"),"file":row.get("file"),"historical_sha256":row.get("sha256"),
            "observed_sha256":digest,"body_exists":body is not None,
            "size_verified":body is not None and len(body)==row.get("bytes"),
            "prefix_verified":bool(digest and row.get("sha256") and digest.startswith(row["sha256"])),
            "association":"archived URL/time candidate; original request_id absent"})
    save(out/"archived-attempts-check.json",all_attempts)
    original_materials=load(source/"source-materials.json",[])
    fold=lambda text:re.sub(r"\s+", " ", text).strip()
    verified=[]
    for page in pages:
        if any(fold(old["text"])==fold(page["text"])
               and canonicalize_url(old["url"]) in {canonicalize_url(page["url"]),canonicalize_url(page["requested_url"])}
               for old in original_materials):
            verified.append(page)
        else:
            page.update(usable=False,content_status="source_version_unverified",reason="saved_material_text_does_not_match_selected_archived_version")
            original=next((m for m in materials if m["material_id"]==page["material_id"]),{})
            rejected.append({**original,"usable":False,"content_status":page["content_status"],"reason":page["reason"]})
            for result in fetch:
                if result["request_id"]==page["request_id"]:
                    result.update(usable=False,content_status=page["content_status"],reason=page["reason"],status=page["content_status"])
    pages=verified
    ids={page["material_id"] for page in pages}
    materials=[m for m in materials if m["material_id"] in ids]
    save(out/"source-materials.json",materials)
    save(out/"rejected-source-materials.json",rejected)
    pages_by_url={p["url"]:p for p in pages}
    # Canonical aliases are allowed only when the actual accepted page is unique.
    for source_row in original_bundle["sources"]:
        key=canonicalize_url(source_row["url"])
        matches=[p for p in pages if canonicalize_url(p["url"])==key]
        if len(matches)==1:pages_by_url[source_row["url"]]=matches[0]
    official={u:p["text"] for u,p in pages_by_url.items()
              if gp._classify_source_type(u,item["url"]) in {"official","pricing","docs"}}
    all_text={u:p["text"] for u,p in pages_by_url.items()}
    sources={s["id"]:s for s in original_bundle["sources"]}
    evidence={e["id"]:e for e in original_bundle["evidence"]}
    accepted, dropped, alt_decisions = [], [], []
    for claim in original_bundle["claims"]:
        spans=[]
        for eid in claim.get("evidenceIds",[]):
            ev=evidence[eid];url=sources[ev["sourceId"]]["url"]
            spans.append({"source_url":url,"quote":ev["excerpt"]})
        missing=[span["source_url"] for span in spans if span["source_url"] not in pages_by_url]
        reason="source_unusable_or_missing" if missing or not spans else None
        matched=None
        if reason is None:
            model={**claim,"evidence_spans":spans}
            matched=gp._match_claim_spans(model,pages_by_url,source_url=spans[0]["source_url"])
            if matched is None or matched[0]=="fuzzy":reason="quote_not_supported_by_saved_body"
        if reason is None and claim["category"]=="alternative":
            # Legacy claims have no candidate_name. Never guess a company owner
            # from a translated statement or a navigation link.
            reason="independence_unverified"
            alt_decisions.append({"claim_id":claim["id"],"statement":claim["statement"],"decision":"rejected",
                "reason":reason,"verification_status":"unverified","source_urls":[x["source_url"] for x in spans]})
        if reason:
            dropped.append({**claim,"recheck_reason":reason,"missing_sources":missing})
        else:
            accepted.append(claim)
    bundle=copy.deepcopy(original_bundle)
    bundle["claims"]=copy.deepcopy(accepted)
    # Each old evidence excerpt remains intact; bind its verified source to the
    # derived response version. Old input files and hashes are never overwritten.
    for ev in bundle["evidence"]:
        url=sources[ev["sourceId"]]["url"]
        page=pages_by_url.get(url)
        if page:
            ev["material_fragments"]=[{**{k:page.get(k) for k in ("request_id","run_id","material_id","body_sha256","raw_http")},
                "source_url":url,"normalized_quote":ev["excerpt"]}]
    # Old model-span metadata cannot be used as new HTTP provenance.
    for claim in bundle["claims"]:claim.pop("evidence_spans",None)
    save(out/"claims-before.json",original_bundle["claims"])
    save(out/"claims-after-quote-check.json",bundle["claims"])
    save(out/"dropped-claims.json",dropped)
    save(out/"evidence-store-bundle.json",bundle)
    trusted, diagnostics=trusted_claim_ids(bundle,out)
    bundle["claims"]=[c for c in bundle["claims"] if c["id"] in trusted]
    save(out/"evidence-store-bundle.json",bundle)
    save(out/"claims-after.json",bundle["claims"])
    for name in ("stage4-dossier.json","draft-report.json","semantic-assessments.json"):
        save(out/name,load(source/name,{}))
    # Stored semantic assessments are only reused for revalidated source/quote
    # IDs. They are not represented as a new semantic-model assessment.
    sem=load(out/"semantic-assessments.json",{})
    sem["assessments"]={k:v for k,v in sem.get("assessments",{}).items() if k in trusted}
    sem["recheck_note"]="historical assessment, source/quote revalidated; no new model call"
    save(out/"semantic-assessments.json",sem)
    saved_uc=load(source/"use-cases.json",{})
    uc_results=[]
    canonical_index=gp._build_canonical_page_index(all_text)
    for uc in saved_uc.get("use_cases",[]):
        copy_uc=copy.deepcopy(uc)
        state,reasons=validate_use_case(copy_uc,[p["text"] for p in pages],canonical_index=canonical_index,verifier=None)
        uc_results.append({**copy_uc,"evidence_status":state,"recheck_reasons":reasons})
    for alt in saved_uc.get("alternatives",[]):
        alt_decisions.append(classify_alternative(alt,item["name"],item["name"],all_text,official_sources=set(official)))
    # Explicit user-requested candidates are audit inputs, not a production
    # blacklist. Their decision is still made by the shared classifier.
    audit_candidates=("Poio","Drops","Kahoot! Kids","Kahoot! Academy") if slug=="dragonbox" else ()
    for name in audit_candidates:
        found=next(((url,text) for url,text in official.items() if name.lower() in text.lower()),None)
        quote="";url=""
        if found:
            url,text=found;pos=text.lower().find(name.lower());quote=text[max(0,pos-50):pos+len(name)+100]
        alt_decisions.append(classify_alternative({"name":name,"source_url":url,"exact_quote":quote},
            item["name"],item["name"],all_text,official_sources=set(official)))
    save(out/"use-cases.json",{"use_cases":uc_results,"alternatives":[a for a in alt_decisions if a["decision"]=="accepted"],
                             "alternative_diagnostics":alt_decisions,"new_semantic_verifier":"BLOCKED: no model calls"})
    proc=subprocess.run(["node",str(Path(__file__).with_name("review-saved-publication.mjs")),str(out.resolve()),"--recompose","--snapshot-time"],
                        capture_output=True,text=True)
    stage=json.loads(proc.stdout) if proc.returncode==0 else {"status":"ERROR","error_type":"node_stage_failed"}
    save(out/"publication-report.json",stage)
    summary={"slug":slug,"input_snapshot_sha":SNAPSHOT,"original_run_id":source.name,
        "original_inputs":str(source),"recheck_id":"saved-check08-"+slug,
        "original_input_sha256":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.glob("*.json")},
        "mode":"saved_real_data_recheck_not_live_run",
        "offline_fetch_budget":len(urls),"production_fetch_limit_unchanged":True,
        "historical_original_headers":"MISSING","historical_original_run_id":"MISSING in raw index",
        "historical_hash":"12-char prefix checked against unchanged saved bytes; full observed hash is derived only",
        "fetch_results":fetch,"fetch_summary":{"total":len(fetch),"soft_404":sum(r.get("content_status")=="soft_404" for r in fetch)},
        "source_materials_before":len(load(source/"source-materials.json",[])),"source_materials_after":len(materials),
        "rejected_materials":len(rejected),"claims_before":len(original_bundle["claims"]),
        "claims_after":len(bundle["claims"]),
        "supported_claims_after":sum(c.get("claim",{}).get("status")=="supported" for c in stage.get("checkedClaims",[])),
        "claims_dropped":len(original_bundle["claims"])-len(bundle["claims"]),
        "source_diagnostics":diagnostics,"alternative_diagnostics":alt_decisions,
        "before":{"status":original_draft["status"],"supportedCount":original_draft["supportedCount"]},
        "after":{"stage":stage.get("stage"),"readyForPublication":stage.get("readyForPublication",False),
                 "seo":stage.get("seo",{}).get("decision"),"qualityGate":stage.get("qualityGate",{}).get("decision"),
                 "humanReview":stage.get("humanReview","MISSING"),"publicationGate":stage.get("publicationGate",{}).get("decision")},
        "blocked":["live HTTP and URL discovery","new model claim extraction and semantic assessment","Human Review decision","deploy"],
        "archived_attempts_checked":len(all_attempts),
        "archived_integrity_failures":sum(not a["size_verified"] or not a["prefix_verified"] for a in all_attempts),
        "material_version_policy":"exact whitespace-normalized match to original source-materials; unmatched archived versions excluded",
        "original_human_review":"MISSING: no approval fabricated"}
    save(out/"comparison.json",summary)
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    if not args.out.resolve().is_relative_to(root):raise ValueError("output_must_be_inside_MegaCatalog-v2")
    raw=args.input/"raw-http/2026-12-28"
    summaries=[recheck(run,args.out,raw) for run in sorted((args.input/"raw").glob("*/*/*")) if (run/"report.json").is_file()]
    save(args.out/"summary.json",{"snapshot_sha":SNAPSHOT,"mode":"OFFLINE_SAVED_REAL_DATA","cards":summaries,"live":"BLOCKED"})
    for s in summaries:print(s["slug"],"sources",s["source_materials_before"],"->",s["source_materials_after"],"claims",s["claims_before"],"->",s["claims_after"],s["after"])


if __name__=="__main__":main()

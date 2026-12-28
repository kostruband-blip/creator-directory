"""Reporting semantics only. Missing legacy gate data is never approval."""

def publication_summary(items):
    automatic = [x for x in items if isinstance(x, dict) and x.get("slug")]
    approved, awaiting, published, current_automatic = [], [], [], []
    for item in automatic:
        status = item.get("publicationStatus") or {}
        if not isinstance(status,dict):
            continue
        if status.get("automaticApproved") is True:
            current_automatic.append(item["slug"])
        gate = status.get("publicationGate") or {}
        if not isinstance(gate,dict):
            continue
        bound = status.get("runId") == item.get("runId") and bool(status.get("cardVersionId"))
        if (bound and status.get("readyForPublication") is True and status.get("sourceMaterialsVerified") is True
                and status.get("indexabilityPassed") is True and status.get("automaticApproved") is True
                and gate.get("readyForPublication") is True and gate.get("humanApproved") is True
                and gate.get("seoApproved") is True and gate.get("qualityGateApproved") is True
                and gate.get("decision") == "APPROVE"
                and gate.get("nextPublishedVersionId") == status["cardVersionId"]):
            approved.append(item["slug"])
        if status.get("stage") == "awaiting_human_review":
            awaiting.append(item["slug"])
        if bound and status.get("published") is True and status.get("previousPublishedVersionId") == status["cardVersionId"]:
            published.append(item["slug"])
    return {"approved_count": len(set(approved)), "approved_slugs": sorted(set(approved)),
            "auto_approved_count": len(set(current_automatic)),
            "auto_approved_slugs": sorted(set(current_automatic)),
            "historical_auto_candidate_count": len({x["slug"] for x in automatic}),
            "awaiting_human_review_count": len(set(awaiting)), "published_count": len(set(published)),
            "approval_criterion": "current-version Publication Gate APPROVE including Human Review and verified sources",
            "deployment_means_publication_approval": False}

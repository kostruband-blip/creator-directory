from scripts.paths_cfg import mc_data, mc_root
import json, os, pathlib, re, sys
from urllib.parse import urljoin, urlparse
from research.gemini_dispatcher import generate_content
from research.gemini_pipeline import (
    _classify_source_type, _fetch_with_fallback, _resolve_source_text,
)
from scripts.pipeline_guards import parse_json_resilient

_WS = lambda s: re.sub(r"\s+", " ", str(s or "")).strip()
_SUBPATHS = ("/tutorials", "/guides", "/use-cases", "/examples", "/docs", "/blog")


def _product_brand(bundle: dict, base_url: str) -> str:
    """Бренд основного продукта для проверки альтернатив."""
    name = _WS(bundle.get("itemName") or "")
    # Первый содержательный токен названия — бренд (e.g. "Reading Eggs").
    toks = [t for t in re.findall(r"[A-Za-zа-яё][\wа-яё-]*", name) if t.lower() not in {
        "the", "a", "an", "and", "for", "with", "online", "platform",
    }]
    brand = toks[0] if toks else ""
    host = (urlparse(base_url or "").hostname or "").lower().removeprefix("www.")
    return brand or host


def _brand_root(brand: str) -> str:
    """Корень бренда: первый ключевой токен, больше не разбиваем."""
    return (brand or "").lower().strip()


def _same_brand_or_company(name: str, brand: str) -> bool:
    """Признак совпадения бренда/компании альтернативы с основным продуктом."""
    if not name or not brand:
        return False
    n = name.lower().strip()
    b = _brand_root(brand)
    if not b:
        return False
    # Полное или частичное совпадение бренда.
    if n == b or b in n or n in b:
        return True
    # Бренд-токены перекрываются по значимым словам.
    n_toks = {t for t in re.findall(r"[a-zа-яё][\wа-яё-]*", n)}
    b_toks = {t for t in re.findall(r"[a-zа-яё][\wа-яё-]*", b)}
    if b_toks and (b_toks <= n_toks or n_toks & b_toks):
        return True
    return False


def _brand_ownership_confirmed(name: str, brand: str, page_texts: list[str]) -> bool:
    """Принадлежность альтернативы бренду подтверждена текстами страниц.

    Не подтверждённая принадлежность — альтернатива остаётся на
    проверке (ownership_unverified), не объявляется собственным.
    """
    if not name or not brand:
        return False
    blob = " ".join(page_texts)
    b = _brand_root(brand)
    n_low = (name or "").lower().strip()
    # Явное ownership-отношение: "is a product of <brand>", "by <brand>",
    # "owned by <brand>", "a <brand> product", "бренд <brand>", etc.
    # Просто brand/company + совпадение бренда НЕ подтвердит принадлежность.
    esc = re.escape(b or "")
    ownership_re = re.compile(
        r"(is a (product|service) of|owned by|a product of|by\s+" + esc +
        r"|" + esc + r"\s+product|product of\s+" + esc +
        r"|бренд\s+" + esc + r"|продукт\s+" + esc +
        r"|принадлежит\s+" + esc + r"|от\s+" + esc + r")",
        re.I)
    if b and ownership_re.search(blob) and _same_brand_or_company(name, brand):
        return True
    return False


def _is_brand_product(name: str, brand: str) -> bool:
    """Альтернатива — продукт того же бренда (product), не компания."""
    n = (name or "").lower()
    b = _brand_root(brand)
    # "Reading Eggs Math" — продукт бренда Reading Eggs.
    if b and n.startswith(b):
        return True
    # "Product X by <brand>" / "<brand> <product>".
    if b and re.search(rf"\b{re.escape(b)}\b", n):
        return True
    return False


def _is_own_feature(name: str, item_name: str, page_texts: list[str]) -> bool:
    """Альтернатива — собственная функция/возможность основного продукта."""
    if not name:
        return False
    n = name.lower().strip()
    base = _WS(item_name).lower()
    # Под pangalan и ключевые функции продукта.
    blob = " ".join(page_texts).lower()
    # Собственная функция: упоминание name в тексте продукта + короткий
    # names производных.
    if base and (base in n or n in base) and len(n) <= len(base) + 12:
        return True
    if n and n in blob and len(n) <= 40:
        # Функция продукта, упомянутая в его же тексте.
        feat_markers = (
            "feature", "возможность", "функция", "capability", "опция",
        )
        if any(m in n for m in feat_markers):
            return True
    return False

# ---------------------------------------------------------------------------
# AUD-08: семантическая проверка use-case шагов.
# Проximity/window matching НЕ используется как доказательство — связь
# действие-объект подтверждается production semantic verifier
# (research/semantic_verifier.py). Lexical coverage — метрика, не доказательство.

_STEP_STOP = {
    "the", "a", "an", "and", "or", "for", "with", "to", "of", "in", "on",
    "и", "с", "для", "по", "в", "на", "что", "это", "но", "не",
}


def _split_step_components(step: str) -> tuple[str, str, str]:
    """Выделить (действие, объект, результат) из шага workflow.

    Само выделение НЕ является доказательством — это подготовка к
    семантической проверке. Если действие или объект не выделены —
    пустые компоненты (шаг не получит supported).
    """
    if not isinstance(step, str) or not _WS(step):
        return "", "", ""
    s = _WS(step).strip()
    toks = [t for t in re.findall(r"[A-Za-zа-яё][\wа-яё-]*", s)]
    if not toks:
        return "", "", ""
    action = toks[0].lower()
    obj_toks = [t for t in toks[1:] if t.lower() not in _STEP_STOP]
    object_ = " ".join(obj_toks)
    return action, object_, ""


def _semantic_supports_step(step: str, quote: str, source_url: str,
                            verifier=None, claim_id: str | None = None
                            ) -> tuple[bool, str]:
    """AUD-08: семантическая поддержка шага цитатой через production
    semantic verifier. Возвращает (подтверждён, причина).

    1. Действие и объект должны быть выделены.
    2. Цитата должна быть привязана к проверенному source_url.
    3. Связь действие-объект подтверждается production verifier —
       не подстрока, не proximity.
    4. inconclusive / отсутствующий ответ / невозможность проверить —
       не supported.

    IMPORTANT (AUD-08 audit): claim_id — явная привязка шага к конкретному
    claim. Если claim_id не задан, verifier НЕ может реиспользовать вердикт
    чужого claim для этого шага: шаг остаётся неподтверждённым
    (verifier_requires_claim_binding). Прямая привязка предотвращает
    повторное использование положительного вердикта для другого
    доказательного контекста.
    """
    if not _WS(step) or not _WS(quote):
        return False, "missing_step_or_quote"
    action, obj, _ = _split_step_components(step)
    if not action or not obj:
        return False, "action_or_object_not_identified"
    if not _WS(source_url):
        return False, "quote_source_not_bound"
    if claim_id is None:
        # AUD-08: без явной привязки claim_id вердикт чужого claim не
        # может подтвердить этот шаг — не supported.
        return False, "claim_id_not_bound"
    if verifier is None:
        # Production-verifier не предоставлен — не выдавать supported.
        return False, "verifier_not_available"
    try:
        verdict = verifier(step, quote, source_url, claim_id=claim_id)
    except TypeError:
        # Verifier без аргумента claim_id (старый контракт) —
        # не позволяем ему подтвердить связь без привязки.
        return False, "verifier_requires_claim_binding"
    except Exception:
        return False, "verifier_failed"
    if verdict == "entailed":
        return True, "semantic_supported"
    if verdict == "contradicted":
        return False, "contradicted"
    return False, f"verifier_{verdict or 'no_response'}"


# ---------------------------------------------------------------------------
# AUD-07: доказательная независимость альтернатив.

_NEGATION = re.compile(
    r"\b(not|never|no|isn't|aren't|doesn't|does not|never|не|нельзя|"
    r"не является|не конкурент|нет альтернативы|не альтернатива)\b",
    re.I)
_FOREIGN_ATTRIBUTION = re.compile(
    r"(они говорят|по мнению|according to|they say|company claims|"
    r"как утверждают|по заявлению)", re.I)
_INDEPENDENCE_MARKERS = re.compile(
    r"(is an alternative|alternatives to|competitor to|is a competitor|"
    r"alternative to|конкурент|альтернатива)", re.I)


def _independence_confirmed(name: str, quote: str, brand: str,
                            source_url: str, source_text: str
                            ) -> tuple[bool, str]:
    """AUD-07: независимость подтверждена утверждением, связанным с
    конкретным кандидатом в конкретном источнике.

    Условия: кандидат прямо в цитате; утверждение независимости в
    том же фрагменте; нет отрицания; нет пересказа чужого утверждения;
    не собственный бренд. Иначе — False (ownership_unverified/insufficient).
    """
    name_low = _WS(name).lower()
    quote_low = _WS(quote).lower()
    if not name_low or not quote_low:
        return False, "missing_candidate_or_quote"
    # 1. Кандидат прямо в цитате.
    if name_low not in quote_low:
        return False, "candidate_not_in_quote"
    # 2. Утверждение независимости в том же фрагменте цитаты.
    if not _INDEPENDENCE_MARKERS.search(quote_low):
        return False, "no_independence_statement_in_quote"
    # 3. Контекст не содержит отрицания независимости.
    if _NEGATION.search(quote_low):
        return False, "negated_in_quote"
    # 4. Контекст не только пересказ чужого утверждения.
    if _FOREIGN_ATTRIBUTION.search(quote_low):
        return False, "foreign_attribution_only"
    # 5. Не собственный бренд (принадлежность — отдельный контекст).
    if _brand_ownership_confirmed(name, brand, [source_text or ""]):
        return False, "candidate_is_own_brand"
    return True, "independence_statement_bound_to_candidate"


def _relationship_evidence(name: str, item_name: str, source_map: dict) -> dict | None:
    """Explicit, candidate-bound relationship sentences, not name/category overlap.

    source_map must contain official, validated pages at production call sites.
    The same owner must be evidenced separately for the candidate and subject.
    No product-name blacklist or integration/technology-platform inference.
    """
    import hashlib
    def bound(value):
        return r"(?<!\w)" + re.escape(value) + r"(?!\w)"
    owners = {}
    for product in (name,item_name):
        found = []
        for url,text in source_map.items():
            for sentence in re.split(r"[.\n;]+", str(text)):
                pattern = bound(product)+r"\s+(?:is|was)\s+(?:a |an )?(?:product|brand|service|subsidiary|company)\s+(?:of|owned by)\s+([^.;\n]+)"
                reverse = r"([^.;\n]+?)\s+(?:owns|acquired)\s+"+bound(product)+r"$"
                owned = bound(product)+r"\s+(?:is|was)\s+owned by\s+([^.;\n]+)"
                branded = bound(product)+r"\s+(?:is|was)\s+(?:a |an )([^.;\n]+?)\s+(?:company|product|brand)$"
                match = (re.search(pattern,sentence,re.I) or re.search(owned,sentence,re.I)
                         or re.search(branded,sentence.strip(),re.I) or re.search(reverse,sentence.strip(),re.I))
                if match and not _NEGATION.search(sentence):
                    owner = re.sub(r"[^\w]","",match.group(1).lower())
                    found.append((owner,url,sentence.strip(),hashlib.sha256(str(text).encode()).hexdigest()))
        owners[product]=found
    def decision(reason, entries, established_entity=None):
        return {
            "reason": reason,
            "relationship": reason,
            "relationship_type": reason,
            "diagnostic_basis": reason,
            "established_entity": established_entity,
            "verification_status": "verified",
            "relationship_evidence": [
                {"source_url": u, "quote": q, "source_text_sha256": h}
                for _, u, q, h in entries
            ],
        }
    for owner,url,quote,digest in owners.get(name,[]):
        if owner==re.sub(r"[^\w]","",item_name.lower()):
            return decision("same_company_product",[(owner,url,quote,digest)],established_entity=owner or item_name)
        for target in owners.get(item_name,[]):
            if owner and owner==target[0]:
                return decision("same_company_product",[(owner,url,quote,digest),target],established_entity=owner)
    for url,text in source_map.items():
        for sentence in re.split(r"[.\n;]+",str(text)):
            if _NEGATION.search(sentence):continue
            for relation, pattern in (
                ("same_brand_product",bound(name)+r"\s+is\s+(?:a |an )?(?:product|line|app|sub[- ]brand)\s+(?:under|within|in)\s+the\s+"+bound(item_name)+r"\s+brand"),
                ("own_feature",bound(name)+r"\s+is\s+(?:a |an )?(?:built-in )?feature of\s+"+bound(item_name)),
                ("white_label",bound(name)+r"\s+is\s+(?:a |an )?white[- ]label (?:product|solution|offering) (?:of|for)\s+"+bound(item_name)),
                ("partner_program",bound(name)+r"\s+is\s+(?:part of |a product in )?"+bound(item_name)+r"(?:'s)?\s+(?:partner|reseller) (?:program|offering)")):
                if re.search(pattern,sentence,re.I):
                    return decision(relation,[("",url,sentence.strip(),hashlib.sha256(str(text).encode()).hexdigest())],established_entity=item_name)
    return None


def classify_alternative(alt: dict, item_name: str, brand: str,
                         source_map: dict, *, official_sources=None,
                         source_checked_at: dict | None = None,
                         checked_at: str | None = None,
                         final_decision_override: str | None = None) -> dict:
    """Evidence-based alternative candidate verification.

    No hardcoded brand ownership lists (no Piknik / Sago Mini / Toca Boca /
    Originator hardcoding). Shared integrations, subscriptions, or partnerships
    alone never emit same_company_product. `independence_unverified` means
    only insufficient evidence — neither independence nor ownership.
    `final_decision` is stored separately from `diagnostic_basis`.
    """
    from datetime import datetime, timezone
    name,quote,su=(_WS(alt.get(k)) for k in ("name","exact_quote","source_url"))
    actual_checked_at = (
        (source_checked_at or {}).get(su)
        or checked_at
        or alt.get("checked_at")
        or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )
    base={
        "candidate_name": name or None,
        "candidate_url": alt.get("url"),
        "source_url": su or None,
        "checked_at": actual_checked_at if su else None,
        "quote": quote or None,
        "established_entity": None,
        "relationship_type": None,
        "diagnostic_basis": "independence_unverified",
        "relationship_evidence": [],
    }
    official = source_map if official_sources is None else {u:t for u,t in source_map.items() if u in official_sources}
    relation = _relationship_evidence(name,item_name,official) if name else None
    if relation:
        rel_src = (relation.get("relationship_evidence") or [{}])[0].get("source_url") or su or None
        rel_checked = (source_checked_at or {}).get(rel_src) or actual_checked_at
        final_dec = final_decision_override if final_decision_override in {"include", "exclude", "pending_review"} else "exclude"
        return {
            **base,
            **relation,
            "source_url": rel_src,
            "checked_at": rel_checked,
            "decision": "rejected" if final_dec != "include" else "accepted",
            "final_decision": final_dec,
            "evidence_kind": "official_relationship_statement",
        }
    if not name or not quote or len(quote)<10 or su not in source_map or quote.lower() not in source_map[su].lower():
        reason="ownership_unverified" if name and _same_brand_or_company(name,brand) else "not_comparable"
        final_dec = final_decision_override if final_decision_override in {"include", "exclude", "pending_review"} else "exclude"
        return {
            **base,
            "decision": "rejected",
            "final_decision": final_dec,
            "reason": reason,
            "relationship_type": "unverified",
            "diagnostic_basis": "independence_unverified",
            "verification_status": "unverified",
        }
    # A similar name, integration, subscription, or common partner alone is not ownership.
    confirmed,kind=_independence_confirmed(name,quote,"",su,source_map[su])
    if not confirmed:
        final_dec = final_decision_override if final_decision_override in {"include", "exclude", "pending_review"} else "pending_review"
        return {
            **base,
            "decision": "rejected",
            "final_decision": final_dec,
            "reason": "independence_unverified",
            "relationship_type": "unverified",
            "diagnostic_basis": "independence_unverified",
            "evidence_kind": kind,
            "verification_status": "unverified",
        }
    final_dec = final_decision_override if final_decision_override in {"include", "exclude", "pending_review"} else "include"
    return {
        **base,
        "decision": "accepted" if final_dec == "include" else "rejected",
        "final_decision": final_dec,
        "relationship_type": "independent",
        "diagnostic_basis": "independence_unverified" if final_dec == "pending_review" else "independent_verified",
        "established_entity": name,
        "relationship_evidence": [{"source_url": su, "quote": quote}],
        "evidence_kind": kind,
        "accept_reason": "independence_statement_bound_to_candidate",
        "verification_status": "verified",
    }


def validate_use_case(uc: dict, page_texts: list[str], *,
                      canonical_index: dict | None = None,
                      verifier=None) -> tuple[str, list[str]]:
    missing = []
    if not isinstance(uc, dict):
        return "insufficient", ["invalid_object"]
    if not _WS(uc.get("problem")):
        missing.append("missing_problem")
    workflow = [w for w in (uc.get("workflow") or []) if _WS(w)]
    if not workflow:
        missing.append("missing_workflow")
    ev_list = uc.get("evidence") or []
    verified = []

    def _resolve_for_evidence(u):
        """AUD-05: разрешение evidence по каноническому представлению.

        Невалидный URL — никакого fallback на raw-строку; конфликт —
        не подтверждает. Обратная совместимость: индекс не предоставлен
        и page_texts — список строк — legacy-проверка по страницам.
        """
        if canonical_index is not None:
            return _resolve_source_text(canonical_index, u)
        if not isinstance(u, str) or not u.strip():
            return None, "invalid_source_url"
        if isinstance(page_texts, dict):
            if u in page_texts:
                return page_texts[u], "ok"
            return None, "source_not_found"
        # legacy: page_texts — список текстов страниц (обратная совместимость).
        return "\n".join(page_texts), "ok"

    for ev in ev_list:
        if not isinstance(ev, dict):
            continue
        u = _WS(ev.get("source_url"))
        q = _WS(ev.get("exact_quote"))
        if len(u) < 8 or len(q) < 12:
            continue
        text, status = _resolve_for_evidence(u)
        if status != "ok":
            ev["evidence_status"] = status
            continue
        if status == "ok" and canonical_index is not None and text is not None:
            # AUD-03: неоднозначность цитаты в доказательстве.
            from research.gemini_pipeline import _count_occurrences_for_mode
            occ = _count_occurrences_for_mode(text, q, "exact")
            if occ > 1:
                ev["ambiguous_quote"] = True
                ev["quote_occurrences"] = occ
        if text is None:
            continue
        # Доказательство должно встречаться в конкретном источнике.
        if q.lower() in text.lower():
            verified.append(ev)
    uc["evidence"] = verified
    if not verified:
        missing.append("no_verified_quote")
        return "insufficient", missing
    if missing:
        return "insufficient", missing

    # AUD-08: семантическая проверка шагов. Leксическое покрытие —
    # только диагностическая метрика, не доказательство.
    def _significant_tokens(text: str) -> set[str]:
        toks = {t for t in re.findall(r"[a-z0-9а-яё]{4,}", text.lower())}
        toks -= {"что", "это", "также", "таким", "как", "из", "для",
                 "не", "но", "и", "с", "по", "в"}
        return toks

    ev_blob = " ".join(
        f"{e.get('supports', '')} {e.get('exact_quote', '')}".lower()
        for e in verified
    )
    ev_toks = _significant_tokens(ev_blob)

    def _best_evidence_for_step(step):
        """Выбор evidence для шага: по лексическому покрытию (диагностика),
        но доказательство — от semantic verifier, не от покрытия."""
        step_toks = _significant_tokens(step)
        best, best_cov = None, -1.0
        for ev in verified:
            q = _WS(ev.get("exact_quote"))
            q_toks = _significant_tokens(q)
            if not q_toks:
                continue
            cov = len(step_toks & q_toks) / len(step_toks or {"x"})
            if cov > best_cov:
                best, best_cov = ev, cov
        return best

    supported_steps = 0
    for step in workflow:
        action, obj, _ = _split_step_components(step)
        if not action or not obj:
            # AUD-08: не выделены действие/объект — не supported.
            missing.append("step_components_not_identified")
            continue
        ev = _best_evidence_for_step(step)
        if ev is None:
            missing.append("step_no_evidence")
            continue
        quote = _WS(ev.get("exact_quote"))
        su = _WS(ev.get("source_url"))
        # AUD-08: явная привязка step -> claim (claim_id). Без неё вердикт
        # чужого claim не может подтвердить этот шаг.
        claim_id = _WS(ev.get("claim_id")) or None
        semantic_ok, sem_reason = _semantic_supports_step(
            step, quote, su, verifier, claim_id=claim_id)
        step_toks = _significant_tokens(step)
        lexical = len(step_toks & ev_toks) / len(step_toks or {"x"})
        if semantic_ok:
            supported_steps += 1
        else:
            missing.append(f"step_not_supported:{sem_reason}(lexical={lexical:.2f})")
    if supported_steps >= len(workflow):
        return "supported", []
    missing.append(f"partial_workflow_{supported_steps}_of_{len(workflow)}")
    return "partial", missing

def _collect_pages(base_url: str, bundle: dict, run_dir=None) -> list[dict]:
    urls = []
    for s in bundle.get("sources") or []:
        u = _WS(s.get("url"))
        if u.startswith("http") and u not in urls:
            urls.append(u)
    if base_url.startswith("http"):
        parsed = urlparse(base_url)
        root = f"{parsed.scheme}://{parsed.netloc}"
        for sp in _SUBPATHS:
            cand = urljoin(root + "/", sp.lstrip("/"))
            if cand not in urls:
                urls.append(cand)
    pages = []
    from research.automatic_pipeline import write_raw_http
    from research.content_validator import classify_page, classify_fetch_failure
    diagnostics = []
    for u in urls[:6]:
        try:
            pg = _fetch_with_fallback(u)
        except Exception as error:
            info = classify_fetch_failure(error)
            failed = getattr(error, "page", {})
            if run_dir is not None:
                write_raw_http(run_dir, getattr(error,"request_id",None) or os.urandom(16).hex(),
                    {**failed,**info,"requested_url":u},"fetch_failed",run_dir.name)
            diagnostics.append({"requested_url":u,"final_url":None,
                "request_id":getattr(error,"request_id",None),"run_id":run_dir.name if run_dir else None,**info})
            continue
        validation = classify_page(pg)
        pg.update(validation)
        raw = None
        rid = pg.get("request_id") or os.urandom(16).hex()
        if run_dir is not None:
            raw = write_raw_http(run_dir, rid, pg, validation["content_status"],run_dir.name)
            if raw.get("save_error"):
                validation.update(usable=False,reason="raw_archive_unavailable")
        diagnostics.append({"requested_url":u,"final_url":pg.get("final_url"),"request_id":rid,
            "run_id":run_dir.name if run_dir else None,**validation,"raw_http":raw})
        if not validation["usable"]:
            continue
        txt = pg.get("text") or ""
        if len(txt) >= 350:
            import hashlib
            body_hash = (raw or {}).get("sha256")
            pages.append({
                "url": pg.get("url") or u,"requested_url":u,"final_url":pg.get("final_url"),
                "type": _classify_source_type(pg.get("url") or u, base_url),
                "source_type": _classify_source_type(pg.get("url") or u, base_url),
                "content_type":pg.get("content_type"),**validation,
                "text":txt, "request_id":rid,"raw_http":raw,"body_sha256":body_hash,
                "run_id":run_dir.name if run_dir else None,
                "material_id":hashlib.sha256((str(run_dir)+":"+rid+":"+str(body_hash)).encode()).hexdigest(),
            })
    from research.gemini_pipeline import _gemini_dedup_key
    versions = {}
    for page in pages:
        key,digest = _gemini_dedup_key(page,page["url"])
        versions.setdefault(key,set()).add(digest)
    conflicting = {key for key,digests in versions.items() if len(digests)>1}
    rejected_ids = {page["request_id"] for page in pages
                    if _gemini_dedup_key(page,page["url"])[0] in conflicting}
    for row in diagnostics:
        if row.get("request_id") in rejected_ids:
            row.update(usable=False,content_status="source_conflict",reason="conflicting_canonical_url_versions")
    pages = [page for page in pages if page["request_id"] not in rejected_ids]
    if run_dir is not None:
        (run_dir/"use-case-source-materials.json").write_text(json.dumps(pages,ensure_ascii=False,indent=2)+"\n")
        (run_dir/"use-case-fetch-results.json").write_text(json.dumps(diagnostics,ensure_ascii=False,indent=2)+"\n")
    return pages

def _pages_from_saved_run(run_dir: pathlib.Path, loaded=None) -> tuple[list[dict], dict]:
    """Вариант B: страницы берутся из source-materials.json текущего run_id.

    Повторного HTTP-прохода нет. Каждая страница проходит тот же fail-closed
    контроль, что и в source_materials.load_run_materials (raw-индекс текущего
    запуска, sha256 тела, classify_page). Непроверяемые материалы отбрасываются
    с причиной, а не загружаются из сети.
    """
    if loaded is None:
        from research.source_materials import load_run_materials
        loaded = load_run_materials(run_dir)
    materials, rejected = loaded
    pages = []
    for material in materials:
        text = material.get("text") or ""
        if len(text) < 350:
            continue
        url = material.get("url") or material.get("final_url")
        pages.append({
            **material,
            "url": url,
            "requested_url": material.get("requested_url") or url,
            "type": material.get("source_type"),
            "source_type": material.get("source_type"),
            "body_sha256": material.get("body_sha256"),
            "run_id": run_dir.name,
        })
    return pages, {"materials_loaded": len(materials), "rejected": rejected}


def run_for_slug(slug: str) -> dict:
    runs_dir = mc_data() / "research" / slug / "gemini-runs"
    if not runs_dir.exists():
        return {"slug": slug, "status": "no_runs"}
    runs = sorted(p for p in runs_dir.iterdir() if (p / "evidence-store-bundle.json").exists())
    if not runs:
        return {"slug": slug, "status": "no_bundle"}
    run_dir = runs[-1]
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    # AUD-09: schema gate до использования содержимого.
    from scripts.schema_version import validate_artifact_version
    validate_artifact_version(bundle, "evidence-store")
    from research.source_materials import trusted_claim_ids, load_run_materials
    # Один проход по source-materials.json текущего run_id: SHA-256 тел проверяется
    # один раз, результат передаётся дальше (trust, страницы, old-hash).
    loaded = load_run_materials(run_dir)
    trusted_ids, _ = trusted_claim_ids(bundle, run_dir, loaded=loaded)
    saved_materials, _ = loaded
    item_name = bundle.get("itemName") or slug
    base_url = next(
        (s.get("url") for s in (bundle.get("sources") or []) if s.get("type") == "official" and s.get("url")),
        "",
    )
    # Вариант B: без HTTP. Источник — source-materials.json текущего run_id.
    pages, materials_diag = _pages_from_saved_run(run_dir, loaded=loaded)
    stage = {
        "run_id": run_dir.name,
        "http_requests": 0,
        "pages_used": len(pages),
        "materials_loaded": materials_diag["materials_loaded"],
        "rejected": materials_diag["rejected"],
    }
    (run_dir / "use-case-stage.json").write_text(json.dumps(stage, ensure_ascii=False, indent=2), encoding="utf-8")
    if not pages:
        payload = {
            "run_id": run_dir.name,
            "evidence_status": "insufficient",
            "use_cases": [],
            "alternatives": [],
            "missing_evidence": ["No verified source-materials for this run_id"],
        }
        (run_dir / "use-cases.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"slug": slug, "supported": 0, "partial": 0, "run_id": run_dir.name}

    prompt = (
        f"ROLE: Use Case Research Agent for Mega Catalog.\nPRODUCT: {item_name}\n"
        "RULES: Never invent a use case, feature, workflow step, or metric. "
        "Copy exact_quote verbatim from SOURCES below. "
        "Separate confirmed developer docs (class A) from user experience (class B). "
        "Опиши use cases как реальные жизненные ситуации пользователя — естественным, "
        "разговорным языком, без канцелярских и шаблонных формулировок; каждый workflow — "
        "как шаги, которые человек реально делает.\n"
        "В SOURCES обычно 1-3 реально загруженные страницы. Развивайте use case на их основе: "
        "каждый workflow — 2-4 конкретных шага, сформулированных по тексту страниц (не "
        "подставляйте дублирующие страницы и не придумывайте URL). Если по содержимому "
        "страниц шагов для сценария не хватает — не выдумывайте шаги, заполните "
        "limitations/missing_evidence указанием, каких страниц не хватает.\n"
        "Return JSON object only: "
        '{"use_cases":[{"use_case_id":"uc-1","problem":"проблема пользователя, естественный русский",'
        '"target_user":"кто это","workflow":["шаги на естественном русском"],'
        '"expected_output":"что получает пользователь","required_features":[],'
        '"limitations":[],"missing_evidence":["что не хватает для подтверждения"],'
        '"evidence":[{"source_url":"","source_type":"","exact_quote":"","supports":""}]}],'
        '"alternatives":[{"name":"","note":"на естественном русском","exact_quote":"","source_url":""}]}\n'
        "SOURCES:\n" + json.dumps(pages, ensure_ascii=False)
    )
    res = generate_content(
        prompt,
        temperature=0.1,
        max_output_tokens=6144,
        system_instruction="Return valid JSON only.",
    )
    parsed = parse_json_resilient(res.get("text") or "{}")
    raw_ucs = parsed.get("use_cases", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
    raw_alts = parsed.get("alternatives", []) if isinstance(parsed, dict) else []
    page_texts = [p["text"].lower() for p in pages]

    # AUD-05/08: канонический индекс страниц + verifier из сохранённых
    # ответов production semantic verifier (никакие платные вызовы).
    from research.gemini_pipeline import _build_canonical_page_index
    canonical_index = _build_canonical_page_index(
        {p.get("url", ""): p.get("text", "") for p in pages})
    assessments = {}
    ass_path = run_dir / "semantic-assessments.json"
    if ass_path.exists():
        try:
            ass = json.loads(ass_path.read_text(encoding="utf-8"))
            assessments = ass.get("assessments") or {}
        except (json.JSONDecodeError, OSError):
            assessments = {}
    claims_by_statement = {}
    for c in bundle.get("claims") or []:
        if isinstance(c, dict) and c.get("id") in trusted_ids and c.get("statement"):
            claims_by_statement[_WS(c["statement"]).lower()] = c.get("id")

    def _verifier(statement, excerpt, source_url, claim_id=None):
        """Soхранённый ответ verifier по statement claim."""
        cid = claims_by_statement.get(_WS(statement).lower())
        if not cid or cid != claim_id:
            return None
        from research.research_engine import canonicalize_url
        canonical = canonicalize_url(source_url)
        old_hashes = {m.get("body_sha256") for m in saved_materials
                      if canonicalize_url(m.get("url") or "")==canonical}
        fresh_hashes = {(p.get("raw_http") or {}).get("sha256") for p in pages
                        if canonicalize_url(p.get("url") or "")==canonical}
        if not old_hashes or None in fresh_hashes or fresh_hashes != old_hashes:
            return None
        claim = next((c for c in bundle.get("claims",[]) if c.get("id")==cid),{})
        source_ids = {s["id"] for s in bundle.get("sources",[]) if canonicalize_url(s.get("url") or "")==canonicalize_url(source_url)}
        if not any(e.get("id") in claim.get("evidenceIds",[]) and e.get("sourceId") in source_ids
                   and _WS(e.get("excerpt"))==_WS(excerpt) for e in bundle.get("evidence",[])):
            return None
        rec = assessments.get(cid) or {}
        v = rec.get("verdict")
        return v if v in ("entailed", "inconclusive", "contradicted") else None

    checked_ucs = []
    for i, uc in enumerate(raw_ucs, 1):
        for evidence in uc.get("evidence") or []:
            matches = [page for page in pages if page.get("url")==evidence.get("source_url")]
            if len(matches)==1:
                evidence.update({k:matches[0].get(k) for k in ("request_id","run_id","material_id","body_sha256","raw_http")})
        status, miss = validate_use_case(
            uc, page_texts, canonical_index=canonical_index,
            verifier=_verifier)
        uc.setdefault("use_case_id", f"uc-{i}")
        uc["evidence_status"] = status
        uc["missing_evidence"] = miss
        checked_ucs.append(uc)

    # Блок 5: альтернативы отклоняются с конкретной причиной. При
    # неподтверждённой принадлежности (same_brand/same_company) альтернатива
    # не объявляется собственным продуктом — остаётся на проверке
    # (ownership_unverified). Нуль валидных внешних альтернатив —
    # диагностика, не тихое отбрасывание.
    brand = _product_brand(bundle, base_url)

    # AUD-07: классификация через classify_alternative — принятые
    # альтернативы сохраняют URL/цитату/тип свидетельства/причину.
    source_map = {p.get("url", ""): p.get("text", "") for p in pages}
    checked_alts = []
    rejected_alts = []
    for alt in raw_alts:
        if not isinstance(alt, dict):
            rejected_alts.append({"name": "", "reason": "not_comparable"})
            continue
        result = classify_alternative(alt, item_name, brand, source_map,
            official_sources={p["url"] for p in pages if p.get("type") in {"official","docs","pricing"}})
        if result.get("decision") == "accepted":
            checked_alts.append(alt)
            checked_alts[-1]["accept_evidence"] = {
                "source_url": result.get("source_url"),
                "quote": result.get("quote"),
                "evidence_kind": result.get("evidence_kind"),
                "accept_reason": result.get("accept_reason"),
            }
        else:
            rejected_alts.append({"name":_WS(alt.get("name")) or None, **result})
    # Нуль валидных внешних альтернатив — явная диагностика.
    alternatives_diagnostics = {
        "valid_count": len(checked_alts),
        "rejected_count": len(rejected_alts),
        "rejected": rejected_alts,
        "zero_valid_alternatives": len(checked_alts) == 0,
    }
    sup_n = sum(1 for u in checked_ucs if u["evidence_status"] == "supported")
    par_n = sum(1 for u in checked_ucs if u["evidence_status"] == "partial")
    overall = "supported" if sup_n else ("partial" if par_n else "insufficient")
    payload = {
        "run_id": run_dir.name,
        "evidence_status": overall,
        "use_cases": checked_ucs,
        "alternatives": checked_alts,
        "alternative_diagnostics": alternatives_diagnostics,
        "missing_evidence": [] if sup_n else ["No fully step-verified workflow found"],
    }
    (run_dir / "use-cases.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"USE_CASES_OK {slug}: status={overall} supported={sup_n} partial={par_n} alts={len(checked_alts)}", flush=True)
    return {"slug": slug, "supported": sup_n, "partial": par_n, "alts": len(checked_alts), "run_id": run_dir.name}

def main(argv: list[str]) -> int:
    targets = argv
    if not targets:
        base = mc_data() / "research"
        targets = sorted(d.name for d in base.iterdir() if d.is_dir()) if base.exists() else []
    for sl in targets:
        result = run_for_slug(sl)
        # Точный run_id обработанного запуска — для run-batch / use_case_status.
        if isinstance(result, dict) and result.get("run_id"):
            print(f"UC_RUN_ID={result['run_id']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

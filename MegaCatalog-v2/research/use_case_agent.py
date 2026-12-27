from scripts.paths_cfg import mc_data, mc_root
import json, os, pathlib, re, sys
from urllib.parse import urljoin, urlparse
from research.gemini_dispatcher import generate_content
from research.gemini_pipeline import _classify_source_type, _fetch_with_fallback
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
    # Явное упоминание ownership/company/same-brand в тексте.
    if re.search(
        r"(same (brand|company)|own (brand|company)|бренд|компания)\b",
        blob, re.I) and _same_brand_or_company(name, brand):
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

def validate_use_case(uc: dict, page_texts: list[str]) -> tuple[str, list[str]]:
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
    for ev in ev_list:
        if not isinstance(ev, dict):
            continue
        u = _WS(ev.get("source_url"))
        q = _WS(ev.get("exact_quote"))
        if len(u) >= 8 and len(q) >= 12 and any(q.lower() in pt for pt in page_texts):
            verified.append(ev)
    uc["evidence"] = verified
    if not verified:
        missing.append("no_verified_quote")
        return "insufficient", missing
    if missing:
        return "insufficient", missing
    supported_steps = 0
    # Осмысленная проверка шага: не просто подстрока, а покрытие значимых токенов шага
    # текстом evidence. Это снижает ложные "supported" (шаг формально "совпал" по
    # случайной подстроке, но по сути не подтверждён) — doc §"проверка шага по доказательству".
    def _significant_tokens(text: str) -> set[str]:
        toks = {t for t in re.findall(r"[a-z0-9а-яё]{4,}", text.lower())}
        # убираем слишком распространённые служебные корни, чтобы не качать покрытие пустой лексикой
        toks -= {"что", "это", "также", "таким", "как", "из", "для", "не", "но", "и", "с", "по", "в"}
        return toks

    ev_blob = " ".join(
        f"{e.get('supports', '')} {e.get('exact_quote', '')}".lower() for e in verified
    )
    ev_toks = _significant_tokens(ev_blob)
    for step in workflow:
        step_toks = _significant_tokens(step)
        if not step_toks:
            supported_steps += 1
            continue
        # порог покрытия: по крайней мере половина значимых токенов шага должна
        # присутствовать в подтверждённом evidence (по сути, не по подстроке)
        covered = sum(1 for t in step_toks if t in ev_toks)
        if covered / len(step_toks) >= 0.5:
            supported_steps += 1
    if supported_steps >= len(workflow):
        return "supported", []
    missing.append(f"partial_workflow_{supported_steps}_of_{len(workflow)}")
    return "partial", missing

def _collect_pages(base_url: str, bundle: dict) -> list[dict]:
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
    for u in urls[:6]:
        try:
            pg = _fetch_with_fallback(u)
            txt = _WS(pg.get("text") or pg.get("raw_text") or "")
            if len(txt) >= 350:
                pages.append({
                    "url": pg.get("url") or u,
                    "type": _classify_source_type(pg.get("url") or u, base_url),
                    "text": txt[:8000],
                })
        except Exception:
            continue
    return pages

def run_for_slug(slug: str) -> dict:
    runs_dir = mc_data() / "research" / slug / "gemini-runs"
    if not runs_dir.exists():
        return {"slug": slug, "status": "no_runs"}
    runs = sorted(p for p in runs_dir.iterdir() if (p / "evidence-store-bundle.json").exists())
    if not runs:
        return {"slug": slug, "status": "no_bundle"}
    run_dir = runs[-1]
    bundle = json.loads((run_dir / "evidence-store-bundle.json").read_text(encoding="utf-8"))
    item_name = bundle.get("itemName") or slug
    base_url = next(
        (s.get("url") for s in (bundle.get("sources") or []) if s.get("type") == "official" and s.get("url")),
        "",
    )
    pages = _collect_pages(base_url, bundle)
    if not pages:
        payload = {
            "evidence_status": "insufficient",
            "use_cases": [],
            "alternatives": [],
            "missing_evidence": ["No reachable workflow or tutorial pages found"],
        }
        (run_dir / "use-cases.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"slug": slug, "supported": 0, "partial": 0}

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

    checked_ucs = []
    for i, uc in enumerate(raw_ucs, 1):
        status, miss = validate_use_case(uc, page_texts)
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

    def _rejection_reason(alt: dict) -> str | None:
        """Причина отклонения альтернативы или None приём."""
        name = _WS(alt.get("name"))
        # Одна и та же компания/бренд — это собственный продукт, не
        # альтернатива. Не подтверждённая принадлежность — на проверке.
        if brand and _same_brand_or_company(name, brand):
            if _brand_ownership_confirmed(name, brand, page_texts):
                return "same_brand_product" if _is_brand_product(name, brand) else "same_company_product"
            return "ownership_unverified"
        # Собственная функция/возможность продуктивного продукта.
        if _is_own_feature(name, item_name, page_texts):
            return "own_feature"
        # Недопустимая альтернатива по содержимому/не сравнение.
        if not (_WS(alt.get("exact_quote")) and len(_WS(alt.get("exact_quote"))) >= 10):
            return "not_comparable"
        if not any(_WS(alt.get("exact_quote")).lower() in pt for pt in page_texts):
            return "not_comparable"
        return None

    checked_alts = []
    rejected_alts = []
    for alt in raw_alts:
        if not isinstance(alt, dict):
            rejected_alts.append({"name": "", "reason": "not_comparable"})
            continue
        reason = _rejection_reason(alt)
        if reason is None:
            checked_alts.append(alt)
        else:
            rejected_alts.append({
                "name": _WS(alt.get("name")) or None,
                "reason": reason,
            })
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
        "evidence_status": overall,
        "use_cases": checked_ucs,
        "alternatives": checked_alts,
        "alternative_diagnostics": alternatives_diagnostics,
        "missing_evidence": [] if sup_n else ["No fully step-verified workflow found"],
    }
    (run_dir / "use-cases.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"USE_CASES_OK {slug}: status={overall} supported={sup_n} partial={par_n} alts={len(checked_alts)}", flush=True)
    return {"slug": slug, "supported": sup_n, "partial": par_n, "alts": len(checked_alts)}

if __name__ == "__main__":
    targets = sys.argv[1:]
    if not targets:
        base = mc_data() / "research"
        targets = sorted(d.name for d in base.iterdir() if d.is_dir()) if base.exists() else []
    for sl in targets:
        run_for_slug(sl)

from __future__ import annotations
import os

import argparse
import difflib
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

from discovery.candidate_queue import CandidateQueue
from discovery.discovery_collector import collect_one
from research.automatic_pipeline import (
    app_data_root, fetch_page, safe_filename, utc_now
)
from research.gemini_dispatcher import generate_content
from research.research_engine import (
    build_dossier, canonicalize_url, export_store_bundle, write_dossier
)


ALLOWED_CATEGORIES = {
    "capability", "limit", "pricing",
    "audience", "alternative", "caveat"
}
# Evidence Recovery Fix #3: узкий словарь допустимых преобразований категорий.
# Используют только близкие синонимы; `category` и другие неизвестные
# категории НЕ маппятся — они отклоняются как bad_category.
CATEGORY_SYNONYMS = {
    "subscription": "pricing",
    "plan": "pricing",
    "plans": "pricing",
    "cost": "pricing",
    "fee": "pricing",
    "feature": "capability",
    "features": "capability",
}
# Журнал маппинга: original -> normalized (для аудита, не для доказательства)
_CATEGORY_MAPPINGS: list[dict] = []


def _normalize_category(category) -> str:
    """Привести категорию к допустимой через узкий словарь синонимов.
    Маппинг не меняет статус доказательства Claim: evidenceClass считается
    из итоговой категории, а subscription->pricing / feature->capability
    дают тот же класс (fact), что и непреобразованная категория."""
    cat = str(category or "").strip().lower()
    if cat in ALLOWED_CATEGORIES:
        return cat
    target = CATEGORY_SYNONYMS.get(cat)
    if target:
        _CATEGORY_MAPPINGS.append({"original": cat, "normalized": target})
        return target
    return cat
ALLOWED_KINDS = {"tool", "ai_service", "automation_platform"}

# A/B/C классификация (doc §"разделение факта, опыта и вывода").
# caveat — это подтверждённый пользовательский опыт (отзывы/нюансы), не гарантированный факт.
# Все developer-confirmed категории — подтверждённый факт.
_EVIDENCE_CLASS_BY_CATEGORY = {"caveat": "experience"}


def _evidence_class_for(category: str) -> str:
    return _EVIDENCE_CLASS_BY_CATEGORY.get(category, "fact")


# --- робастная сверка цитаты против текста страницы ---
# Gemini (особенно малые модели) при «копировании verbatim» часто меняет
# умную пунктуацию (’ — «» –), пробелы вокруг пунктуации или немного парфразирует:
# жёсткий substring-check отбрасывает такие claim-ы, хотя факт на странице есть
# (это и было причиной capability=0: quote_not_in_page катил capability-claim-ы).
# Сверка в нормализованном пространстве: сворачивание умной пунктуации в ASCII,
# схлопывание пробелов и пробелов вокруг - ' ", затем фаззи-проверка по
# самому длинному общему блоку с char-level ratio >= 0.85.
_SMART_PUNCT_FOLD = {
    " ": " ",
    "‘": "'", "’": "'",
    "“": '"', "”": '"',
    "–": "-", "—": "-",
}


def _fold_text(s: str) -> str:
    """Нормализация для сверки цитат: сворачивание умной пунктуации в ASCII,
    схлопывание пробелов и пробелов вокруг - ' " (дрейф пунктуации/пробелов
    при «вербатальной копии» modèleй ведёт к false quote_not_in_page)."""
    for src, dst in _SMART_PUNCT_FOLD.items():
        s = s.replace(src, dst)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*([-'\"])\s*", r"\1", s)
    return s.strip()


def _normalize_ws(s: str) -> str:
    """FIX-EVIDENCE-01 (Блок B): нормализация только переводов строк,
    повторяющихся пробелов и NBSP. Не трогает кавычки, тире, цифры,
    валюты, даты, названия и отрицания — используется только для
    технического сравнения цитат."""
    s = s.replace("\xa0", " ")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _ws_norm_with_map(s: str) -> tuple[str, list[int]]:
    """FIX-EVIDENCE-01 (BLOCKER-03): _normalize_ws с отображением
    norm[i] -> индекс в исходном тексте.

    Возвращает (нормализованный текст, pos_map), где pos_map[i] — позиция
    в исходном тексте, из которой взят символ norm[i]. Позволяет
    переводить offsets из нормализованного пространства обратно в
    координаты исходной страницы.
    """
    pairs = [((" " if c == "\xa0" else c), i) for i, c in enumerate(s)]
    out: list[tuple[str, int]] = []
    for c, i in pairs:
        if c.isspace():
            if out and out[-1][0] == " ":
                continue  # схлопываем непрерывный пробел в один
            out.append((" ", i))
        else:
            out.append((c, i))
    while out and out[0][0] == " ":
        out.pop(0)
    while out and out[-1][0] == " ":
        out.pop()
    return "".join(c for c, _ in out), [i for _, i in out]


def _fold_with_map(s: str) -> tuple[str, list[int]]:
    """FIX-EVIDENCE-01 (BLOCKER-03): _fold_text с отображением
    norm[i] -> индекс в исходном тексте.

    Повторяет _fold_text пошагово: сворачивание умной пунктуации (1:1),
    схлопывание пробелов, удаление пробелов вокруг - ' " и strip.
    """
    pairs = [(c, i) for i, c in enumerate(s)]
    for src, dst in _SMART_PUNCT_FOLD.items():
        pairs = [(dst if c == src else c, i) for c, i in pairs]
    out: list[tuple[str, int]] = []
    for c, i in pairs:
        if c.isspace():
            if out and out[-1][0] == " ":
                continue
            out.append((" ", i))
        else:
            out.append((c, i))
    # \s*([-'"])\s* -> \1
    out2: list[tuple[str, int]] = []
    k = 0
    while k < len(out):
        c, i = out[k]
        if c in "-'\"":
            if out2 and out2[-1][0] == " ":
                out2.pop()
            out2.append((c, i))
            k += 1
            while k < len(out) and out[k][0] == " ":
                k += 1
        else:
            out2.append((c, i))
            k += 1
    while out2 and out2[0][0] == " ":
        out2.pop(0)
    while out2 and out2[-1][0] == " ":
        out2.pop()
    return "".join(c for c, _ in out2), [i for _, i in out2]


def _map_span_offsets(pos_map: list[int], idx: int, length: int,
                      limit: int) -> tuple[int, int]:
    """FIX-EVIDENCE-01 (BLOCKER-03): [idx, idx+length) в нормализованном
    пространстве -> координаты исходного текста (limit — его длина)."""
    if not pos_map:
        return 0, 0
    s = pos_map[idx] if 0 <= idx < len(pos_map) else 0
    if length > 0:
        e = pos_map[min(idx + length, len(pos_map)) - 1] + 1
    else:
        e = s
    return s, min(max(e, s), limit)


def _nearest_heading(text: str, offset: int, max_lines: int = 60) -> str | None:
    """FIX-EVIDENCE-01 (Блок B): ближайший заголовок перед фрагментом.

    Сканирует строки назад от offset и возвращает первую строку-заголовок:
    строку, начинающуюся с '#', или короткую строку (<= 100 символов, без
    завершающей пунктуации), немедленно следующую за пустой строкой.
    Диагностическое поле — не доказательство.
    """
    if not text or offset <= 0:
        return None
    head = text[:offset]
    lines = head.splitlines()
    # Если offset падает внутри строки, последняя строка head — частичная
    # (начинается фрагмент) — заголовком не считается.
    last = len(lines) - 1
    if not head.endswith("\n") and last >= 0:
        last -= 1
    for i in range(last, max(-1, last - max_lines), -1):
        s = lines[i].strip()
        if not s:
            continue
        if s.startswith("#"):
            return s
        prev = lines[i - 1].strip() if i > 0 else ""
        if prev:
            continue
        # Не-'#' кандидат: должна быть孤立ной строкой (после пустой строки
        # и до пустой строки), без завершающей пунктуации.
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if nxt:
            continue
        if len(s) <= 100 and s[-1] not in ".,;:!?":
            return s
    return None


def _match_span(quote: str, page_text: str):
    """FIX-EVIDENCE-01 (Блок B): сопоставление одного фрагмента цитаты.

    Возвращает dict с mode/matched/start_offset/end_offset или None.
    mode: "exact" — точная подстрока страницы (raw) или подстрока после
          нормализации пунктуации (fold, дрейф smart-punct);
          "normalized_exact" — подстрока после нормализации только пробелов
          (NBSP, переносы строк, повторяющиеся пробелы) без изменения
          кавычек, тире, цифр, валют, дат, названий и отрицаний;
          "fuzzy" — SequenceMatcher >= 0.85 (только диагностический сигнал);
          "not_found" — не сопоставлено.

    Offsets (BLOCKER-03): для normalized_exact/fold/fuzzy позиции в
    нормализованном пространстве отображаются обратно в координаты
    ИСХОДНОЙ страницы через _ws_norm_with_map / _fold_with_map — в
    span_records никогда не попадают координаты преобразованного текста
    под выдачу за позиции страницы. Не склеивает разрозненные куски —
    один фрагмент, одна позиция.
    """
    if not quote or not page_text:
        return None
    # 1) exact — точная подстрока страницы (raw).
    idx = page_text.find(quote)
    if idx >= 0:
        return {
            "mode": "exact",
            "matched": quote,
            "start_offset": idx,
            "end_offset": idx + len(quote),
            "heading": _nearest_heading(page_text, idx),
        }
    # 2) normalized_exact — нормализация только пробелов.
    nq = _normalize_ws(quote)
    nt, nt_map = _ws_norm_with_map(page_text)
    if nq and nt:
        idx = nt.find(nq)
        if idx >= 0:
            s, e = _map_span_offsets(nt_map, idx, len(nq), len(page_text))
            return {
                "mode": "normalized_exact",
                "matched": nt[idx: idx + len(nq)],
                "start_offset": s,
                "end_offset": e,
                "heading": _nearest_heading(page_text, s),
            }
    # 3) exact (fold) — дрейф пунктуации при «вербатальной копии» модели.
    fq = _fold_text(quote)
    ft, ft_map = _fold_with_map(page_text)
    if not fq or not ft:
        return None
    idx = ft.find(fq)
    if idx >= 0:
        s, e = _map_span_offsets(ft_map, idx, len(fq), len(page_text))
        return {
            "mode": "exact",
            "matched": ft[idx: idx + len(fq)],
            "start_offset": s,
            "end_offset": e,
            "heading": _nearest_heading(page_text, s),
        }
    # 4) fuzzy — окно страницы вокруг самого длинного общего блока.
    sm = difflib.SequenceMatcher(None, fq, ft, autojunk=False)
    m = sm.find_longest_match(0, len(fq), 0, len(ft))
    if m.size < 40:
        return None
    # Окно выравнивается по блоку: позиция m.a в цитате -> позиция 0 в окне.
    start = max(0, m.b - m.a)
    end = min(len(ft), start + len(fq))
    if end - start < len(fq) * 0.6:
        start = max(0, end - len(fq))
        end = start + len(fq)
    window = ft[start:end]
    ratio = difflib.SequenceMatcher(None, fq, window, autojunk=False).ratio()
    if ratio >= 0.85:
        s, e = _map_span_offsets(ft_map, start, end - start, len(page_text))
        return {
            "mode": "fuzzy",
            "matched": window,
            "start_offset": s,
            "end_offset": e,
            "heading": _nearest_heading(page_text, s),
        }
    return None


def _resolve_page(pages_by_url: dict, url: str):
    """ISSUE-07: разрешить URL страницы в pages_by_url.

    Возвращает (ключ, page-dict) или None, если страница не найдена.
    Прямой набор ключей, затем канонический поиск (trailing slash и т.п.).
    """
    if not url:
        # Обратная совместимость: единичная страница (str) — её ключ.
        if "__single__" in pages_by_url:
            return "__single__", pages_by_url["__single__"]
        return None
    if url in pages_by_url:
        return url, pages_by_url[url]
    try:
        canon = canonicalize_url(url)
    except Exception:
        return None
    for key, page in pages_by_url.items():
        try:
            if canonicalize_url(key) == canon:
                return key, page
        except Exception:
            continue
    return None


def _is_evidence_match(claim_match_type: str) -> bool:
    """BLOCKER-01: даёт ли тип совпадения доказательность.

    Только exact / normalized_exact / multi_span допускаются как evidence.
    fuzzy — только диагностический сигнал: не принимается в evidence и
    не используется для публикации Claim. not_found — не сопоставлено.
    """
    return claim_match_type in ("exact", "normalized_exact", "multi_span")


def _match_claim_spans(claim: dict, pages, *, source_url: str = "",
                       final_url: str = "", raw_response_id: str = "",
                       section: str = ""):
    """FIX-EVIDENCE-01 (Блок B): сопоставление всех фрагментов claim.

    Возвращает (claim_match_type, span_records) или None, если хотя бы один
    фрагмент не сопоставлен. Каждый фрагмент сопоставляется независимо —
    разрозненные куски НЕ склеиваются в одну непрерывную цитату.

    `pages` (ISSUE-07 — multi-source provenance): либо строка текста
    страницы (обратная совместимость), либо dict {url: page-dict с
    ключом "text"}. Если фрагмент несёт собственный source_url, он
    сопоставляется со своей страницей — поддерживается проверка нескольких
    независимых источников в одном Claim (multi-source), а не только
    несколько фрагментов одной страницы.

    span_records: span_id / source_url / final_url / raw_response_id /
    original_quote (без изменений) / normalized_quote / start_offset /
    end_offset / heading / section / match_type.
    """
    quote = claim.get("quote")
    evidence_spans = claim.get("evidence_spans")
    if isinstance(evidence_spans, list) and evidence_spans:
        span_texts = []
        span_urls = []
        for _sp in evidence_spans:
            if isinstance(_sp, dict):
                _st = _sp.get("quote") or _sp.get("text")
                _su = _sp.get("source_url") or ""
            else:
                _st = _sp
                _su = ""
            span_texts.append(_st if isinstance(_st, str) else None)
            span_urls.append(_su)
    else:
        span_texts = [quote]
        span_urls = [""]
    if not all(isinstance(t, str) and t for t in span_texts):
        return None
    if isinstance(pages, dict):
        pages_by_url = pages
    else:
        pages_by_url = {source_url or "__single__": {
            "text": pages, "url": final_url or source_url}}
    span_records = []
    for _txt, _su in zip(span_texts, span_urls):
        _resolved = _resolve_page(pages_by_url, _su or source_url)
        if _resolved is None:
            return None
        _key, _pg = _resolved
        _m = _match_span(_txt, _pg["text"])
        if _m is None:
            return None
        span_records.append({
            "original_quote": _txt,
            "normalized_quote": _m["matched"],
            "start_offset": _m["start_offset"],
            "end_offset": _m["end_offset"],
            "match_type": _m["mode"],
            "heading": _m.get("heading"),
            # ISSUE-07: provenance разрешаемой страницы фрагмента.
            "source_url": _key,
            "final_url": _pg.get("url") or _key,
        })
    for _i, _r in enumerate(span_records):
        _r.setdefault("span_id", f"span-{_i}")
        _r.setdefault("raw_response_id", raw_response_id)
        _r.setdefault("section", section)
    modes = [r["match_type"] for r in span_records]
    if len(span_records) == 1:
        # Один фрагмент — тип совпадения берётся от фрагмента.
        claim_match_type = modes[0]
    elif all(m in ("exact", "normalized_exact") for m in modes):
        claim_match_type = "multi_span"
    elif "fuzzy" in modes:
        # fuzzy — только диагностический сигнал, не подтверждение.
        claim_match_type = "fuzzy"
    else:
        claim_match_type = "not_found"
    return claim_match_type, span_records


def _quote_match(quote: str, page_text: str):
    """Возвращает (mode, matched_text) или (None, None).

    mode: "exact" — цитата точно подстрока в нормализованном пространстве;
    "fuzzy" — окно страницы вокруг самого длинного общего блока с char-level
    ratio >= 0.85 (пунктуация/пробелы/одна-две замены слов при «копировании»
    modelom). matched_text — подстрока страницы (verbatim, в нормализованном
    пространстве), которая хранится как цитата evidence, чтобы excerpt
    оставался фрагментом страницы.

    FIX-EVIDENCE-01 (Блок B): делегирует _match_span, сохраняя стабильный
    контракт (mode, matched_text) для обратной совместимости.
    """
    res = _match_span(quote, page_text)
    if res is None:
        return None, None
    return res["mode"], res["matched"]


def _classify_source_type(source_url: str, candidate_url: str) -> str:
    sh = (urlparse(str(source_url or "")).hostname or "").lower().removeprefix("www.")
    bh = (urlparse(str(candidate_url or "")).hostname or "").lower().removeprefix("www.")
    path = (urlparse(str(source_url or "")).path or "").lower()
    if any(sh == d or sh.endswith("." + d) for d in ("t.me", "telegram.me", "reddit.com", "discord.com", "discord.gg")):
        return "community"
    if not sh or not bh or not (sh == bh or sh.endswith("." + bh)):
        return "independent"
    if any(seg in path for seg in ("/pricing", "/plans", "/billing")):
        return "pricing"
    if sh.startswith("docs.") or any(seg in path for seg in ("/docs", "/documentation", "/help", "/api")):
        return "docs"
    return "official"

def _fetch_with_fallback(url: str) -> dict:
    """Получение страницы с fallback и разграничением HTTP-статусов.

    Блок B (audit): fallback выполняется для ЛЮБОЙ ошибки HTTP-целевого URL
    (403/404/429/500/...), а не только для 403. HTTP-статус целевого URL
    (target_http_status) сохраняется из исходной ошибки независимо от
    того, удачен ли fallback. Прокси-статус (proxy_http_status) разграничен
    (200 от r.jina.ai при успешном fallback). При полном сбое (fallback
    тоже упал) поднимается исключение с сохранённым target_http_status,
    чтобы classify_fetch_failure не терял HTTP-код.
    """
    from research.content_validator import extract_http_status
    import time as _t
    t0 = _t.monotonic()
    print(f"[{_t.strftime('%H:%M:%S')}] FETCH start: {url}", flush=True)
    target_status = None
    first_err = None
    try:
        pg = fetch_page(url)
        print(f"[{_t.strftime('%H:%M:%S')}] FETCH ok ({round(_t.monotonic() - t0, 1)}s, {len(pg.get('text', ''))} chars): {url}", flush=True)
        text_len = len(str(pg.get("text", "")).strip())
        if text_len >= 1200:
            return pg
        # Короткий прямой ответ — цель, возможно, вернула error-страницу.
        # Сохраняем target-статус из уже полученного результата.
        target_status = pg.get("target_http_status")
        if isinstance(target_status, int):
            first_err = ValueError(f"Page too short ({text_len} chars)")
            first_err.code = target_status
        else:
            first_err = ValueError(f"Page too short ({text_len} chars)")
    except Exception as first_err_orig:
        first_err = first_err_orig
        target_status = extract_http_status(first_err)
        print(f"[{_t.strftime('%H:%M:%S')}] FETCH err ({round(_t.monotonic() - t0, 1)}s): {url} -> {first_err} (target_http={target_status})", flush=True)

    # Fallback для любой ошибки (HTTP-ошибка целевого URL или короткий
    # прямой ответ). Прокси — r.jina.ai.
    t1 = _t.monotonic()
    reader = "https://" + ".".join(("r", "jina", "ai")) + "/" + url
    print(f"[{_t.strftime('%H:%M:%S')}] FALLBACK start: {url}", flush=True)
    try:
        rpg = dict(fetch_page(reader))
    except Exception as fallback_err:
        # Полный сбой: поднимаем исключение с сохранённым HTTP-статусом
        # целевого URL, чтобы код не терялся в classify_fetch_failure.
        msg = f"{first_err}; fallback failed: {fallback_err}"
        err = RuntimeError(msg)
        err.code = target_status
        err.target_http_status = target_status
        raise err from fallback_err
    rpg["url"] = url
    # Блок B: статус целевого URL (из исходной ошибки/прямого ответа) и
    # прокси (200 от r.jina.ai) разграничиваются.
    rpg["target_http_status"] = target_status
    rpg["proxy_http_status"] = 200
    print(f"[{_t.strftime('%H:%M:%S')}] FALLBACK ok ({round(_t.monotonic() - t1, 1)}s, {len(rpg.get('text', ''))} chars): {url}", flush=True)
    return rpg

def _active_profile() -> dict:
    prof_id = os.environ.get("MC_PROFILE", "saas").strip() or "saas"
    if "--profile" in sys.argv:
        idx = sys.argv.index("--profile")
        if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("-"):
            prof_id = sys.argv[idx + 1].strip() or prof_id
    prof_path = Path(__file__).resolve().parent.parent / "profiles" / f"{prof_id}.json"
    if prof_path.exists():
        return json.loads(prof_path.read_text(encoding="utf-8-sig"))
    return {
        "profile_id": "saas",
        "url_suffixes": ["/pricing", "/docs"],
        "external_sources": ["https://" + ".".join(("www", "trustpilot", "com")) + "/review/{domain}"],
        "content_rules": "",
        "passes": [],
    }


def _collect_candidate_urls(item: dict, record: dict) -> list[str]:
    base = str(item.get("url") or "").strip()
    out: list[str] = []
    add = lambda u: out.append(s) if (s := str(u or "").strip()) and s not in out else None
    add(base)
    parsed = urlparse(base)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        prof = _active_profile()
        origin = f"{parsed.scheme}://{parsed.netloc}"
        for suf in (prof.get("url_suffixes") or []):
            add(origin + str(suf))
        # Сайт может использовать префикс языка/раздела в пути (например,
        # qustodio.com/en/): suffix'ы, подставленные к корню домена, попадают
        # в страницу-заглушку/редирект, а реальные страницы лежат под префиксом
        # (https://www.qustodio.com/en/pricing/). Поэтому suffix'ы подставляем
        # и к base-path, если он — каталог (заканчивается на /).
        bpath = (parsed.path or "").strip()
        if bpath and bpath != "/" and bpath.endswith("/"):
            for suf in (prof.get("url_suffixes") or []):
                add(origin + bpath.rstrip("/") + str(suf))
        hb = (parsed.hostname or "").lower().removeprefix("www.")
        if hb:
            for tmpl in (prof.get("external_sources") or []):
                add(str(tmpl).replace("{domain}", hb).replace("{name}", str(item.get("name") or "")))
    add(record.get("tg"))
    for extra in (record.get("extra_urls") or []):
        add(extra)
    return out


# Evidence Recovery Fix #4: автообнаружение ссылок с главной страницы.
# Ограничения: только HTTP/HTTPS, только домен товара (с subdomain),
# фильтр по ключевым словам, дедупликация, лимит URL и общий лимит fetch.
MAX_AUTO_DISCOVERED_URLS = 8
MAX_TOTAL_FETCH = 16
_LINK_KEYWORDS = re.compile(
    r"(pricing|plans?|subscribe|subscription|faq|help|support|delivery|payment|return|getting-started|parent-guide)",
    re.IGNORECASE,
)


def _extract_discoverable_links(html_text: str, base_url: str, max_links: int = MAX_AUTO_DISCOVERED_URLS) -> list[str]:
    """Извлечь целевые ссылки навигации из HTML главной страницы.
    Относительные ссылки разрешаются относительно base_url; посторонние
    домены отбрасываются. Найденная ссылка — только кандидат для fetch,
    а не доказательство доступности (claim строится из успешно fetched
    и проверенной подстроки страницы)."""
    if not html_text or not base_url:
        return []
    base_host = (urlparse(base_url).hostname or "").lower().removeprefix("www.")
    if not base_host:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for href in re.findall(r'href\s*=\s*["\']([^"\']+)["\']', html_text, flags=re.IGNORECASE):
        href = _mc_html.unescape(str(href).strip())
        absolute = urljoin(base_url, href)
        parsed = urlparse(absolute)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if host != base_host and not host.endswith("." + base_host):
            continue
        if not _LINK_KEYWORDS.search(parsed.path or ""):
            continue
        key = absolute.split("#")[0].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        out.append(absolute)
        if len(out) >= max_links:
            break
    return out

def _mc_extract_quote_around(text: str, needle: str, min_len: int = 10) -> str:
    """Выделить цитату из текста вокруг упоминания needle (предложение/фрагмент).

    Упоминание в блоке обнаружения кандидата (Suggested companies /
    People also looked at / заголовки ###) не является доказательством:
    в таком фрагменте нет описания продукта — пропускается, и цитата
    берётся из следующего упоминания.
    """
    import re as _re
    raw = str(text or "")
    low = raw.lower()
    needle_low = str(needle).lower()
    start = 0
    while True:
        idx = low.find(needle_low, start)
        if idx < 0:
            return ""
        # граница предложения
        s = max(low.rfind(".", 0, idx), low.rfind("!", 0, idx), low.rfind("?", 0, idx))
        s = s + 1 if s >= 0 else 0
        e = low.find(".", idx)
        if e < 0:
            e = low.find("\n", idx)
        if e < 0:
            e = len(low)
        quote = raw[s:e].strip()
        start = idx + 1
        if len(quote) >= min_len and not _re.search(
            r"suggested companies|people also looked at|^#{1,4}\s", quote, _re.I
        ):
            return quote
    return ""


# Кандидаты альтернатив, для которых нет подтверждающего источника —
# недостаточно доказательств самостоятельности (не автоматическое принятие).
_MC_TRUSTPILOT_INSUFFICIENT: list[dict] = []


def _mc_infer_product_type(text: str, name: str) -> str:
    """Инференцировать product_type кандидата из текста источника.

    Только из доказательств: если источник описывает кандидата как
    план/тариф/раздел/функцию основного продукта — тип non-standalone
    (validate отклонит); если как отдельный продукт (app/game/platform/
    service/tool) — standalone_product; иначе — пустое (unknown,
    validate вернёт insufficient, не придумывать).
    """
    t = str(text or "")
    low = t.lower()
    idx = low.find(str(name).lower())
    if idx < 0:
        return ""
    window = low[max(0, idx - 120): min(len(low), idx + 160)]
    for kw in ("plan", "tier", "course", "library", "section", "feature", "version"):
        if re.search(r"\b" + kw + r"\b", window):
            return kw
    # Существование компании НЕ доказывает существование отдельного продукта:
    # company из знаков самостоятельности исключено.
    if re.search(r"\b(app|game|platform|service|tool|website|product)\b", window):
        return "standalone_product"
    return ""


# Лексика структурированного описания пользовательской задачи. Извлечение
# НЕ является доказательством: каждое значение сохраняет цитату и
# источник (проvenance).
_MC_TASK_ACTIONS = ("play", "draw", "create", "learn", "study", "teach",
                    "read", "write", "build", "game", "practice", "explore",
                    "develop", "make", "design", "solve", "train")
_MC_TASK_OBJECTS = ("math", "languages", "language", "reading", "writing",
                    "creativity", "creative", "drawing", "games", "play",
                    "music", "art", "science", "stories", "coding", "video",
                    "captions", "education")
_MC_TASK_OUTCOMES = ("development", "learning", "education", "skills",
                     "creativity", "progress", "knowledge")
_MC_TASK_AUDIENCE = ("children", "kids", "preschoolers", "toddlers",
                     "students", "schoolchildren", "adults", "families",
                     "teenagers", "toddlers")


def _mc_extract_task(text: str, product_name: str, source_url: str = "") -> dict:
    """Структурированное описание пользовательской задачи из доказательств.

    Возвращает: action (множество), object (множество), outcome (множество),
    audience (множество), quote (цитата-доказательство), source_url.
    Если доказательства недостаточны — пустые значения.
    """
    quote = _mc_extract_quote_around(str(text or ""), str(product_name or ""), min_len=10)
    if not quote:
        return {"action": set(), "object": set(), "outcome": set(),
                "audience": set(), "quote": "", "source_url": source_url}
    low = quote.lower()
    tokens = set(re.findall(r"[a-z0-9а-яё]+", low))
    return {
        "action": {a for a in _MC_TASK_ACTIONS if a in tokens},
        "object": {o for o in _MC_TASK_OBJECTS if o in tokens},
        "outcome": {o for o in _MC_TASK_OUTCOMES if o in tokens},
        "audience": {a for a in _MC_TASK_AUDIENCE if a in tokens},
        "quote": quote,
        "source_url": source_url,
    }


def _mc_infer_user_task(quote: str) -> str:
    """Краткое назначение кандидата из цитаты (только из доказательств)."""
    task = _mc_extract_task(quote, "x", "")
    parts = sorted(task["action"] | task["object"])
    return ", ".join(parts)


def _mc_extract_item_task(material: list[dict], item_name: str) -> dict:
    """Структурированная задача исходного продукта из цитат материала."""
    for m in material or []:
        murl = str(m.get("url") or "")
        mtext = str(m.get("text") or "")
        if not murl or not mtext or "trustpilot" in murl.lower():
            continue
        if str(item_name).lower() not in mtext.lower():
            continue
        task = _mc_extract_task(mtext, item_name, murl)
        if task["action"] or task["object"]:
            return task
    return {"action": set(), "object": set(), "outcome": set(),
            "audience": set(), "quote": "", "source_url": ""}


def _mc_infer_item_task(material: list[dict], item_name: str) -> str:
    """Назначение исходного продукта из цитат материала (только доказательства)."""
    task = _mc_extract_item_task(material, item_name)
    parts = sorted(task["action"] | task["object"])
    return ", ".join(parts)


# Синоним-группы аудитории: kids/children/toddlers/preschoolers — одна
# аудитория (малые дети), students/schoolchildren/teenagers — другая.
# Разные группы (детский vs взрослый) — противоречие; синонимы — нет.
_MC_AUDIENCE_GROUPS = {
    "kids": "young", "children": "young", "toddlers": "young",
    "preschoolers": "young",
    "students": "students", "schoolchildren": "students",
    "teenagers": "teens",
    "adults": "adults",
    "families": "families",
}


def _mc_compare_tasks(original_task: dict, candidate_task: dict) -> str:
    """Сравнение структурированных задач: equivalent/related/different/insufficient.

    accepted требует equivalent: совпадают конкретное действие и объект
    задачи, и нет противоречия по назначению. related (частичное
    совпадение) НЕ равно equivalent — недостаточно для accepted.
    """
    o, c = original_task, candidate_task
    if not o.get("quote") or not c.get("quote"):
        return "insufficient"
    o_action = set(o.get("action") or set())
    o_object = set(o.get("object") or set())
    c_action = set(c.get("action") or set())
    c_object = set(c.get("object") or set())
    o_outcome = set(o.get("outcome") or set())
    c_outcome = set(c.get("outcome") or set())
    o_aud = set(o.get("audience") or set())
    c_aud = set(c.get("audience") or set())
    if not o_action and not o_object:
        return "insufficient"
    if not c_action and not c_object:
        return "insufficient"

    def _contradicts(a: set, b: set) -> bool:
        # противоречие: известны у обеих сторон, но не пересекаются
        return bool(a) and bool(b) and not (a & b)

    # outcome: если известен у обеих — должен быть совместим
    if _contradicts(o_outcome, c_outcome):
        return "different"
    # audience: если известен у обеих — не должен противоречить.
    # Синонимы одной группы (kids vs children) — не противоречие;
    # разные группы (детский vs взрослый) — противоречие.
    o_groups = {_MC_AUDIENCE_GROUPS.get(a, a) for a in o_aud}
    c_groups = {_MC_AUDIENCE_GROUPS.get(a, a) for a in c_aud}
    if o_groups and c_groups and not (o_groups & c_groups):
        return "different"
    # Аудитория обязательна для сравнения задач: неизвестная аудитория
    # (известна только у одной стороны или отсутствует у обеих) НЕ
    # является доказательством совпадения — результат insufficient,
    # не equivalent (ТЗ H.2 A.2).
    if not o_groups or not c_groups:
        return "insufficient"

    action_match = bool(o_action & c_action)
    object_match = bool(o_object & c_object)
    # ТЗ H: action и object — обязательные компоненты задачи. Совпадение
    # по ключевым словам без полного совпадения объекта не равно
    # эквивалентности (create games vs create musical games — related).
    if action_match and object_match:
        # полное совпадение объекта: все объекты одной задачи должны
        # присутствовать в другой
        obj_equal = not (o_object - c_object) and not (c_object - o_object)
        act_equal = not (o_action - c_action) and not (c_action - o_action)
        if act_equal and obj_equal:
            return "equivalent"
        # одинаковое действие, частично разные объекты — related,
        # не equivalent
        return "related"
    if action_match or object_match:
        return "related"
    return "different"


def _mc_confirm_candidate(material: list[dict], name: str, dom: str,
                          item_name: str, item_url: str) -> dict | None:
    """Подтвердить кандидата по источникам кандидата.

    Trustpilot используется только для обнаружения кандидата (название +
    домен). Проверка самостоятельности выполняется по другим источникам
    материала, которые упоминают кандидата: доказательство существования
    отдельного продукта (цитата), его назначения (user_task) и соответствия
    задаче исходного продукта. При отсутствии подтверждающего источника или
    доказательства соответствия задачи — None (insufficient), кандидат не
    включается в подтверждённые альтернативы.
    """
    from scripts.pipeline_guards import domain_of as _dom, is_independent_source as _ind
    product_host = _dom(item_url)
    for m in material:
        murl = str(m.get("url") or "")
        mtext = str(m.get("text") or "")
        if not murl or not mtext:
            continue
        # Источник-кандидат: не Trustpilot, упоминает название или домен.
        if "trustpilot" in murl.lower():
            continue
        low = mtext.lower()
        if str(name).lower() not in low and dom.lower() not in low:
            continue
        quote = _mc_extract_quote_around(mtext, name, min_len=10) or _mc_extract_quote_around(mtext, dom, min_len=10)
        if not quote:
            continue
        product_type = _mc_infer_product_type(mtext, name)
        if not product_type:
            # тип не извлечен из доказательств — недостаточно информации
            return None
        if product_type != "standalone_product":
            # функция/тариф/раздел основного продукта — rejected
            return {"status": "rejected", "reason": f"non_standalone_type:{product_type}"}
        user_task_struct = _mc_extract_task(mtext, name, murl)
        if not (user_task_struct["action"] or user_task_struct["object"]):
            # доказательство назначения/соответствия задаче отсутствует —
            # недостаточно информации, не придумывать
            return None
        item_task_struct = _mc_extract_item_task(material, item_name)
        task_cmp = _mc_compare_tasks(item_task_struct, user_task_struct)
        if task_cmp != "equivalent":
            # соответствие задачи не доказано: related/different/insufficient
            # — недостаточно информации (не добавлять альтернативу)
            return None
        cand_host = _dom(murl)
        if product_host and cand_host == product_host:
            relationship = "same_vendor_independent"
        elif _ind(murl, item_url):
            relationship = "independent"
        else:
            relationship = ""
        user_task_str = ", ".join(
            sorted(user_task_struct["action"] | user_task_struct["object"])
        )
        identity = _mc_build_alt(
            name=name,
            vendor="",
            canonical_url=dom,
            product_type=product_type,
            user_task=user_task_str,
            evidence_source_url=murl,
            evidence_quote=quote,
            relationship=relationship,
        )
        status, reason = _mc_validate_alt(identity, item_name, product_url=item_url)
        return {"status": status, "reason": reason, "identity": identity}
    return None


def _extract_trustpilot_alternatives(material: list[dict], item_name: str, item_url: str = "") -> list[dict]:
    """Блок B: альтернативы из раздела Trustpilot «Suggested companies».

    Trustpilot используется только для обнаружения кандидата (название +
    домен + рейтинг). Подтверждение самостоятельности выполняется по
    источникам кандидата (_mc_confirm_candidate): доказательство
    существования отдельного продукта, его назначения и соответствия
    пользовательской задаче. При отсутствии достаточных доказательств
    (insufficient) или rejection кандидат не включается в подтверждённые
    альтернативы — без автоматического присвоения standalone_product /
    independent.
    """
    found: list[dict] = []
    seen: set[str] = set()
    for m in material:
        if m.get("source_type") != "independent":
            continue
        text = str(m.get("text") or "")
        url = str(m.get("url") or "")
        for block in re.findall(r"(?:Suggested companies|People also looked at)(.*?)(?:\n## |\Z)", text, flags=re.S):
            for pat in (
                r"###\s+([^\n]+)\n\s*([a-z0-9.-]+\.[a-z]{2,})[^\n]*\n\s*(\d\.\d)\s*\n\s*\(([^)]+)\)",
                r"####\s+([^\n]+)\n\s*([a-z0-9.-]+\.[a-z]{2,})\s*\n\s*?\s*([^\n]+)\n\s*####\s*(\d\.\d)",
            ):
                for match in re.finditer(pat, block):
                    g = [x.strip() for x in match.groups()]
                    name, dom = g[0], g[1]
                    rating, cnt = (g[2], g[3]) if re.match(r"^\d\.\d$", g[2]) else (g[3], g[2])
                    key = name.lower()
                    if key in seen:
                        continue
                    # Trustpilot — только обнаружение кандидата.
                    confirm = _mc_confirm_candidate(material, name, dom, item_name, item_url)
                    if confirm is None:
                        _MC_TRUSTPILOT_INSUFFICIENT.append({
                            "name": name, "domain": dom, "status": "insufficient",
                            "reason": "no_confirming_source",
                        })
                        continue
                    if confirm["status"] != "accepted":
                        _MC_TRUSTPILOT_INSUFFICIENT.append({
                            "name": name, "domain": dom, "status": confirm["status"],
                            "reason": confirm["reason"],
                        })
                        continue
                    seen.add(key)
                    found.append({
                        "category": "alternative",
                        "statement": f"Для задачи «{item_name}» подходит альтернатива {name} ({dom}) — отдельный продукт, подтверждённый источником {confirm['identity']['evidence']['source_url']}.",
                        "source_url": confirm["identity"]["evidence"]["source_url"],
                        "quote": confirm["identity"]["evidence"]["quote"],
                        "product_type": confirm["identity"]["product_type"],
                        "user_task": confirm["identity"]["user_task"],
                        "relationship": confirm["identity"]["relationship"],
                        "volatile": True,
                    })
    return found


_STAGE1_RAW_LOG: list[dict] = []
_STAGE1_DROPPED: list[dict] = []
# FIX-EVIDENCE-01 (Блок A): диагностика JSON-декодирования и обработки секций.
_STAGE1_JSON_DIAG: list[dict] = []
_STAGE1_SECTION_FAILURES: dict[str, str] = {}
# FIX-EVIDENCE-01 (Блок B): типы совпадений цитат (только результат
# сопоставления, ни один сам по себе не переводит Claim в supported).
_MATCH_TYPES = ("exact", "normalized_exact", "multi_span", "fuzzy", "not_found")

import html as _mc_html
from datetime import datetime as _mc_dt, timezone as _mc_tz

_MC_DP = re.compile(r"\b(20\d{2}-\d{2}-\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},\s+20\d{2}|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d{2}|\d{2}\.\d{2}\.20\d{2})\b")

def _mc_norm(x):
    return re.sub(r"\s+", " ", _mc_html.unescape(re.sub(r"<[^>]+>", " ", x or ""))).strip()

def _mc_flatten_claims(obj):
    out = []
    if isinstance(obj, list):
        for x in obj:
            out.extend(_mc_flatten_claims(x))
    elif isinstance(obj, dict):
        if isinstance(obj.get("claims"), list):
            for c in obj["claims"]:
                out.extend(_mc_flatten_claims(c))
        elif obj.get("quote") or obj.get("statement"):
            out.append(obj)
    return out


def _build_section_diagnostics(pass_specs, raw_log, json_diag, section_failures, accepted_claims):
    """Блок C/F: сводка по секциям для report.json.

    Для каждой секции: попытки, пустые ответы, claims, exact-проверка,
    семантика, причины. Пустой ответ → empty_claims/insufficient_evidence,
    не заполняется из знаний.
    """
    accepted_by_cat: dict[str, list] = {}
    for c in accepted_claims:
        accepted_by_cat.setdefault(c.get("category", ""), []).append(c)
    sections = []
    for cat, _types, _foc in pass_specs:
        attempts = [d for d in json_diag if d.get("section") == cat]
        empty_claims = any(d.get("empty_claims") for d in attempts)
        parse_failed = any(d.get("parse_status") == "failed" for d in attempts)
        section_claims = accepted_by_cat.get(cat, [])
        reasons = []
        if section_failures.get(cat):
            reasons.append(section_failures[cat])
        if empty_claims:
            reasons.append("empty_claims")
        if parse_failed:
            reasons.append("json_parse_failure")
        if not section_claims and not parse_failed:
            reasons.append("insufficient_evidence")
        exact_count = sum(
            1 for c in section_claims
            if _is_evidence_match(c.get("match_type", ""))
        )
        fuzzy_count = sum(
            1 for c in section_claims
            if c.get("match_type") == "fuzzy"
        )
        sections.append({
            "section": cat,
            "attempts": len(attempts),
            "attempt_indices": sorted({d.get("attempt") for d in attempts}),
            "empty_claims": empty_claims,
            "claims_returned": sum(len(d.get("parsed_claims") or []) for d in attempts),
            "claims_accepted": len(section_claims),
            "exact_accepted": exact_count,
            "fuzzy_only": fuzzy_count,
            "semantic_assessed": len(section_claims),
            "sources_used": sorted({
                c.get("source_url") for c in section_claims
                if c.get("source_url")
            }),
            "reasons": reasons,
        })
    return sections

def _mc_walk_jsonld(obj, qn):
    if isinstance(obj, list):
        for x in obj:
            r = _mc_walk_jsonld(x, qn)
            if r: return r
    elif isinstance(obj, dict):
        body = _mc_norm(str(obj.get("reviewBody") or obj.get("text") or ""))
        dt = obj.get("datePublished") or obj.get("dateCreated") or obj.get("dateModified")
        if body and dt and qn[:30].lower() in body.lower():
            m = _MC_DP.search(str(dt))
            if m: return m.group(1)
        for v in obj.values():
            r = _mc_walk_jsonld(v, qn)
            if r: return r
    return None

def _mc_resolve_date(raw_html, quote):
    qn = _mc_norm(quote)
    if not raw_html or not qn:
        return (None, "none")
    for blk in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', raw_html, flags=re.S|re.I):
        try:
            d = _mc_walk_jsonld(json.loads(blk.strip()), qn)
            if d: return (d, "jsonld")
        except Exception:
            pass
    for m in re.finditer(r"<(article|li|section)\b[^>]*>(.*?)</\1>", raw_html, flags=re.S|re.I):
        inner = m.group(2)
        if qn[:30].lower() in _mc_norm(inner).lower():
            iso_dts = list(dict.fromkeys(re.findall(r'datetime=["\'](20\d{2}-\d{2}-\d{2})', inner)))
            dts = iso_dts if iso_dts else list(dict.fromkeys(_MC_DP.findall(_mc_norm(inner))))
            if len(dts) == 1:
                return (dts[0], "dom_card")
            return (None, "none")
    mm = re.search(r'property=["\']article:(?:modified|published)_time["\'][^>]*content=["\'](20\d{2}-\d{2}-\d{2})', raw_html, flags=re.I)
    if mm:
        return (mm.group(1), "page_meta")
    for blk in re.split(r"\r?\n(?=#{1,4}\s)", raw_html):
        bn = _mc_norm(blk)
        if qn[:30].lower() in bn.lower():
            dts = list(dict.fromkeys(_MC_DP.findall(bn)))
            if len(dts) == 1:
                return (dts[0], "plain_block")
            return (None, "none")
    return (None, "none")

from scripts.pipeline_guards import parse_json_resilient as _mc_parse_json
from scripts.pipeline_guards import is_separate_product as _is_separate_product
from scripts.pipeline_guards import (
    validate_alternative_identity as _mc_validate_alt,
    build_alternative_identity as _mc_build_alt,
)

# FIX-EVIDENCE-01 (Блок A): максимальное число повторных попыток при ошибке
# JSON-декодирования ответа модели. Используется существующая бесплатная
# карусель gemini_dispatcher.py — без платного резервного API.
MAX_JSON_RETRIES = 2


def _save_raw_response(raw_text: str, item_id: str, section: str, attempt: int,
                       raw_dir: Path) -> dict:
    """FIX-EVIDENCE-01 (Блок A): сохранить полный сырой ответ модели ДО
    JSON-декодирования, без обрезки, без секретов/API-ключей.

    Запись привязывается к карточке (item_id), секции (section) и попытке
    (attempt). Диагностическая функция: не меняет содержимое ответа.
    """
    try:
        raw_dir.mkdir(parents=True, exist_ok=True)
        sec = safe_filename(str(section or "section")) or "section"
        path = raw_dir / f"{sec}.attempt-{attempt}.txt"
        path.write_text(raw_text or "", encoding="utf-8")
        digest = hashlib.sha256((raw_text or "").encode("utf-8")).hexdigest()
        return {
            "item_id": item_id,
            "section": section,
            "attempt": attempt,
            "raw_response_file": str(path),
            "response_hash": digest,
            "received_at": utc_now(),
            "bytes": len(raw_text or ""),
        }
    except OSError:
        return {
            "item_id": item_id,
            "section": section,
            "attempt": attempt,
            "raw_response_file": None,
            "response_hash": hashlib.sha256(
                (raw_text or "").encode("utf-8")
            ).hexdigest(),
            "received_at": utc_now(),
            "bytes": len(raw_text or ""),
            "save_error": "filesystem_error",
        }


def _parse_json_diagnosed_local(raw_text: str) -> dict:
    """FIX-EVIDENCE-01 (Блок A): строгий разбор JSON-ответа с диагностикой.

    Сначала сохраняется сырой ответ, затем json.loads в строгом режиме:
    без извлечения обрывков через raw_decode и без опасного repair. Если
    разбор не удался — data=None, ошибка сохраняется.
    """
    from scripts.pipeline_guards import parse_json_diagnosed
    return parse_json_diagnosed(raw_text)


def _ask_pass_prompt(cat: str, foc: str, name: str, mat: list[dict]) -> str:
    """BLOCKER-02/ISSUE-07: промпт запроса — evidence_spans[].

    Модель должна сформировать evidence_spans[] с независимыми фрагментами
    (1-4), каждый — дословные предложения со своим source_url (фрагменты
    могут принадлежать разным источникам). Запрос и пример JSON согласованы
    с обработкой результата (claim-loop читает evidence_spans[]).
    """
    return (
        f"Maximize factual recall for category='{cat}' ({foc}) about {name}: "
        "extract every distinct fact separately (aim for 8-15 items if present). "
        "Write statement in Russian (1-2 calm sentences stating ONLY what is directly supported by quote, "
        "keeping all numbers, conditions, and examples; no marketing hype or first-person testing). "
        "Extract EVERY distinct verifiable fact with NO upper limit (one atomic fact per item). Take quote as 1-3 exact continuous sentences copied verbatim from a single paragraph. "
        "If a fact needs several non-contiguous fragments, split them into independent evidence_spans "
        "(1-4 fragments, each 1-3 exact sentences copied verbatim). Each fragment carries its own "
        "source_url — fragments may come from DIFFERENT sources when the fact is confirmed by several "
        "of them; never invent or rephrase fragments. Keep quote as the first (or only) fragment, with "
        "the claim's primary source_url. "
        'JSON only: {"claims":[{"category":"' + cat + '","statement":"...",'
        '"source_url":"url","quote":"...","evidence_spans":[{"quote":"...","source_url":"url"},'
        '{"quote":"...","source_url":"url2"}],"volatile":true}]}\n'
        + json.dumps(mat, ensure_ascii=False)
    )


def _ask_pass(mat: list[dict], cat: str, foc: str, name: str, *, item_id: str = "",
              raw_dir: Path | None = None):
    import time as _t
    print(f"[{_t.strftime('%H:%M:%S')}] PASS start '{cat}' on {len(mat)} page(s)", flush=True)
    pr = _ask_pass_prompt(cat, foc, name, mat)

    last_error = None
    for attempt in range(MAX_JSON_RETRIES + 1):
        note = ""
        if attempt > 0 and last_error is not None:
            note = (
                "\n\nYour previous response could not be parsed as valid JSON "
                f"({last_error}). Return strictly valid JSON only."
            )
        res = generate_content(pr + note, temperature=0.1, max_output_tokens=8192, system_instruction="Return valid JSON only.")
        raw_text = res.get("text", "") or ""

        # FIX-EVIDENCE-01 (Блок A): сохраняем сырой ответ ДО JSON-декодирования,
        # привязывая к карточке, секции и попытке.
        diag = _save_raw_response(raw_text, item_id or cat, cat, attempt, raw_dir) if raw_dir is not None else {
            "item_id": item_id or cat,
            "section": cat,
            "attempt": attempt,
            "raw_response_file": None,
            "response_hash": hashlib.sha256((raw_text or "").encode("utf-8")).hexdigest(),
            "received_at": utc_now(),
            "bytes": len(raw_text or ""),
        }
        # ISSUE-06: диагностический парсер получает raw_text (без предварительного
        # strip fences) — fence_stripped/mutations отражают реально применённые
        # преобразования, а не всегда пустую диагностику.
        parsed_diag = _parse_json_diagnosed_local(raw_text)
        if parsed_diag["error"] is None:
            parsed = parsed_diag["data"]
            cl = _mc_flatten_claims(parsed)
            out = {"claims": cl}
            _STAGE1_RAW_LOG.append({"pass": cat, "model": res.get("model"), "raw_text": raw_text, "parsed_claims": cl, "attempt": attempt})
            _STAGE1_JSON_DIAG.append({**diag, "parse_status": "ok", "parse_error": None,
                                      "recovered": parsed_diag["recovered"],
                                      "fence_stripped": parsed_diag["fence_stripped"],
                                      "mutations": parsed_diag["mutations"]})
            if not cl:
                # Существующее поведение: пустой claims — одна попытка с
                # явной заметкой. Не фабрикует данные.
                res2 = generate_content(pr + "\nDo not return empty claims if any relevant sentence exists.", temperature=0.2, max_output_tokens=8192, system_instruction="Return valid JSON only.")
                # ISSUE-05: второй ответ сохраняется под СВОЁМ номером попытки
                # (attempt+1) — не перезаписывает первый raw response.
                diag2 = _save_raw_response(res2.get("text", ""), item_id or cat, cat, attempt + 1, raw_dir) if raw_dir is not None else {
                    "item_id": item_id or cat, "section": cat, "attempt": attempt + 1,
                    "raw_response_file": None,
                    "response_hash": hashlib.sha256((res2.get("text", "") or "").encode("utf-8")).hexdigest(),
                    "received_at": utc_now(),
                    "bytes": len(res2.get("text", "") or ""),
                }
                parsed2_diag = _parse_json_diagnosed_local(res2.get("text", "") or "")
                if parsed2_diag["error"] is None:
                    p2 = parsed2_diag["data"]
                    cl2 = _mc_flatten_claims(p2)
                    # Финальная доработка: валидный ответ с пустым claims
                    # тоже фиксируется — отдельная запись со статусом ok,
                    # fence_stripped/mutations, номером попытки и признаком
                    # пустого результата (diagnostics попыток достоверна).
                    _STAGE1_JSON_DIAG.append({**diag2, "parse_status": "ok", "parse_error": None,
                                              "recovered": parsed2_diag["recovered"],
                                              "fence_stripped": parsed2_diag["fence_stripped"],
                                              "mutations": parsed2_diag["mutations"],
                                              "empty_claims": not cl2})
                    if cl2:
                        out = {"claims": cl2}
                        out, res = p2, res2
                        cl = out.get("claims") or []
                else:
                    # ISSUE-05: ошибка второй попытки тоже фиксируется —
                    # диагностика попыток достоверна.
                    _STAGE1_JSON_DIAG.append({**diag2, "parse_status": "failed",
                                              "parse_error": parsed2_diag["error"],
                                              "recovered": parsed2_diag["recovered"],
                                              "fence_stripped": parsed2_diag["fence_stripped"],
                                              "mutations": parsed2_diag["mutations"]})
            sample_u = cl[0].get("source_url") if cl else None
            print(f"  PASS done '{cat}': raw={len(cl)} sample_url={sample_u}", flush=True)
            return out, res
        last_error = parsed_diag["error"]
        _STAGE1_JSON_DIAG.append({**diag, "parse_status": "failed", "parse_error": last_error,
                                  "recovered": parsed_diag["recovered"],
                                  "fence_stripped": parsed_diag["fence_stripped"],
                                  "mutations": parsed_diag["mutations"]})
        print(f"  PASS json parse failed (attempt {attempt}) '{cat}': {last_error}", flush=True)

    # Все попытки истощились: изоляция сбоя только этой секции — результаты
    # уже обработанных секций не теряются (обрабатывается вызывателем).
    _STAGE1_SECTION_FAILURES[cat] = f"json_parse_failure: {last_error}"
    raise RuntimeError(
        f"JSON parse failed for section '{cat}' after {MAX_JSON_RETRIES} retries: {last_error}"
    )


def _ask_gemini_prompt(material) -> str:
    """BLOCKER-02/ISSUE-07: промпт ask_gemini — evidence_spans[].

    Запрос и пример JSON согласованы с обработкой результата: claim-loop
    читает evidence_spans[] (независимые фрагменты, каждый со своим
    source_url — multi-span одного источника и multi-source).
    """
    return """
Ты — исследователь MegaCatalog.
Используй исключительно переданные материалы.
Извлекай только атомарные утверждения, прямо подтверждаемые текстом.
Не используй внешние знания и не додумывай факты.

Верни только JSON следующей структуры:
{"claims":[
 {"category":"capability|limit|pricing|audience|alternative|caveat",
  "statement":"Точное краткое утверждение на русском",
  "source_url":"полный URL источника",
  "quote":"Дословная непрерывная цитата из источника",
  "evidence_spans":[
    {"quote":"Дословная непрерывная цитата из источника","source_url":"полный URL источника"}
  ],
  "volatile":true}
]}

Каждое утверждение имеет один или несколько source_url: quote — главный
фрагмент с основным source_url. Если утверждение подтверждается
несколькими непрерывными фрагментами (из одного или разных источников),
перечисли их независимо в evidence_spans (1-4 фрагмента, каждый —
дословная непрерывная цитата со своим source_url). Не выдумывай
фрагменты и не перефразируем.
Не создавай утверждения без прямой цитаты.
Не выдавай рекламные обещания за независимую проверку эффективности.
Не заполняй пробелы предположениями.
Если подтверждений нет, верни пустой claims.
Не добавляй Markdown.

МАТЕРИАЛЫ:
""" + json.dumps(material, ensure_ascii=False)


def ask_gemini(material):
    prompt = _ask_gemini_prompt(material)

    result = generate_content(
        prompt,
        temperature=0.1,
        max_output_tokens=8192,
        system_instruction="Верни корректный JSON без Markdown."
    )

    answer = result.get("text", "").strip()
    if not answer:
        raise RuntimeError("Gemini returned an empty text response")

    answer = re.sub(r"^```(?:json)?\s*", "", answer)
    answer = re.sub(r"\s*```$", "", answer)
    parsed = _mc_parse_json(answer)

    if not isinstance(parsed, dict) or not isinstance(parsed.get("claims"), list):
        raise ValueError("Gemini response must contain a claims list")

    return parsed, result


def _enrich_bundle_provenance(bundle: dict, accepted: list) -> dict:
    """ISSUE-08: структурированная provenance во bundle-claims.

    build_dossier сохраняет в claim только category/statement/evidenceIds.
    Verifier получает полную структуру: evidence_spans[] с source_url,
    final_url, raw_response_id, offsets, heading, match_type — не только
    тексты excerpt из evidence-store.
    """
    by_key = {
        (c.get("category"), str(c.get("statement") or "").strip().lower()): c
        for c in accepted if isinstance(c, dict)
    }
    for bc in bundle.get("claims") or []:
        if not isinstance(bc, dict):
            continue
        ac = by_key.get((bc.get("category"),
                         str(bc.get("statement") or "").strip().lower()))
        if ac and isinstance(ac.get("evidence_spans"), list) and ac["evidence_spans"]:
            bc["evidence_spans"] = ac["evidence_spans"]
    return bundle


def _snippet_context(folded_text: str, quote: str, margin: int = 140) -> str:
    """Дополнительный контекст вокруг цитаты в нормализованном пространстве
    страницы (~margin символов по сторонам). Это контекст для семантической
    проверки, НЕ доказательство: доказательная часть — только цитата
    (anchor_excerpt), поэтому соседний тариф/блок в контексте не может
    подтвердить нерелевантный Claim."""
    if not folded_text or not quote:
        return ""
    idx = folded_text.find(quote)
    if idx < 0:
        return ""
    start = max(0, idx - margin)
    end = min(len(folded_text), idx + len(quote) + margin)
    return folded_text[start:end]


def _build_raw_sources(pages: list, snippets_by_url: dict, snippet_contexts: dict, item: dict) -> list:
    """Сборка raw_sources для dossier. Evidence Recovery Fix #2: snippet-запись
    хранит excerpt (старый контракт — точная подстрока страницы),
    anchor_excerpt (проверенная исходная цитата) и context_excerpt
    (дополнительный контекст страницы)."""
    raw_sources = []
    for page in pages:
        excerpts = snippets_by_url[page["url"]]
        if not excerpts:
            excerpts = [page["text"][:12000]]
        contexts = snippet_contexts.get(page["url"]) or {}
        raw_sources.append({
            "url": page["url"],
            "type": _classify_source_type(page["url"], item.get("url")),
            "publisher": urlparse(page["url"]).netloc.lower(),
            "publishedAt": None,
            "context": (
                "Public webpage collected by MegaCatalog. "
                "AI-generated claims require independent review."
            ),
            # Полный доступный текст страницы (для content_hash дедупликации
            # по содержимому ИСТОЧНИКА, не по цитатам — Блок C).
            "full_text": page.get("text") or "",
            "snippets": [
                {
                    "excerpt": excerpt,
                    "anchor_excerpt": excerpt,
                    "context_excerpt": contexts.get(excerpt, ""),
                    "locator": (
                        "Text substring from fetched webpage "
                        "(whitespace/punctuation-normalized)"
                    )
                }
                for excerpt in excerpts if len(excerpt) >= 10
            ]
        })
    return raw_sources


def process_one():
    queue = CandidateQueue()
    item = queue.claim_next()

    if item is None:
        print("QUEUE_EMPTY")
        return 0

    cid = item["candidate_id"]

    try:
        record = (
            item.get("discovered_data", {})
            .get("source_record", {})
        )
        item_id = record.get("id") or safe_filename(cid)
        item_name = item.get("name") or record.get("name") or item_id

        item_kind = record.get("item_kind", "ai_service")
        if item_kind not in ALLOWED_KINDS:
            item_kind = "ai_service"

        urls = _collect_candidate_urls(item, record)

        pages = []
        fetch_results = []
        seen_text_hashes = set()
        seen_urls = set()
        duplicate_text_count = 0
        soft_404_count = 0
        shell_count = 0

        base_url = urls[0] if urls else ""

        for url in urls:
            if not url:
                continue
            try:
                page = _fetch_with_fallback(url)
                # base-URL может редиректить на префикс языка (qustodio.com →
                # /en/): после первого fetch'а учитываем финальную структуру
                # пути и добавляем suffix'ы под префиксом, чтобы реально
                # читать /en/pricing/, /en/faq/ и т.д. (раньше все suffix'ы
                # попадали в страницу-заглушку на корне домена).
                if url == base_url:
                    final_url = str(page.get("url") or "").strip()
                    fp = urlparse(final_url)
                    fpath = (fp.path or "").strip()
                    if (fp.scheme in {"http", "https"} and fp.netloc
                            and fpath and fpath != "/" and fpath.endswith("/")):
                        _prof = _active_profile()
                        _origin = f"{fp.scheme}://{fp.netloc}"
                        for _suf in (_prof.get("url_suffixes") or []):
                            _cand = _origin + fpath.rstrip("/") + str(_suf)
                            if _cand not in urls:
                                urls.append(_cand)
                    # Fix #4: автообнаружение ссылок с главной страницы.
                    # Найденная ссылка — кандидат для fetch, не доказательство
                    # доступности; claim строится только из успешно fetched
                    # и проверенной подстроки страницы.
                    html_body = page.get("html") or page.get("raw_html") or ""
                    if html_body:
                        for _cand in _extract_discoverable_links(
                            html_body, final_url or url, MAX_AUTO_DISCOVERED_URLS
                        ):
                            if _cand not in urls:
                                urls.append(_cand)
                    if len(urls) > MAX_TOTAL_FETCH:
                        urls = urls[:MAX_TOTAL_FETCH]
                if not page["text"].strip():
                    raise RuntimeError("No readable page text")
                # Блок B: валидация содержимого страницы. soft-404 и
                # generic shell НЕ добавляются в pages — цитаты из них
                # не могут быть доказательствами. Статусы разграничены:
                # HTTP-статус целевого URL и прокси записываются независимо.
                from research.content_validator import classify_page
                validation = classify_page(page)
                if not validation["usable"]:
                    if validation["content_status"] == "soft_404":
                        soft_404_count += 1
                    elif validation["content_status"] == "generic_shell":
                        shell_count += 1
                    fetch_results.append({
                        "url": page.get("url") or url,
                        "requested_url": url,
                        "content_status": validation["content_status"],
                        "target_http_status": validation["target_http_status"],
                        "proxy_http_status": validation["proxy_http_status"],
                        "text_length": page.get("text_length", 0),
                        "status": validation["content_status"],
                        "reason": validation["reason"],
                    })
                    continue
                # Дедупликация по нормализованному тексту: страницы-заглушки
                # (SPA-shell / языковой редирект) могут отличаться только
                # вставленным URL в теле на 2–16 байт, поэтому точный SHA их
                # не схлопывал. Нормализация (URL и пробелы убраны) объединяет
                # такие shell'ы в одну страницу и правильный контент остаётся.
                norm_text = re.sub(r"https?://\S+", " ", page["text"])
                norm_text = re.sub(r"\s+", " ", norm_text).strip()
                text_hash = hashlib.sha256(norm_text.encode("utf-8")).hexdigest()
                if text_hash in seen_text_hashes:
                    # SPA/JS-rendered (или fetcher вернул одинаковый shell для разных
                    # страниц): цитата из этой страницы не будет совпадать с реальным
                    # контентом, поэтому не строим claim из неё. Отмечаем явно, чтобы
                    # причина отсева была видна, а не приводила к 0 claim silently.
                    duplicate_text_count += 1
                    fetch_results.append({
                        "url": page["url"],
                        "requested_url": url,
                        "content_status": "duplicate_content",
                        "target_http_status": validation.get("target_http_status"),
                        "proxy_http_status": validation.get("proxy_http_status"),
                        "text_length": page["text_length"],
                        "status": "duplicate_text",
                        "reason": "identical_text_as_earlier_page"
                    })
                    continue
                seen_text_hashes.add(text_hash)
                # Блок B: дубли URL — одна и та же каноническая URL уже
                # обработана. Не считаются независимым источником.
                canonical_url = canonicalize_url(str(page.get("url") or url))
                if canonical_url in seen_urls:
                    duplicate_text_count += 1
                    fetch_results.append({
                        "url": page["url"],
                        "requested_url": url,
                        "content_status": "duplicate_content",
                        "target_http_status": validation.get("target_http_status"),
                        "proxy_http_status": validation.get("proxy_http_status"),
                        "text_length": page["text_length"],
                        "status": "duplicate_url",
                        "reason": "duplicate_canonical_url"
                    })
                    continue
                seen_urls.add(canonical_url)
                pages.append(page)
                fetch_results.append({
                    "url": page["url"],
                    "requested_url": url,
                    "content_status": "valid_content",
                    "target_http_status": validation.get("target_http_status"),
                    "proxy_http_status": validation.get("proxy_http_status"),
                    "text_length": page["text_length"],
                    "status": "fetched"
                })
            except Exception as exc:
                from research.content_validator import classify_fetch_failure
                # Передаём объект исключения, чтобы сохранить HTTP-код
                # целевого URL (classify_fetch_failure извлекает .code).
                _fail_info = classify_fetch_failure(exc)
                fetch_results.append({
                    "url": url,
                    "requested_url": url,
                    "content_status": _fail_info["content_status"],
                    "target_http_status": _fail_info["target_http_status"],
                    "proxy_http_status": _fail_info["proxy_http_status"],
                    "status": "failed",
                    "error": str(exc)[:500]
                })

        if not pages:
            raise RuntimeError("No source pages could be collected")

        material = [
            {
                "url": page["url"],
                "content_type": page.get("content_type", "text/html"),
                "text": page["text"]
            }
            for page in pages
        ]

        base_url = next((str(p.get("url")) for p in pages if p.get("url") and not any(d in str(p.get("url")).lower() for d in ("trustpilot.", "t.me/", "telegram.me/", "reddit.com", "discord."))), str(item.get("url") or ""))
        for m in material:
            m["source_type"] = _classify_source_type(m["url"], base_url)
        pass_specs = [
            ("capability", {"official", "docs", "independent"}, "concrete product capabilities, editing tools, captions/subtitles, transcription, voice/dubbing, AI generation, templates, screen recording, export options, supported formats, languages, platforms, APIs, or integrations (return 5-8 distinct atomic facts; quote may be any exact contiguous phrase, heading, or bullet item copied verbatim from the page)"),
            ("pricing", {"pricing", "official"}, "any pricing, free start, trial, billing model, per-seat charging, payment methods, currency, education plans, or credit refresh terms (even when exact dollar tiers are omitted)"),
            ("limit", {"pricing", "docs", "official"}, "any numeric, policy, input, or output scope limits, fair-use caps, minute allowances, non-rollover rules, fixed output counts (e.g. top 5 competitors, 10 ideas, 5 posts), required link types, no-signup constraints, or accuracy caveats"),
            ("caveat", {"pricing", "docs", "official", "independent", "community"}, "caveats, billing complaints, bugs, and discrepancies between vendor claims and external reviews"),
            ("alternative", {"independent", "community"}, "any competing or similar product mentioned under Suggested companies, People also looked at, or in reviews (rating optional if absent)"),
        ]
        combined_claims, gemini_result = [], {}
        prof = _active_profile()
        if prof.get("passes"):
            pass_specs = [(row[0], set(row[1]), row[2]) for row in prof["passes"]]
        print(f"PROFILE active: {prof.get('profile_id', 'saas')}", flush=True)

        # FIX-EVIDENCE-01 (Блок A): run dir создаётся до секций, чтобы сырые
        # ответы модели сохранялись ДО JSON-декодирования и были привязаны
        # к карточке, секции и попытке.
        root = (
            app_data_root()
            / safe_filename(item_id)
            / "gemini-runs"
            / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        )
        root.mkdir(parents=True, exist_ok=False)

        for p_cat, p_types, p_foc in pass_specs:
            p_mat = [m for m in material if m["source_type"] in p_types]
            if not p_mat:
                continue
            # FIX-EVIDENCE-01 (Блок A): изоляция сбоя секции. Если одна секция
            # (например, audience) не разобралась после всех попыток, её
            # отмечаем failed и продолжаем остальные секции — уже собранные
            # capability/pricing/limit не теряются.
            try:
                part, gemini_result = _ask_pass(
                    p_mat, p_cat, p_foc,
                    str(item.get("name") or item.get("id") or ""),
                    item_id=item_id,
                    raw_dir=root,
                )
                combined_claims.extend(part.get("claims") or [])
            except RuntimeError as exc:
                _STAGE1_SECTION_FAILURES[p_cat] = str(exc)
                print(
                    f"SECTION_FAILED '{p_cat}': {exc} — продолжение остальных секций",
                    flush=True,
                )
                continue
        ai_result = {"claims": combined_claims}

        pages_by_url = {page["url"]: page for page in pages}
        folded_pages = {u: _fold_text(p["text"]) for u, p in pages_by_url.items()}
        # FIX-EVIDENCE-01 (Блок B): ws-нормированные страницы — для
        # normalized_exact-фрагментов (контекст и сравнение по пробелам).
        norm_pages = {u: _normalize_ws(p["text"]) for u, p in pages_by_url.items()}
        snippets_by_url = {page["url"]: [] for page in pages}
        # Fix #2: контекст каждой цитаты по сторонам (для семантической проверки,
        # не для доказательности — доказательная часть — цитата-anchor).
        snippet_contexts = {page["url"]: {} for page in pages}
        accepted = []
        quote_match_exact = 0
        quote_match_fuzzy = 0
        # FIX-EVIDENCE-01 (Блок B/E): счётчики по типам совпадений цитат.
        quote_match_types = {k: 0 for k in _MATCH_TYPES}
        dropped_reasons = {
            "bad_category": 0, "url_not_fetched": 0, "missing_text_fields": 0,
            "malformed_claim": 0,
            "quote_or_statement_too_short": 0, "quote_not_in_page": 0,
            "quote_fuzzy_not_evidence": 0,
            "duplicate_quote": 0,
        }

        for claim in ai_result["claims"]:
            if not isinstance(claim, dict):
                dropped_reasons["malformed_claim"] += 1
                _STAGE1_DROPPED.append({"reason": "malformed_claim", "claim": claim})
                continue

            category = _normalize_category(claim.get("category"))
            url = claim.get("source_url")
            quote = claim.get("quote")
            statement = claim.get("statement")

            if category not in ALLOWED_CATEGORIES:
                dropped_reasons["bad_category"] += 1
                _STAGE1_DROPPED.append({"reason": "bad_category", "category": category, "url": url, "statement": claim.get("statement")})
                continue
            if url not in pages_by_url:
                dropped_reasons["url_not_fetched"] += 1
                _STAGE1_DROPPED.append({"reason": "url_not_fetched", "category": category, "url": url, "statement": claim.get("statement")})
                continue

            # FIX-EVIDENCE-01 (Блок B): несколько самостоятельных фрагментов
            # evidence_spans[]. Разрозненные куски НЕ склеиваются в одну
            # непрерывную цитату — каждый фрагмент сопоставляется отдельно.
            evidence_spans = claim.get("evidence_spans")
            if isinstance(evidence_spans, list) and evidence_spans:
                span_texts = []
                for _sp in evidence_spans:
                    if isinstance(_sp, dict):
                        _st = _sp.get("quote") or _sp.get("text")
                    else:
                        _st = _sp
                    span_texts.append(_st if isinstance(_st, str) else None)
            else:
                span_texts = [quote]

            if not isinstance(statement, str):
                dropped_reasons["missing_text_fields"] += 1
                continue
            if any(t is None for t in span_texts):
                dropped_reasons["missing_text_fields"] += 1
                continue

            statement = statement.strip()
            span_texts = [re.sub(r"\s+", " ", t).strip() for t in span_texts]

            if len(statement) < 5 or any(len(t) < 10 for t in span_texts):
                dropped_reasons["quote_or_statement_too_short"] += 1
                continue

            # FIX-EVIDENCE-01 (Блок B): сопоставление каждого фрагмента
            # независимо — original_quote сохраняется без изменений.
            # К нормализированному представлению сравниваем с исходным
            # текстом страницы: normalized_exact (пробелы/NBSP/переносы)
            # должен быть достижим независимо от fold.
            _pg_final_url = str(pages_by_url[url].get("url") or url)
            _raw_resp_id = next(
                (
                    d.get("raw_response_file") or d.get("response_hash")
                    for d in reversed(_STAGE1_JSON_DIAG)
                    if d.get("section") == category and (
                        d.get("raw_response_file") or d.get("response_hash")
                    )
                ),
                None,
            )
            matched = _match_claim_spans(
                claim, pages_by_url,
                source_url=url, final_url=_pg_final_url,
                raw_response_id=_raw_resp_id or "", section=category,
            )
            if matched is None:
                _not_found = next(
                    (t for t in span_texts if _match_span(t, folded_pages[url]) is None),
                    None,
                )
                dropped_reasons["quote_not_in_page"] += 1
                _STAGE1_DROPPED.append({
                    "reason": "quote_not_in_page", "category": category,
                    "url": url, "statement": statement, "quote": _not_found,
                })
                continue
            claim_match_type, span_records = matched
            quote_match_types[claim_match_type] += 1
            if not _is_evidence_match(claim_match_type):
                # BLOCKER-01: fuzzy — только диагностический сигнал, не
                # доказательство. Не принимается в accepted, не попадает в
                # snippets/evidence/dossier, Claim не публикуется по ним.
                quote_match_fuzzy += 1
                dropped_reasons["quote_fuzzy_not_evidence"] += 1
                _STAGE1_DROPPED.append({
                    "reason": "quote_fuzzy_not_evidence", "category": category,
                    "url": url, "statement": statement,
                    "match_type": claim_match_type,
                })
                continue
            if claim_match_type == "exact":
                quote_match_exact += 1
            # primary quote — verbatim-подстрока страницы (anchor evidence).
            primary_matched = span_records[0]["normalized_quote"]
            folded_quotes = [_fold_text(r["normalized_quote"]) for r in span_records]
            existing_folded = {
                _fold_text(a["quote"]) for a in accepted
                if a["source_url"] == url
            } | {_fold_text(s) for s in snippets_by_url[url]}
            if set(folded_quotes) <= existing_folded:
                dropped_reasons["duplicate_quote"] += 1
                continue
            for _r in span_records:
                _su = _r.get("source_url") or url
                if _fold_text(_r["normalized_quote"]) not in [
                    _fold_text(s) for s in snippets_by_url[_su]
                ]:
                    snippets_by_url[_su].append(_r["normalized_quote"])
                    # Контекст берётся из представления страницы, в котором
                    # фрагмент найден: raw для exact, ws-нормированное для
                    # normalized_exact, folded для остальных.
                    _ctx_page = {
                        "exact": pages_by_url[_su]["text"],
                        "normalized_exact": norm_pages[_su],
                    }.get(_r["match_type"], folded_pages[_su])
                    snippet_contexts.setdefault(_su, {})[_r["normalized_quote"]] = _snippet_context(
                        _ctx_page, _r["normalized_quote"]
                    )

            _pg_obj = pages_by_url[url]
            _sd, _sd_orig = _mc_resolve_date(
                _pg_obj.get("html") or _pg_obj.get("raw_html") or _pg_obj.get("raw_text") or _pg_obj["text"],
                primary_matched,
            )
            accepted.append({
                "category": category,
                "statement": statement,
                "source_url": url,
                "source_type": _pg_obj.get("type") or _classify_source_type(url, item.get("url")),
                "fetched_at": _pg_obj.get("fetched_at") or _mc_dt.now(_mc_tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "source_date": _sd,
                "source_date_origin": _sd_orig,
                # FIX-EVIDENCE-01 (Блок B): original_quote без изменений
                # отдельно от нормализованного представления.
                "quote": quote if isinstance(quote, str) else span_records[0]["original_quote"],
                "matched_quote": primary_matched,
                "match_type": claim_match_type,
                "evidence_spans": span_records,
                "volatile": bool(
                    claim.get("volatile", category in {"pricing", "limit"})
                )
            })

        raw_sources = _build_raw_sources(pages, snippets_by_url, snippet_contexts, item)

        fetched_at = utc_now()
        review_after = (
            datetime.now(timezone.utc).date() + timedelta(days=30)
        ).isoformat()

        base = build_dossier(
            item_id=item_id,
            item_name=item_name,
            item_kind=item_kind,
            raw_sources=raw_sources,
            candidate_claims=[],
            fetched_at=fetched_at,
            review_after=review_after,
            ai_quota=0,
            ai_requested=False
        )

        evidence_by_pair = {
            (e["sourceId"], e["excerpt"]): e["id"]
            for e in base["evidence"]
        }
        source_by_url = {
            source["url"]: source["id"]
            for source in base["sources"]
        }

        candidate_claims = []
        for claim in accepted:
            # source_by_url ключи — канонические URL (canonicalize_url strips
            # trailing slash / добавляет "/" к корню), claim["source_url"] — raw:
            # без каноникализации claim-ы с неканоничным URL теряли evidence-link
            # и тихо выпадали из dossier (вплоть до 0 claims_accepted).
            try:
                lookup_url = canonicalize_url(claim["source_url"])
            except Exception:
                lookup_url = claim["source_url"]
            source_id = source_by_url.get(lookup_url)
            # FIX-EVIDENCE-01 (Блок B): multi-span — evidence ids собираются
            # по всем найденным фрагментам; claim.evidenceIds — список (несколько
            # evidence-записей на claim допустимо по контракту).
            evidence_ids = []
            for span in claim.get("evidence_spans") or [
                {"normalized_quote": claim.get("matched_quote") or claim.get("quote")}
            ]:
                _q = span.get("normalized_quote") or span.get("quote")
                # ISSUE-07: multi-source — evidence-id собирается по URL
                # конкретного фрагмента, а не только по claim-URL.
                _su = span.get("source_url") or claim.get("source_url")
                if _su:
                    try:
                        _sid = source_by_url.get(canonicalize_url(_su))
                    except Exception:
                        _sid = source_by_url.get(_su)
                else:
                    _sid = source_id
                evidence_id = evidence_by_pair.get((_sid, _q))
                if evidence_id:
                    evidence_ids.append(evidence_id)
            evidence_ids = list(dict.fromkeys(evidence_ids))
            if evidence_ids:
                candidate_claims.append({
                    "category": claim["category"],
                    "statement": claim["statement"],
                    "evidenceIds": evidence_ids,
                    "volatile": claim["volatile"],
                    "evidenceClass": _evidence_class_for(claim["category"]),
                })
        claims_unlinked = len(accepted) - len(candidate_claims)

        dossier = build_dossier(
            item_id=item_id,
            item_name=item_name,
            item_kind=item_kind,
            raw_sources=raw_sources,
            candidate_claims=candidate_claims,
            fetched_at=fetched_at,
            review_after=review_after,
            ai_quota=0,
            ai_requested=False
        )
        dossier["aiUsed"] = True

        bundle = export_store_bundle(dossier)
        # ISSUE-08: структурированная provenance (URL, offsets, heading,
        # raw_response_id) добавляется к claim-ам bundle — semantic verifier
        # получает полную структуру, а не только тексты excerpt.
        _enrich_bundle_provenance(bundle, accepted)

        # FIX-EVIDENCE-01 (Блок A): root создан до секций выше — сырые ответы
        # уже записаны в него. Ниже только dossier-artifacts.
        write_dossier(root / "stage4-dossier.json", dossier)

        (root / "evidence-store-bundle.json").write_text(
            json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8"
        )
        (root / "source-materials.json").write_text(
            json.dumps(material, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8"
        )

        claims = dossier["candidateClaims"]
        report = {
            "candidate_id": cid,
            "item_id": item_id,
            "item_name": item_name,
            "fetched_at": fetched_at,
            "fetch_results": fetch_results,
            # Блок B/F: сводка по статусам получения.
            "fetch_summary": {
                "total_requests": len(fetch_results),
                "fetched": sum(1 for r in fetch_results if r.get("status") == "fetched"),
                "failed": sum(1 for r in fetch_results if r.get("status") == "failed"),
                "duplicate_text": duplicate_text_count,
                "duplicate_url": sum(1 for r in fetch_results if r.get("status") == "duplicate_url"),
                "soft_404": soft_404_count,
                "generic_shell": shell_count,
                "empty_content": sum(1 for r in fetch_results if r.get("content_status") == "empty_content"),
                "http_error": sum(1 for r in fetch_results if r.get("content_status") == "http_error"),
            },
            "duplicate_text_pages_skipped": duplicate_text_count,
            "gemini_model": gemini_result.get("model"),
            "gemini_usage": gemini_result.get("response", {}).get(
                "usageMetadata", {}
            ),
            "gemini_claims_returned": len(ai_result["claims"]),
            "claims_accepted_after_exact_quote_check": len(claims),
            "claims_linked_to_evidence": len(candidate_claims),
            "claims_unlinked_from_evidence": claims_unlinked,
            "quote_match_exact": quote_match_exact,
            "quote_match_fuzzy": quote_match_fuzzy,
            # FIX-EVIDENCE-01 (Блок A): статусы обработки секций.
            "sections_failed": dict(_STAGE1_SECTION_FAILURES),
            # Блок C/F: подробная диагностика по секциям. Для каждой
            # секции — попытки, пустые ответы, claims, exact-проверка,
            # причины. Пустой ответ → empty_claims/insufficient_evidence,
            # не заполняется из знаний.
            "section_diagnostics": _build_section_diagnostics(
                pass_specs, _STAGE1_RAW_LOG, _STAGE1_JSON_DIAG,
                _STAGE1_SECTION_FAILURES, accepted,
            ),
            "json_parse_failures": sum(
                1 for d in _STAGE1_JSON_DIAG if d.get("parse_status") == "failed"
            ),
            "processing_failures": len(_STAGE1_SECTION_FAILURES),
            # FIX-EVIDENCE-01 (Блок B): счётчики совпадений по типам.
            "quote_match_types": quote_match_types,
            "dropped_claims_by_reason": dropped_reasons,
            "evidence_count": len(dossier["evidence"]),
            "missing_sections": dossier["evidenceCoverage"]["missingSections"],
            "publishable": dossier["publishable"],
            "all_claims_pending": all(
                claim["status"] == "pending" for claim in claims
            ),
            "verification": "pending_only",
            "output": str(root)
        }

        (root / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8"
        )

        if _STAGE1_DROPPED:
            (root / "dropped-claims.json").write_text(
                json.dumps(_STAGE1_DROPPED, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8"
            )

        # FIX-EVIDENCE-01 (Блок A/E): диагностика JSON-декодирования и
        # обработки секций в отдельный файл run-пакета.
        if _STAGE1_JSON_DIAG:
            (root / "json-diagnostics.json").write_text(
                json.dumps({
                    "json_parse_diagnostics": _STAGE1_JSON_DIAG,
                    "sections_failed": dict(_STAGE1_SECTION_FAILURES),
                }, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

        queue.set_status(cid, "needs_review", error=None)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    except Exception as exc:
        try:
            queue.set_status(cid, "failed", error=str(exc))
        except Exception:
            pass
        print("PROCESSING_FAILED: " + repr(exc), file=sys.stderr)
        return 1


def main():
    parser = argparse.ArgumentParser(
        description="MegaCatalog Gemini discovery and Stage 4 pipeline"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    discover_parser = sub.add_parser(
        "discover",
        help="Read one legacy source record and enqueue it"
    )
    discover_parser.add_argument("--source", required=True)
    discover_parser.add_argument("--id", required=True)

    sub.add_parser(
        "process-one",
        help="Process one queued candidate through Gemini and Stage 4"
    )
    sub.add_parser("stats", help="Show candidate queue statistics")

    args = parser.parse_args()

    if args.command == "discover":
        result = collect_one(args.source, args.id)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0

    if args.command == "process-one":
        return process_one()

    if args.command == "stats":
        print(json.dumps(
            CandidateQueue().stats(),
            ensure_ascii=False,
            indent=2
        ))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

def _extract_suggested_alternatives(text: str) -> list[tuple[str, str]]:
    m = re.search(r"Suggested companies\s+(.{20,500}?)(?:Categories|Log in|Summary)", text, re.S | re.I)
    if not m:
        return []
    chunk = re.sub(r"\s+", " ", m.group(1)).strip()
    pairs = re.findall(r"([A-Za-z][A-Za-z0-9._-]{1,30})\s+([a-z0-9-]+\.(?:com|io|ai|pro|co|net|org))", chunk, re.I)
    seen, out = set(), []
    for name, dom in pairs:
        k = dom.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append((name, dom))
    return out[:5]

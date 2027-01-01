from __future__ import annotations
import os

import argparse
import difflib
import hashlib
import json
import re
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

from discovery.candidate_queue import CandidateQueue
from discovery.discovery_collector import collect_one
from research.automatic_pipeline import (
    app_data_root, fetch_page, safe_filename, host_not_allowed_diagnostics,
    stop_reason_code, utc_now, fetch_failure_fields,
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
            "mode": "exact_fold",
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


def _canonical_source_url(url: str) -> str:
    try:
        return canonicalize_url(url)
    except Exception:
        return url


def _resolve_claim_page_key(url, pages_by_url: dict, page_aliases: dict):
    """Разрешить source_url claim в ключ принятой страницы.

    Порядок строгий: 1) прямое совпадение; 2) каноническое разрешение
    через _resolve_page; 3) явный алиас duplicate_url -> accepted_page,
    который записывается только в ветке duplicate_content при полном
    совпадении нормализованного текста. Возвращает ключ или None.
    """
    if url in pages_by_url:
        return url
    resolved = _resolve_page(pages_by_url, url)
    if resolved is not None:
        return resolved[0]
    alias = page_aliases.get(url)
    if alias is not None and alias in pages_by_url:
        return alias
    return None


def _is_evidence_match(claim_match_type: str) -> bool:
    """BLOCKER-01: даёт ли тип совпадения доказательность.

    Только exact / normalized_exact / multi_span допускаются как evidence.
    fuzzy — только диагностический сигнал: не принимается в evidence и
    не используется для публикации Claim. not_found — не сопоставлено.
    """
    return claim_match_type in ("exact", "normalized_exact", "multi_span")


def _count_occurrences_for_mode(page_text: str, quote: str, mode: str) -> int:
    """Число совпадений в ОДНОМ представлении, по которому вычислены
    offsets (AUD-03). exact → raw; normalized_exact → ws-нормированный;
    exact_fold → folded; fuzzy → raw (диагностический сигнал)."""
    if mode == "normalized_exact":
        nt, _ = _ws_norm_with_map(page_text)
        return nt.count(_normalize_ws(quote))
    if mode == "exact_fold":
        ft, _ = _fold_with_map(page_text)
        return ft.count(_fold_text(quote))
    return page_text.count(quote)


def _build_canonical_page_index(page_texts: dict) -> dict:
    """AUD-05: канонический индекс страниц с detection коллизий.

    Ключ — canonical URL (production canonicalize_url). Если два
    исходных URL канонизируются в один ключ — конфликт: сохраняются
    ОБА исходных URL, прежний текст не перезаписывается.
    """
    idx = {}
    for url, text in page_texts.items():
        try:
            key = canonicalize_url(url)
        except Exception:
            continue
        if key in idx:
            entry = idx[key]
            seen = list(entry.get("conflicts") or [])
            if entry["url"] not in seen:
                seen.append(entry["url"])
            if url not in seen:
                seen.append(url)
            entry["conflicts"] = seen
            entry["conflict"] = True
            continue  # прежний текст сохраняется
        idx[key] = {"url": url, "text": text, "conflict": False,
                    "conflicts": []}
    return idx


def _resolve_source_text(canonical_index: dict, source_url):
    """AUD-05: разрешение source_url только по каноническому представлению.

    Возвращает (text|None, status): ok / invalid_source_url /
    source_not_found / source_url_conflict. Невалидный URL — никакого
    fallback на raw-строку; конфликт — не используется для подтверждения.
    """
    if not isinstance(source_url, str) or not source_url.strip():
        return None, "invalid_source_url"
    try:
        key = canonicalize_url(source_url)
    except Exception:
        return None, "invalid_source_url"
    entry = canonical_index.get(key)
    if entry is None:
        return None, "source_not_found"
    if entry.get("conflict"):
        return None, "source_url_conflict"
    return entry["text"], "ok"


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
        _pg_text = _pg["text"]
        _m = _match_span(_txt, _pg_text)
        if _m is None:
            return None
        # Блок 3: явная проверка обратного отображения — original_quote
        # должна совпадать с исходным текстом по [start_offset, end_offset)
        # в Unicode-индексах. Для exact проверка строгая; для
        # normalized_exact/fold проверка в соответствующем нормализованном
        # пространстве (offsets отображаются обратно в исходную страницу,
        # но срез равен нормализованной цитате). Если отображение
        # нечётко — фрагмент отклоняется, не записывается как доказательство.
        _s, _e = _m["start_offset"], _m["end_offset"]
        _mode = _m["mode"]
        if _mode == "exact":
            _slice_ok = (
                isinstance(_s, int) and isinstance(_e, int)
                and 0 <= _s <= _e <= len(_pg_text)
                and _pg_text[_s:_e] == _txt
            )
        elif _mode == "normalized_exact":
            _slice_ok = (
                isinstance(_s, int) and isinstance(_e, int)
                and 0 <= _s <= _e <= len(_pg_text)
                and _normalize_ws(_pg_text[_s:_e]) == _normalize_ws(_txt)
            )
        elif _mode == "exact_fold":
            _slice_ok = (
                isinstance(_s, int) and isinstance(_e, int)
                and 0 <= _s <= _e <= len(_pg_text)
                and _fold_text(_pg_text[_s:_e]) == _fold_text(_txt)
            )
        else:  # fuzzy — диагностический сигнал, срез не обязателен.
            _slice_ok = isinstance(_s, int) and isinstance(_e, int)
        if not _slice_ok:
            return None
        # Блок 3 (AUD-03): фиксация неоднозначности — несколько одинаковых
        # цитат на одной странице. Считаем в том же представлении, по
        # которому вычислены offsets. Записывается маркер, конкретное
        # вхождение зафиксировано offsets.
        _occ_count = _count_occurrences_for_mode(_pg_text, _txt, _m["mode"])
        _ambiguous = _occ_count > 1
        span_records.append({
            "original_quote": _txt,
            "normalized_quote": _m["matched"],
            "start_offset": _s,
            "end_offset": _e,
            "match_type": _m["mode"],
            "heading": _m.get("heading"),
            "quote_occurrences": _occ_count,
            "ambiguous_quote": _ambiguous,
            "offsets_verified": True,
            # ISSUE-07: provenance разрешаемой страницы фрагмента.
            "source_url": _key,
            "final_url": _pg.get("url") or _key,
            **{k:_pg[k] for k in ("url_id","request_id","run_id","material_id","body_sha256","raw_http","discovery_method","source_sitemap_url") if k in _pg},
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
    """Compatibility entry point: automatic_pipeline owns the single fallback."""
    return fetch_page(url)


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

def _extract_trustpilot_alternatives(material: list[dict], item_name: str) -> list[dict]:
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
                    quote = match.group(0).strip()
                    key = name.lower()
                    if key in seen or key == item_name.lower() or quote not in text:
                        continue
                    seen.add(key)
                    found.append({
                        "category": "alternative",
                        "statement": f" ???????? ???????????? {item_name} ?? Trustpilot ?????? ?????? {name} ({dom}) ? ????????? {rating} ({cnt}).",
                        "source_url": url,
                        "quote": quote,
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
# CHECK-10: exact_fold формируется в _match_span() и учитывается здесь
# (без повышения в _is_evidence_match — не становится доказательством).
_MATCH_TYPES = ("exact", "normalized_exact", "exact_fold", "multi_span", "fuzzy", "not_found")


def _require_match_type(match_type, counter: dict, *,
                        producer: str = "research.gemini_pipeline._match_claim_spans",
                        consumer: str = "research.gemini_pipeline.process_one") -> str:
    """Validate mandatory match_type before updating counters.

    Controlled diagnostic error with producer/consumer on missing or unknown
    values; never coerces a missing key to False, '', or None.
    """
    if not isinstance(match_type, str) or not match_type:
        raise ValueError(
            f"Missing required match_type (producer={producer}, consumer={consumer}, got={match_type!r})"
        )
    if match_type not in counter:
        raise ValueError(
            f"Unknown match_type {match_type!r} (producer={producer}, consumer={consumer}, allowed={sorted(counter)})"
        )
    return match_type


PROVENANCE_FIELDS = (
    "url_id",
    "source_type",
    "discovery_method",
    "discovery_sources",
    "source_sitemap_url",
    "source_origin",
    "request_id",
    "parent_request_id",
    "root_request_id",
    "run_id",
    "final_url",
    "target_http_status",
    "proxy_http_status",
    "content_status",
)


def _build_provenance(page: dict, source_type: str | None) -> dict:
    """Build unified provenance object while preserving flat legacy fields.

    Uses None (JSON null) strictly for fields that are inapplicable or whose
    stage has not run yet.
    """
    sources = page.get("discovery_sources")
    if sources is None and page.get("discovery_method") is not None:
        sources = [{
            "discovery_method": page.get("discovery_method"),
            "discovery_source_url": page.get("source_origin"),
            "source_sitemap_url": page.get("source_sitemap_url"),
            "discovered_at": page.get("received_at"),
            "discovery_seq": None,
        }]
    return {
        "url_id": page.get("url_id"),
        "source_type": source_type,
        "discovery_method": page.get("discovery_method"),
        "discovery_sources": sources if sources is not None else [],
        "source_sitemap_url": page.get("source_sitemap_url"),
        "source_origin": page.get("source_origin"),
        "request_id": page.get("request_id"),
        "parent_request_id": page.get("parent_request_id"),
        "root_request_id": page.get("root_request_id") or page.get("parent_request_id") or page.get("request_id"),
        "run_id": page.get("run_id"),
        "final_url": page.get("final_url"),
        "target_http_status": page.get("target_http_status"),
        "proxy_http_status": page.get("proxy_http_status"),
        "content_status": page.get("content_status"),
    }


def audit_provenance_fields(record: dict, required_fields=PROVENANCE_FIELDS) -> dict:
    """Distinguish explicit null (inapplicable/pending) from MISSING (absent key)."""
    out = {}
    for field in required_fields:
        if field not in record:
            out[field] = "MISSING"
        else:
            out[field] = record[field]
    return out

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
            # Число элементов распарсенного claims до фильтрации; попытки без
            # распарсенного массива не учитываются и не домысливаются.
            "claims_returned": sum(d["claims_returned"] for d in attempts if d.get("claims_returned") is not None),
            "claims_returned_unknown_attempts": sum(1 for d in attempts if d.get("claims_returned") is None),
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

# FIX-EVIDENCE-01 (Блок A): максимальное число повторных попыток при ошибке
# JSON-декодирования ответа модели. Используется существующая бесплатная
# карусель gemini_dispatcher.py — без платного резервного API.
MAX_JSON_RETRIES = 2

# Необязательные секции, для которых JSON/структурные ошибки не повторяются:
# одна попытка, затем фиксируемый пропуск секции (см. process_one). Транспортные
# ошибки (HTTP 429/503, таймауты) обрабатывает gemini_dispatcher и это не касается.
NO_JSON_RETRY_SECTIONS = frozenset({"alternative"})


def _json_attempts_for(cat: str) -> int:
    """Общее число запросов секции при JSON/структурных ошибках."""
    return 1 if cat in NO_JSON_RETRY_SECTIONS else MAX_JSON_RETRIES + 1


def _raw_claims_count(parsed):
    """Длина распарсенного массива claims ДО фильтрации; None, если массива нет."""
    if isinstance(parsed, dict) and isinstance(parsed.get("claims"), list):
        return len(parsed["claims"])
    return None


def _structure_retry_note(structure_errors) -> str:
    """Повтор после structure_validation_failed: только ошибки текущего ответа."""
    lines = "\n".join(
        f"- {e.get('path')}: {e.get('reason')}" for e in structure_errors
    )
    return (
        "\n\nYour previous response failed schema validation with these errors:\n"
        f"{lines}\n"
        "Return a JSON object {\"claims\": [...]} in which every element of claims "
        "has all required fields: statement, category, source_url, quote. "
        "Fix only the listed problems; return strictly valid JSON only."
    )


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


def _is_claim_list_root(data) -> bool:
    """Корень-список, где каждый элемент — объект (кандидат в claim).
    Пустой список тоже подходит: станет {"claims": []} и пойдёт по штатному
    пути пустого ответа секции (без покрытия секции)."""
    return isinstance(data, list) and all(isinstance(x, dict) for x in data)


def _parse_json_diagnosed_local(raw_text: str) -> dict:
    """FIX-EVIDENCE-01 (Блок A) + Блок 2: строгий разбор JSON-ответа с
    диагностикой и явной структурной валидацией.

    Сначала сохраняется сырой ответ, затем json.loads в строгом режиме:
    без извлечения обрывков через raw_decode и без опасного repair. Если
    разбор не удался — data=None, ошибка сохраняется.

    Блок 2: добавляет структурную валидацию всех уровней (корень,
    секции, claim-поля, вложенные evidence). structure_errors — список
    диагностических записей; пустой = структура валидна.
    """
    from scripts.pipeline_guards import (
        parse_json_diagnosed,
        parse_json_diagnosed_strict,
        validate_structure_result,
    )
    diag = parse_json_diagnosed(raw_text)
    if diag.get("error") is None and _is_claim_list_root(diag.get("data")):
        # Нормализация корня: список объектов -> {"claims": [...]}. Элементы не
        # меняются; их поля и цитаты проверяются штатной схемой и exact-quote.
        data = {"claims": diag["data"]}
        diag["data"] = data
        diag["mutations"] = list(diag.get("mutations") or []) + ["root_list_wrapped_as_claims"]
        diag["structure_errors"] = validate_structure_result(data).errors
        return diag
    # Прочие случаи (скаляры, смешанные списки, списки не-объектов, объекты) —
    # прежний путь без изменений.
    return parse_json_diagnosed_strict(raw_text)


LIMIT_SCOPE_RULE = (
    "For category='limit' count an age range, a required external device or operating system, "
    "or a part missing from the box as a limit ONLY when the verbatim quote directly links it to "
    "the ability to use the product. Ordinary specifications, sizes, or features without such an "
    "impact are NOT limits and must not be extracted as limit claims. "
)


def _ask_pass_prompt(cat: str, foc: str, name: str, mat: list[dict]) -> str:
    """BLOCKER-02/ISSUE-07: промпт запроса — evidence_spans[].

    Модель должна сформировать evidence_spans[] с независимыми фрагментами
    (1-4), каждый — дословные предложения со своим source_url (фрагменты
    могут принадлежать разным источникам). Запрос и пример JSON согласованы
    с обработкой результата (claim-loop читает evidence_spans[]).
    """
    return (
        f"Maximize factual recall for category='{cat}' ({foc}) about {name}: "
        + (LIMIT_SCOPE_RULE if cat == "limit" else "")
        + "extract every distinct fact separately (aim for 8-15 items if present). "
        "Write statement in Russian (1-2 calm sentences stating ONLY what is directly supported by quote, "
        "keeping all numbers, conditions, and examples; no marketing hype or first-person testing). "
        "Extract EVERY distinct verifiable fact with NO upper limit (one atomic fact per item). Take quote as 1-3 exact continuous sentences copied verbatim from a single paragraph. "
        "For alternative claims include alternative_name: the exact candidate product name; do not infer independence from a directory listing. "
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
    last_structure_errors: list = []
    for attempt in range(_json_attempts_for(cat)):
        note = ""
        if attempt > 0 and last_error is not None:
            if last_structure_errors:
                note = _structure_retry_note(last_structure_errors)
            else:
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
        structure_errors = parsed_diag.get("structure_errors") or []
        raw_count = _raw_claims_count(parsed_diag.get("data")) if parsed_diag["error"] is None else None
        if parsed_diag["error"] is None and not structure_errors:
            parsed = parsed_diag["data"]
            cl = _mc_flatten_claims(parsed)
            out = {"claims": cl}
            _STAGE1_RAW_LOG.append({"pass": cat, "model": res.get("model"), "raw_text": raw_text, "parsed_claims": cl, "attempt": attempt})
            _STAGE1_JSON_DIAG.append({**diag, "parse_status": "ok", "parse_error": None,
                                      "recovered": parsed_diag["recovered"],
                                      "fence_stripped": parsed_diag["fence_stripped"],
                                      "mutations": parsed_diag["mutations"],
                                      "structure_errors": [],
                                      "claims_returned": raw_count})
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
                structure2 = parsed2_diag.get("structure_errors") or []
                raw_count2 = _raw_claims_count(parsed2_diag.get("data")) if parsed2_diag["error"] is None else None
                if parsed2_diag["error"] is None and not structure2:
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
                                              "empty_claims": not cl2,
                                              "claims_returned": raw_count2})
                    if cl2:
                        out = {"claims": cl2}
                        out, res = p2, res2
                        cl = out.get("claims") or []
                else:
                    # ISSUE-05 + Блок 2: ошибка второй попытки (разбора или
                    # структуры) тоже фиксируется — диагностика попыток
                    # достоверна.
                    _second_err = parsed2_diag["error"]
                    if _second_err is None and structure2:
                        _second_err = (
                            f"structure_validation_failed: {len(structure2)} errors"
                        )
                    _STAGE1_JSON_DIAG.append({**diag2, "parse_status": "failed",
                                              "parse_error": _second_err,
                                              "recovered": parsed2_diag["recovered"],
                                              "fence_stripped": parsed2_diag["fence_stripped"],
                                              "mutations": parsed2_diag["mutations"],
                                              "structure_errors": structure2,
                                              "claims_returned": raw_count2})
            sample_u = cl[0].get("source_url") if cl else None
            print(f"  PASS done '{cat}': raw={len(cl)} sample_url={sample_u}", flush=True)
            return out, res
        # Блок 2: ошибки структуры — тоже失败 попытки. Если JSON декодируется,
        # но структура не валидна, last_error = структурная диагностика.
        if parsed_diag["error"] is None and structure_errors:
            last_error = (
                f"structure_validation_failed: {len(structure_errors)} errors: "
                + "; ".join(
                    f"{e.get('path')}: {e.get('reason')}"
                    for e in structure_errors[:5]
                )
            )
            last_structure_errors = structure_errors
        else:
            last_error = parsed_diag["error"]
            last_structure_errors = []
        _STAGE1_JSON_DIAG.append({**diag, "parse_status": "failed", "parse_error": last_error,
                                  "recovered": parsed_diag["recovered"],
                                  "fence_stripped": parsed_diag["fence_stripped"],
                                  "mutations": parsed_diag["mutations"],
                                  "structure_errors": structure_errors,
                                  "claims_returned": raw_count})
        print(f"  PASS json parse failed (attempt {attempt}) '{cat}': {last_error}", flush=True)

    # Все попытки истощились: изоляция сбоя только этой секции — результаты
    # уже обработанных секций не теряются (обрабатывается вызывателем).
    # Потеря обязательной секции/структуры — не успешная карточка; необязательная
    # секция alternative пропускается вызывателем без падения кандидата.
    _STAGE1_SECTION_FAILURES[cat] = f"json_parse_or_structure_failure: {last_error}"
    retries = _json_attempts_for(cat) - 1
    raise RuntimeError(
        f"JSON parse/structure failed for section '{cat}' "
        f"after {retries} retries: {last_error}"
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
    sources = {s["id"]: s.get("url") for s in bundle.get("sources", [])}
    spans = [span for c in accepted for span in (c.get("evidence_spans") or [])]
    for evidence in bundle.get("evidence", []):
        matches = [span for span in spans
                   if canonicalize_url(span.get("source_url") or "") == sources.get(evidence.get("sourceId"))
                   and span.get("normalized_quote") == evidence.get("excerpt")]
        if matches:
            evidence["material_fragments"] = [
                {k:span.get(k) for k in ("request_id","run_id","material_id","body_sha256","url_id","discovery_method","source_sitemap_url",
                  "raw_http","source_url","start_offset","end_offset","normalized_quote","match_type")}
                for span in matches]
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


def _gemini_dedup_key(page: dict, url: str) -> tuple:
    """Дедупликациялық ключ для fetch-цикла gemini_pipeline.

    Возвращает (canonical final_url, content_hash) — контентный хэш
    строится БЕЗ заголовков метаданных прокси (URL Source: /
    Final URL: / Markdown Content:), чтобы одна canonical страница
    (кейс Khan Academy Kids) не считалась 21 независимым источником.
    """
    final_url = str(page.get("final_url") or page.get("url") or url)
    content_for_hash = re.sub(
        r"^\s*URL Source:\s*\S+\s*", "", page.get("text", ""),
        flags=re.I | re.M)
    content_for_hash = re.sub(
        r"^\s*Final URL:\s*\S+\s*", "", content_for_hash,
        flags=re.I | re.M)
    content_for_hash = re.sub(
        r"^\s*Markdown Content:[^\S\n]*\r?\n", "",
        content_for_hash, flags=re.I | re.M)
    content_for_hash = re.sub(r"^\s+", "", content_for_hash)
    content_hash = hashlib.sha256(
        content_for_hash.encode("utf-8", errors="replace")
    ).hexdigest()
    canon_final = canonicalize_url(final_url)
    return canon_final, content_hash


# PR 6: одинаковая техническая оболочка (SPA-shell) с HTTP 200 и одним SHA-256 тела,
# полученная подряд с разных URL этого же кандидата, прекращает обход оставшихся страниц.
# Порог — число подряд идущих одинаковых оболочек; длина и процент похожести не используются.
SHELL_REPEAT_STOP = 3
SHELL_REPEAT_REASON = "repeated_identical_shell_response"


def _shell_repeat_key(page: dict):
    """SHA-256 тела страницы, если она HTTP 200 и классифицирована валидатором как техническая оболочка.

    Оболочка: content_status empty_content с признаком js_only_shell или html_heavy_empty_text.
    Пустое тело (empty_page_text), HTTP-ошибки и полезные страницы ключа не дают.
    """
    from research.content_validator import EMPTY_CONTENT
    if page.get("target_http_status") != 200 or page.get("content_status") != EMPTY_CONTENT:
        return None
    signals = page.get("empty_content_signals") or {}
    if not (signals.get("js_only_shell") or signals.get("html_heavy_empty_text")):
        return None
    sha = page.get("body_sha256")
    return sha if isinstance(sha, str) and sha else None


def _collect_run_pages(item: dict, record: dict, root: Path, run_id: str):
    """Existing production fetch/material stage, separated for transport integration tests.

    No old source-materials are read. Every attempt is archived before extraction;
    all conflicting versions remain diagnostic and cannot enter the model prompt.
    """
    from research.automatic_pipeline import write_raw_http, make_request_id
    from research.content_validator import classify_page, classify_fetch_failure, is_static_asset
    urls = _collect_candidate_urls(item, record)
    from research.sitemap_discovery import Discovery, settings
    discovery_config = settings(_active_profile())
    enabled = os.environ.get("MC_SITEMAP_DISCOVERY", str(int(discovery_config["enabled"]))) == "1"
    discovery = None
    if enabled:
        discovery = Discovery(root, run_id, item["url"], _active_profile())
        # Do NOT enqueue profile_path blindly before discovery.discover().
        for position, candidate in enumerate(urls):
            method = "initial_url" if position == 0 else (
                "input_url" if candidate in [record.get("tg"), *(record.get("extra_urls") or [])]
                or urlparse(candidate).hostname != urlparse(item["url"]).hostname else "profile_path")
            if method == "profile_path":
                continue
            if method == "input_url" and not discovery_config["input_urls"]:
                continue
            discovery.add(candidate, method, item["url"])
        try:
            discovery.discover()
            discovery.apply_profile_path_fallback(
                _active_profile().get("url_suffixes") or [],
                item["url"],
            )
        except Exception:
            discovery.finish("discovery_aborted_fail_closed")
            raise
    pages, results, rejected = [], [], []
    versions = {}
    attempted = set()
    index = -1
    stop_reason = "candidates_exhausted"
    shell_run_key, shell_run_len = None, 0  # серия подряд идущих одинаковых оболочек
    budget = (discovery_config["base_fetch_budget"] + discovery_config["additional_fetch_budget"]) if discovery else MAX_TOTAL_FETCH
    while True:
        index += 1
        if index >= budget:
            stop_reason = "fetch_budget_exhausted_coverage_may_be_incomplete"
            break
        url = discovery.next_url(attempted, index >= discovery_config["base_fetch_budget"]) if discovery else (urls[index] if index < len(urls) else None)
        if not url:
            if discovery and discovery.stop_reason:
                stop_reason = discovery.stop_reason
            break
        attempted.add(url)
        candidate_key = item.get("candidate_id", "candidate")
        if discovery:
            candidate_key = str(candidate_key)+":"+hashlib.sha256(url.encode()).hexdigest()
        rid = make_request_id(run_id, candidate_key, record.get("id", "item"), index)
        base = {"run_id":run_id,"request_id":rid,"url":url,"requested_url":url,
                "final_url":None,"target_http_status":None,"proxy_http_status":None,
                "usable":False}
        if discovery:
            base.update(discovery.metadata(url))
            if not discovery.allowed(url):
                # Код причины: blocked_by_unknown_robots (robots.txt недоступен) или прежний robots_blocked_or_unknown.
                code = discovery.robots_block_code(url)
                discovery.update(url, fetch_status=code, exclusion_reason=code)
                results.append({**base,"status":code,"content_status":"not_fetched","reason":code})
                # A denied URL does not consume the HTML request budget.
                index -= 1
                shell_run_key, shell_run_len = None, 0
                continue
        if is_static_asset(url):
            results.append({**base,"status":"static_asset","content_status":"static_asset","reason":"static_asset_filtered_before_fetch"})
            if discovery:
                discovery.update(url,fetch_status="excluded",exclusion_reason="static_asset")
                index -= 1
            shell_run_key, shell_run_len = None, 0
            continue
        try:
            if discovery:
                page = fetch_page(url, request_id=rid, network_policy=discovery.policy, direct_only=True,
                                  timeout_seconds=discovery_config["request_timeout_seconds"])
            else:
                page = _fetch_with_fallback(url)
        except Exception as error:
            info = classify_fetch_failure(error)
            failed_page = getattr(error,"page",{})
            # host_not_allowed: диагностика в полях строки Discovery (reason, requested_url,
            # final_url, redirect_chain, error_detail); URL санитизированы.
            host_failure = host_not_allowed_diagnostics(url, failed_page)
            if host_failure:
                info.update(host_failure)
            # PR 7: тип причины, безопасное сообщение и этап; существующие поля не перезаписываются.
            for key, value in fetch_failure_fields(error).items():
                info.setdefault(key, value)
            rid = getattr(error,"request_id",rid)
            archive = write_raw_http(root,rid,{**base,**failed_page,**info},"fetch_failed",run_id)
            results.append({**base,**info,"request_id":rid,"status":"failed","raw_http":archive})
            if discovery:
                discovery.update(url,fetch_status="fetch_failed",exclusion_reason=info.get("reason", "fetch_failed"))
            shell_run_key, shell_run_len = None, 0
            continue
        rid = page.get("request_id") or rid
        page.update(request_id=rid, run_id=run_id, requested_url=url)
        if discovery:
            page.update(discovery.metadata(url))
        validation = classify_page(page)
        if is_static_asset(page.get("final_url") or ""):
            validation.update(usable=False, content_status="static_asset",reason="static_asset_after_redirect")
        page.update(validation)
        archive = write_raw_http(root, rid, page, validation["content_status"], run_id)
        raw_ref = {k:archive.get(k) for k in ("request_id","run_id","attempt_id","sha256","bytes","body_file","body_representation")}
        raw_ref["index_file"] = str((root/"raw-http/index.jsonl").resolve())
        if archive.get("save_error"):
            page.update(usable=False,content_status="fetch_failed",reason="raw_archive_unavailable")
        page["raw_http"] = raw_ref
        page["body_sha256"] = archive.get("sha256")
        page["material_id"] = hashlib.sha256((run_id+":"+rid+":"+str(archive.get("sha256"))).encode()).hexdigest()
        report = {**base, **{k:page.get(k) for k in (
            "request_id","parent_request_id","root_request_id","final_url","target_http_status","proxy_http_status","content_status",
            "usable","reason","attempts","fallback_reason","content_type","text_length","raw_http","material_id")}}
        report["url"] = page.get("url") or url
        report["status"] = "fetched" if page["usable"] else page["content_status"]
        report["provenance"] = _build_provenance(
            page,
            _classify_source_type(page.get("url") or url, item.get("url")),
        )
        results.append(report)
        page["_report"] = report
        if discovery:
            discovery.observe(url, page)
            if index == 0 and page["usable"]:
                final = page.get("final_url") or url
                if urlparse(final).path.endswith("/") and urlparse(final).path != "/":
                    discovery.apply_profile_path_fallback(
                        _active_profile().get("url_suffixes") or [],
                        final,
                    )
        # Each record is preserved even if a later URL conflicts with it.
        if page["usable"]:
            canonical, digest = _gemini_dedup_key(page, url)
            versions.setdefault(canonical, []).append((digest,page))
            if discovery and page.get("discovery_canonical"):
                # Canonical declarations are diagnostic hints, not evidence merges.
                # Conflicting texts sharing one official canonical fail closed.
                versions.setdefault("declared:"+page["discovery_canonical"], []).append((digest,page))
            pages.append(page)
            if not discovery and index == 0:
                final = page.get("final_url") or page.get("url") or url
                parsed = urlparse(final)
                if parsed.path.endswith("/") and parsed.path != "/":
                    for suffix in (_active_profile().get("url_suffixes") or []):
                        candidate = final.rstrip("/")+suffix
                        if candidate not in urls:urls.append(candidate)
                for candidate in _extract_discoverable_links(page.get("html") or "",final,MAX_AUTO_DISCOVERED_URLS):
                    if candidate not in urls:urls.append(candidate)
        else:
            rejected.append(page)
        key = _shell_repeat_key(page)
        if key and key == shell_run_key:
            shell_run_len += 1
        else:
            shell_run_key, shell_run_len = (key, 1) if key else (None, 0)
        if shell_run_len >= SHELL_REPEAT_STOP:
            # Оставшиеся URL кандидата не запрашиваются; причина уходит в exclusion_reason
            # через существующий discovery.finish(stop_reason).
            stop_reason = SHELL_REPEAT_REASON
            break
    for entries in versions.values():
        if len({digest for digest,_ in entries}) > 1:
            for _,page in entries:
                page.update(usable=False,content_status="source_conflict",reason="conflicting_canonical_url_versions")
                page["_report"].update(usable=False,content_status="source_conflict",status="source_conflict",reason=page["reason"])
    kept, seen = [], {}
    for page in pages:
        if not page["usable"]:
            rejected.append(page)
            continue
        digest = hashlib.sha256(re.sub(r"\s+"," ",re.sub(r"https?://\S+"," ",page["text"])).strip().encode()).hexdigest()
        # Группа = все принятые страницы с одним предварительным SHA-256. Отказ
        # только при полном совпадении _normalize_ws(text) с одной из них; иначе
        # страница сохраняется и входит в группу (C == B при A != B → дубликат B).
        group = seen.setdefault(digest, [])
        full_text = _normalize_ws(page.get("text") or "")
        original = next((p for p in group if _normalize_ws(p.get("text") or "") == full_text), None)
        if original is not None:
            page.update(usable=False,content_status="duplicate_content",reason="identical_text_as_earlier_page")
            page["_report"].update(usable=False,content_status="duplicate_content",status="duplicate_text",reason=page["reason"])
            # Явный алиас duplicate_url -> accepted_page: только на совпавшую
            # принятую страницу при полном совпадении нормализованного текста.
            # Цитаты потом сверяются с текстом принятой страницы, а не дубликата.
            page["duplicate_of"] = original["url"]
            aliases = original.setdefault("duplicate_aliases", [])
            for alias_url in (page.get("requested_url"), page.get("url"), page.get("final_url")):
                if alias_url and alias_url != original["url"] and alias_url not in aliases:
                    aliases.append(alias_url)
            rejected.append(page)
        else:
            group.append(page);kept.append(page)
    def material(page):
        fields=("request_id","parent_request_id","root_request_id","run_id","requested_url","final_url","target_http_status","proxy_http_status",
                "content_status","usable","reason","content_type","raw_http","body_sha256","material_id","via","attempts",
                "url_id","discovery_method","discovery_sources","source_sitemap_url","source_origin","duplicate_of")
        src_type = _classify_source_type(page.get("url") or page["requested_url"], item.get("url"))
        return {
            "url": page.get("url") or page["requested_url"],
            "text": page.get("text", ""),
            "source_type": src_type,
            **{k: page.get(k) for k in fields},
            "provenance": _build_provenance(page, src_type),
        }
    materials = [material(p) for p in kept]
    diagnostics = [material(p) for p in rejected]
    for filename,data in (("source-materials.json",materials),("rejected-source-materials.json",diagnostics)):
        (root/filename).write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    if discovery:
        for page in pages:
            if not page.get("usable"):
                discovery.update(page["requested_url"],fetch_status=page["content_status"],exclusion_reason=page.get("reason"))
        discovery.finish(stop_reason)
    return kept, materials, results, diagnostics


def _status_count_in_jsonl(path: Path, status: str) -> int:
    """Число записей registry (discovery-urls.jsonl) с заданным fetch_status.

    not_selected не попадает в fetch_results (такие URL не запрашивались из-за
    бюджета), поэтому считаем его по реестру обнаружения, который пишет finish().
    """
    if not path.exists():
        return 0
    count = 0
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            # Одна битая строка реестра не должна ронять весь запуск:
            # диагностика в stderr, подсчёт валидных строк продолжается.
            print(
                f"REGISTRY_LINE_SKIPPED: {path.name}:{lineno} "
                f"colno={exc.colno} {exc.msg}",
                file=sys.stderr,
            )
            continue
        if isinstance(row, dict) and row.get("fetch_status") == status:
            count += 1
    return count


def _write_pipeline_error(root: Path, stage: str, exc: BaseException) -> None:
    """Сохранить диагностику необработанного исключения в каталог текущего запуска."""
    payload = {
        "stage": stage,
        "error_type": type(exc).__name__,
        "message": str(exc),
        "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
    }
    if isinstance(exc, json.JSONDecodeError):
        doc = exc.doc or ""
        pos = exc.pos or 0
        payload.update({
            "input_len": len(doc),
            "input_sha256": hashlib.sha256(doc.encode("utf-8")).hexdigest(),
            "lineno": exc.lineno,
            "colno": exc.colno,
            "pos": pos,
            "fragment": doc[max(0, pos - 80): pos + 80],
        })
    try:
        root.mkdir(parents=True, exist_ok=True)
        (root / "pipeline-error.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def _fetch_summary(fetch_results: list, not_selected_count: int = 0) -> dict:
    """Единая сводка получения для ветки без пригодных страниц и успешной ветки.

    not_fetched_candidates = записи fetch_results (not_fetched, static_asset без
    raw_http) + not_selected из реестра. attempted_page_urls вычитает только
    записи, которые реально есть в fetch_results.
    """
    not_fetched_in_results = sum(
        r.get("content_status") in {"not_fetched", "static_asset"} and not r.get("raw_http")
        for r in fetch_results
    )
    return {
        "total_requests": len(fetch_results),
        "not_fetched_candidates": not_fetched_in_results + not_selected_count,
        "not_selected_candidates": not_selected_count,
        "attempted_page_urls": len(fetch_results) - not_fetched_in_results,
        "fetched": sum(1 for r in fetch_results if r.get("status") == "fetched"),
        "failed": sum(1 for r in fetch_results if r.get("status") == "failed"),
        "duplicate_text": sum(1 for r in fetch_results if r.get("content_status") == "duplicate_content"),
        "duplicate_url": sum(1 for r in fetch_results if r.get("status") == "duplicate_url"),
        "soft_404": sum(1 for r in fetch_results if r.get("content_status") == "soft_404"),
        "generic_shell": sum(1 for r in fetch_results if r.get("content_status") == "generic_shell"),
        "empty_content": sum(1 for r in fetch_results if r.get("content_status") == "empty_content"),
        "http_error": sum(1 for r in fetch_results if r.get("content_status") == "http_error"),
    }


def process_one(candidate_id: str | None = None):
    queue = CandidateQueue()
    item = queue.claim_next() if candidate_id is None else queue.claim_next(candidate_id=candidate_id)

    if item is None:
        if candidate_id:
            print(f"CANDIDATE_NOT_QUEUED: {candidate_id}")
            return 3
        print("QUEUE_EMPTY")
        return 0

    cid = item["candidate_id"]
    root = None
    stage = "claim"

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

        root = (app_data_root() / safe_filename(item_id) / "gemini-runs"
                / datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        root.mkdir(parents=True, exist_ok=False)
        run_id = root.name
        stage = "collect"
        pages, material, fetch_results, fetch_diagnostics = _collect_run_pages(
            item, record, root, run_id)
        fetch_summary = _fetch_summary(
            fetch_results, _status_count_in_jsonl(root / "discovery-urls.jsonl", "not_selected"))
        duplicate_text_count = fetch_summary["duplicate_text"]
        if not pages:
            # Persist diagnostics even when no model/claim extraction is possible.
            stop = stop_reason_code(fetch_results)
            (root / "report.json").write_text(json.dumps({
                "run_id":run_id, "fetch_results":fetch_results,
                "fetch_summary": fetch_summary,
                "claims_accepted_after_exact_quote_check":0,
                "status":"no_usable_sources"},ensure_ascii=False,indent=2)+"\n")
            if stop:
                raise RuntimeError(stop)
            raise RuntimeError("No source pages could be collected")

        stage = "process"
        pass_specs = [
            ("capability", {"official", "docs", "independent"}, "concrete product capabilities, editing tools, captions/subtitles, transcription, voice/dubbing, AI generation, templates, screen recording, export options, supported formats, languages, platforms, APIs, or integrations (return 5-8 distinct atomic facts; quote may be any exact contiguous phrase, heading, or bullet item copied verbatim from the page)"),
            ("pricing", {"pricing", "official"}, "any pricing, free start, trial, billing model, per-seat charging, payment methods, currency, education plans, or credit refresh terms (even when exact dollar tiers are omitted)"),
            ("limit", {"pricing", "docs", "official"}, "any numeric, policy, input, or output scope limits, fair-use caps, minute allowances, non-rollover rules, fixed output counts (e.g. top 5 competitors, 10 ideas, 5 posts), required link types, no-signup constraints, or accuracy caveats; count an age range, a required external device/OS, or a missing-in-box part as a limit ONLY when the verbatim quote directly ties it to being able to use the product (ordinary specifications without such impact are not limits)"),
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
        # Явные алиасы дубликатов (заполняются только веткой duplicate_content).
        page_aliases = {a: p["url"] for p in pages for a in (p.get("duplicate_aliases") or [])}
        # AUD-05: канонический индекс страниц с detection коллизий.
        canonical_index = _build_canonical_page_index(
            {u: p["text"] for u, p in pages_by_url.items()})
        folded_pages = {u: _fold_text(p["text"]) for u, p in pages_by_url.items()}
        # FIX-EVIDENCE-01 (Блок B): ws-нормированные страницы — для
        # normalized_exact-фрагментов (контекст и сравнение по пробелам).
        norm_pages = {u: _normalize_ws(p["text"]) for u, p in pages_by_url.items()}
        snippets_by_url = {page["url"]: [] for page in pages}
        # Fix #2: контекст каждой цитаты по сторонам (для семантической проверки,
        # не для доказательности — доказательная часть — цитата-anchor).
        snippet_contexts = {page["url"]: {} for page in pages}
        accepted = []
        alternative_diagnostics = []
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
            "invalid_source_url": 0, "source_url_conflict": 0,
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
            # AUD-05: разрешение source_url через канонический индекс —
            # невалидный URL не получает fallback на raw-строку, а
            # конфликт канонизации не подтверждает claim.
            _resolved_text, _resolve_status = _resolve_source_text(
                canonical_index, url)
            if _resolve_status in ("invalid_source_url",
                                   "source_url_conflict"):
                dropped_reasons[_resolve_status] += 1
                _conflicts = []
                if _resolve_status == "source_url_conflict":
                    try:
                        _ckey = canonicalize_url(url)
                        _conflicts = canonical_index.get(_ckey, {}).get(
                            "conflicts", [])
                    except Exception:
                        pass
                _STAGE1_DROPPED.append({
                    "reason": _resolve_status, "category": category,
                    "url": url, "statement": claim.get("statement"),
                    "conflicts": _conflicts,
                })
                continue
            _resolved_key = _resolve_claim_page_key(url, pages_by_url, page_aliases)
            if _resolved_key is None:
                dropped_reasons["url_not_fetched"] += 1
                _STAGE1_DROPPED.append({"reason": "url_not_fetched", "category": category, "url": url, "statement": claim.get("statement")})
                continue
            # Дальше весь путь работает с ключом принятой страницы.
            url = _resolved_key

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
            _validated_mt = _require_match_type(claim_match_type, quote_match_types)
            quote_match_types[_validated_mt] += 1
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
                if a.get("source_page_url") == url
            } | {_fold_text(s) for s in snippets_by_url[url]}
            if set(folded_quotes) <= existing_folded:
                dropped_reasons["duplicate_quote"] += 1
                continue
            if category == "alternative":
                from research.use_case_agent import classify_alternative
                # Model supplies a candidate name, never an ownership verdict.
                candidate_name = claim.get("alternative_name") or claim.get("name") or ""
                source_checked_at = {
                    p["url"]: p.get("fetched_at") or p.get("received_at")
                    for p in pages if p.get("fetched_at") or p.get("received_at")
                }
                decision = classify_alternative(
                    {"name":candidate_name, "exact_quote":quote, "source_url":url},
                    item_name, item_name,
                    {p["url"]:p["text"] for p in pages},
                    official_sources={m["url"] for m in material if m["source_type"] in {"official","docs","pricing"}},
                    source_checked_at=source_checked_at)
                alternative_diagnostics.append(decision)
                if decision["decision"] != "accepted":
                    _STAGE1_DROPPED.append({"category":category, "statement":statement, **decision})
                    dropped_reasons[decision["reason"]] = dropped_reasons.get(decision["reason"],0)+1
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
            for span in span_records:
                pg = pages_by_url[span.get("source_url") or url]
                span.update({k:pg.get(k) for k in ("request_id","run_id","material_id","body_sha256","raw_http","url_id","discovery_method","source_sitemap_url")})
            accepted.append({
                "category": category,
                "statement": statement,
                "source_url": _canonical_source_url(url),
                "source_page_url": url,
                "source_request_id": _pg_obj.get("request_id"),
                "source_url_id": _pg_obj.get("url_id"),
                "source_body_sha256": _pg_obj.get("body_sha256"),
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
                # AUD-03: aggregate-маркер неоднозначности передаётся в
                # итоговую claim-структуру (всё evidence_spans тоже).
                "ambiguous_quote": any(
                    r.get("ambiguous_quote") for r in span_records),
                "volatile": bool(
                    claim.get("volatile", category in {"pricing", "limit"})
                )
            })

        raw_sources = _build_raw_sources(pages, snippets_by_url, snippet_contexts, item)

        # Stage 1->2: resolve actual product_type -> contract-valid item_kind
        # so physical products (e.g. Curious Universe) are never labeled 'ai_service'.
        from scripts.price_classifier import classify_product_type, resolve_item_kind
        product_type_info = classify_product_type(
            {"name": item_name, "kind": item_kind},
            accepted,
        )
        if product_type_info["product_type"] in {"physical_product", "digital_app"}:
            item_kind = resolve_item_kind(product_type_info["product_type"], {"kind": item_kind})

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

        from research.sitemap_discovery import record_claim_coverage
        record_claim_coverage(root, accepted, dossier["candidateClaims"])
        claims = dossier["candidateClaims"]
        report = {
            "candidate_id": cid,
            "item_id": item_id,
            "item_name": item_name,
            "fetched_at": fetched_at,
            "run_id": run_id,
            "fetch_results": fetch_results,
            "source_diagnostics": fetch_diagnostics,
            "alternative_diagnostics": alternative_diagnostics,
            # Блок B/F: сводка по статусам получения.
            "fetch_summary": fetch_summary,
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
        if root is not None:
            _write_pipeline_error(root, stage, exc)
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

    p_one = sub.add_parser(
        "process-one",
        help="Process one queued candidate through Gemini and Stage 4"
    )
    p_one.add_argument("--candidate-id", default=None,
                       help="claim exactly this queued candidate (batch waves)")
    sub.add_parser("stats", help="Show candidate queue statistics")

    args = parser.parse_args()

    if args.command == "discover":
        result = collect_one(args.source, args.id)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0

    if args.command == "process-one":
        return process_one(args.candidate_id)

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

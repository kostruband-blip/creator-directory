"""AUD-04: полноценный production replay по реальным сохранённым артефактам.

Прогоняет фактические production-функции MegaCatalog-v2 по артефактам
прогона kids-6-check-06:
- NetworkBlocked-адаптер на уровне фактических сетевых вызовов
  (_fetch_page_direct / _jina_fallback_raw через fetch_page);
- claims → evidence matching (_match_claim_spans / _match_span);
- semantic verification (AUD-08: независимая перепроверка без stored
  verdict + отдельное сравнение с сохранёнными вердиктами);
- use-case research (validate_use_case + сохранённые ответы verifier);
- price classification (detect_price / classify_price);
- schema gates (validate_artifact_version).

Никаких платных API-вызовов, никаких сетевых запросов: только сохранённые
артефакты. Отсутствующие этапы — MISSING / NOT_REPLAYABLE (не успех).
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.schema_version import CURRENT_SCHEMA_VERSION, validate_artifact_version
from scripts.pipeline_guards import validate_structure_result
from scripts.atomic_io import read_jsonl_manifest
from research.gemini_pipeline import (
    _build_canonical_page_index,
    _match_claim_spans,
    _match_span,
)
from research.research_engine import canonicalize_url
from research.use_case_agent import validate_use_case
from scripts.independent_semantic_recheck import (
    independent_pass,
    compare_with_stored,
)
from scripts.price_classifier import detect_price, classify_price


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_obj(obj) -> str:
    return hashlib.sha256(
        json.dumps(obj, ensure_ascii=False, sort_keys=True,
                   default=str).encode("utf-8")
    ).hexdigest()


class ReplayNetworkError(RuntimeError):
    """Сетевой запрос во время replay — заблокирован."""


class NetworkBlocked:
    """Адаптер, блокирующий все сетевые вызовы (AUD-04).

    Сохранённые ответы (raw HTTP bodies) возвращаются, если они есть;
    любая попытка к URL не из сохранённых — ReplayNetworkError + счётчик.
    """

    def __init__(self, stored_responses: dict | None = None):
        self._stored = stored_responses or {}
        self.network_calls = 0

    def direct(self, url: str, request_id: str = "") -> dict:
        if url in self._stored:
            return self._stored[url]
        self.network_calls += 1
        raise ReplayNetworkError(f"network call blocked during replay: {url}")

    def fallback(self, url: str, request_id: str = "") -> str:
        if url in self._stored:
            return self._stored[url]
        self.network_calls += 1
        raise ReplayNetworkError(
            f"fallback network call blocked during replay: {url}")


def install_network_block(fetcher: NetworkBlocked) -> NetworkBlocked:
    """AUD-04: адаптер на уровне ФАКТИЧЕСКИХ сетевых вызовов.

    fetch_page() самостоятельно вызывает _fetch_page_direct и
    _jina_fallback_raw — оба перенаправляются через адаптер. Весь
    цепочкой _collect_pages → _fetch_with_fallback → fetch_page
    оказываются заблокированы.
    """
    import research.automatic_pipeline as ap
    ap._fetch_page_direct = lambda url, request_id="": fetcher.direct(
        url, request_id)
    ap._jina_fallback_raw = lambda url, request_id="": fetcher.fallback(
        url, request_id)
    # Process-level: блок socket для любого сетевого вызова в процессе.
    import socket as _socket
    _real_socket = _socket.socket

    def _blocked_socket(*args, **kwargs):
        fetcher.network_calls += 1
        raise ReplayNetworkError("network call blocked at socket level")
    _socket.socket = _blocked_socket
    fetcher._real_socket = _real_socket
    return fetcher


def _fingerprint_stages(stages: list) -> dict:
    """Deterministic fingerprint stages data (M-1).

    Разделение: идентичность входных данных зависит от содержимого
    входов и результатов stage, НЕ от timing-метрик. `duration_s`
    остаётся в отчёте (отдельная метрика запуска), но исключается из
    fingerprint, чтобы одинаковые входы давали одинаковый SHA-256.
    """
    clean = []
    for item in stages:
        item_clean = {k: v for k, v in item.items() if k != "duration_s"}
        if "stages" in item_clean:
            item_clean["stages"] = [
                {k: v for k, v in st.items() if k != "duration_s"}
                for st in item_clean["stages"]
            ]
        clean.append(item_clean)
    return {"stages": clean}


def find_artifacts_root() -> Path:
    """Локализация артефактов kids-6-check-06.

    Порядок: 1) MC_REPLAY_ARTIFACTS; 2) Regression Corpus V1
    (tests/regression_corpus — постоянный датчик реальных данных,
    верифицируется verify_corpus.py); 3) legacy kids-6-raw.tar.gz в корне
    репозитория; 4) legacy /tmp/kids6-replay.
    """
    env = os.environ.get("MC_REPLAY_ARTIFACTS")
    if env and Path(env).exists():
        return Path(env)
    repo_root = Path(__file__).resolve().parents[2]
    corpus_raw = (repo_root / "tests" / "regression_corpus" / "raw"
                  / "20261224-155238Z")
    if corpus_raw.exists():
        return corpus_raw
    tar = repo_root / "kids-6-raw.tar.gz"
    if tar.exists():
        out = Path("/tmp/kids6-replay")
        if not (out / "20261224-155238Z").exists():
            subprocess.run(["tar", "-xzf", str(tar), "-C", str(out)],
                           check=True)
        return out / "20261224-155238Z"
    return Path("/tmp/kids6-replay/20261224-155238Z")


def load_run_dirs(root: Path) -> list[tuple[str, Path]]:
    """Все gemini-runs каталога kids-6-check-06."""
    runs = []
    if not root.exists():
        return runs
    for slug_dir in sorted(root.iterdir()):
        gr = slug_dir / "gemini-runs"
        if not gr.is_dir():
            continue
        for run_dir in sorted(gr.iterdir()):
            if run_dir.is_dir():
                runs.append((slug_dir.name, run_dir))
    return runs


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _stage(stage_id, production_function, inputs, outputs, accepted=0,
           rejected=0, skipped=0, reasons=None, status="PASS",
           notes=None, duration_s=0.0) -> dict:
    return {
        "stage_id": stage_id,
        "production_function": production_function,
        "inputs": inputs,
        "outputs": outputs,
        "accepted": accepted,
        "rejected": rejected,
        "skipped": skipped,
        "reasons": reasons or [],
        "status": status,
        "notes": notes or [],
        "duration_s": round(duration_s, 3),
    }


def replay_run(slug: str, run_dir: Path, fetcher: NetworkBlocked,
               stages: list) -> None:
    """Replay одного прогона через реальные production-функции."""
    t0 = time.monotonic()

    # --- Stage: source materials (фактические сохранённые страницы) ---
    sm = _load_json(run_dir / "source-materials.json")
    # Rеестр страниц: URL -> список ALL записей. При конфликте (одинаковый
    # URL, разное содержимое) ОБЕ версии сохраняются для диагностики.
    # pages_by_url — индекс для production-функций: конфликтующий URL
    # исключается из подтверждения claims (не выбирается одна версия).
    page_registry = {}
    pages_by_url = {}
    page_conflicts = []
    if isinstance(sm, list):
        for p in sm:
            if isinstance(p, dict) and p.get("url") and p.get("text"):
                page_registry.setdefault(p["url"], []).append(
                    {"url": p["url"], "text": p["text"],
                     "type": p.get("source_type")})
    for url, recs in page_registry.items():
        # Разделяем идентичные и отличные версии.
        texts = {r["text"] for r in recs}
        if len(texts) > 1:
            page_conflicts.append(url)
            # Конфликт: ни одна версия не эксклюзивно подтверждает claim.
            # Запись с conflict=True остаётся в pages_by_url для проверки,
            # но canonical-индекс ниже её исключает.
            pages_by_url[url] = {"url": url, "text": recs[-1]["text"],
                                 "type": recs[-1].get("type"),
                                 "conflict": True,
                                 "versions": len(recs)}
        else:
            pages_by_url[url] = {"url": url, "text": recs[0]["text"],
                                 "type": recs[0].get("type")}
    sm_status = "PASS" if pages_by_url else "MISSING"
    sm_notes = ["источник текстов страниц — сохранённые source-materials",
                "registry preserves all versions per URL"]
    if page_conflicts:
        sm_notes.append("URL conflicts: " + str(len(page_conflicts))
                        + " (both versions preserved, excluded from claim "
                        + "confirmation)")
        sm_status = "ERROR"
    # Диагностический реестр: URL -> список версий (sha256 + длина).
    # Полный реестр сохраняется в артефакт для диагностики после replay.
    page_registry_diag = {
        url: [{"sha256": _sha256(r["text"]), "len": len(r["text"])}
             for r in recs]
        for url, recs in page_registry.items()
    }
    stages.append(_stage(
        "source-materials", "replay: source-materials.json reader",
        inputs={"run_dir": str(run_dir)},
        outputs={"pages": len(pages_by_url),
                 "url_conflicts": len(page_conflicts),
                 "registry_urls": len(page_registry),
                 "registry": page_registry_diag},
        status=sm_status,
        notes=sm_notes))

    # AUD-05: конфликтующие URL (разное содержимое при одном URL) не
    # подтверждают claims; определены здесь для использования в
    # evidence-matching и use-case-research.
    conflicting_urls = set(page_conflicts)

    # --- Stage: raw HTTP (исходные байты ответа) ---
    # Data-driven: если raw-http артефакты есть — верифицируются manifest
    # (JSONL status) и sha256 каждого body; если нет (kids-6-check-06
    # предшествует write_raw_http) — NOT_REPLAYABLE с точной причиной.
    raw_dir = run_dir / "raw-http"
    manifest_path = raw_dir / "raw-http-manifest.jsonl"
    records, body_ok, body_bad, body_missing = [], 0, 0, 0
    if manifest_path.exists():
        records, m_status = read_jsonl_manifest(manifest_path)
        for rec in records:
            bf, digest = rec.get("body_file"), rec.get("sha256")
            if not bf or not digest or not Path(bf).exists():
                body_missing += 1
            elif sha256_file(Path(bf)) == digest:
                body_ok += 1
            else:
                body_bad += 1
        raw_status = ("PASS" if (m_status == "ok" and records
                                 and body_bad == 0 and body_missing == 0)
                      else "PARTIAL")
        raw_notes = [
            f"manifest status={m_status}, records={len(records)}",
            f"bodies: sha256_verified={body_ok} mismatch={body_bad} "
            f"missing={body_missing}",
        ]
        raw_inputs = {"manifest": "raw-http-manifest.jsonl"}
        raw_outputs = {"records": len(records),
                       "bodies_verified_sha256": body_ok,
                       "bodies_mismatch": body_bad,
                       "bodies_missing": body_missing}
    else:
        raw_status = "NOT_REPLAYABLE"
        raw_notes = [
            "raw HTTP bodies отсутствуют в сохранённых артефактах "
            "(kids-6-check-06 предшествует write_raw_http): недоступны "
            "body, response headers, HTTP status — replay от HTTP-уровня "
            "невозможен",
            "доступно: source-materials.json — извлечённый текст страниц "
            "(продукт acquisition); replay выполняется от него",
            "механизм write_raw_http (full body + sha256 + run_id + "
            "response_headers, атомарная запись, append-only JSONL "
            "manifest) покрыт behavior-тестами "
            "tests/test_raw_http_replayability.py",
            "kids-6-check-06 НЕ объявляется воспроизводимым от "
            "HTTP-уровня",
        ]
        raw_inputs = {"manifest": "raw-http-manifest (absent)"}
        raw_outputs = {}
    stages.append(_stage(
        "raw-http", "automatic_pipeline.write_raw_http",
        inputs=raw_inputs,
        outputs=raw_outputs, status=raw_status, notes=raw_notes))

    # --- Stage: dossier + evidence-store (schema gate) ---
    dossier = _load_json(run_dir / "stage4-dossier.json")
    bundle = _load_json(run_dir / "evidence-store-bundle.json")
    dossier_ok = bundle_ok = None
    if dossier is not None:
        try:
            dossier_ok = validate_artifact_version(dossier, "dossier")
        except ValueError as exc:
            dossier_ok = f"ERROR: {exc}"
    if bundle is not None:
        try:
            bundle_ok = validate_artifact_version(bundle, "evidence-store")
        except ValueError as exc:
            bundle_ok = f"ERROR: {exc}"
    gate_status = "PASS" if (dossier_ok and bundle_ok) else "ERROR"
    stages.append(_stage(
        "schema-gates", "scripts.schema_version.validate_artifact_version",
        inputs={"dossier": dossier_ok, "evidence-store": bundle_ok},
        outputs={}, status=gate_status))

    # --- Stage: claims (структурная валидация evidence-store-контракта) ---
    # evidence-store использует собственный формат (evidenceIds);
    # model-response validator — другой контракт. Разделяем: валидируем
    # evidence-store через validate_artifact (contract), model-claim для
    # matching重构ируем отдельно ниже.
    claims = (bundle or {}).get("claims") or [] if isinstance(bundle, dict) else []
    es_errors = []
    es_status_str = "MISSING"
    if isinstance(bundle, dict):
        try:
            from scripts.schema_version import validate_artifact, ArtifactSchemaError
            res = validate_artifact(bundle, "evidence-store")
            es_status_str = res.status
            es_errors = res.errors
        except ArtifactSchemaError as exc:
            es_errors = exc.errors
            es_status_str = "ERROR"
    # Защита от ложного PASS (P1-3): отсутствующий/некорректный
    # evidence-store НЕ может получить PASS. э_errors пуст только при
    # реально валидном bundle; bundle absent/не dict → MISSING/ERROR.
    if not isinstance(bundle, dict) or not bundle:
        claims_status = "MISSING"
    elif es_errors:
        claims_status = "ERROR"
    elif not claims:
        claims_status = "ERROR"
    else:
        claims_status = "PASS"
    stages.append(_stage(
        "claims", "scripts.schema_version.validate_artifact(evidence-store)",
        inputs={"claims_count": len(claims), "es_status": es_status_str},
        outputs={"struct_errors": len(es_errors)},
        accepted=len(claims) - (1 if es_errors else 0),
        rejected=1 if es_errors else 0, status=claims_status,
        notes=["evidence-store contract: " + es_status_str,
               "model-claim reconstruction for matching — separate"]
        + (["structural errors: " + str(len(es_errors))] if es_errors else [])))

    # --- Stage: evidence matching (реальная production-функция) ---
    matched = unmatched = 0
    match_detail = []
    # Индекс evidence: evidenceId -> source_url (через sourceId).
    ev_by_id = {e.get("id"): e for e in ((bundle or {}).get("evidence") or [])
                if isinstance(e, dict)}
    src_by_id = {s.get("id"): s for s in ((bundle or {}).get("sources") or [])
                 if isinstance(s, dict)}
    for c in claims:
        if not isinstance(c, dict):
            unmatched += 1
            continue
        # Reconstruct model-JSON claim from evidence-store artifacts:
        # evidenceIds -> evidence excerpt -> source url.
        model_claim = dict(c)
        spans = []
        for eid in (c.get("evidenceIds") or []):
            ev = ev_by_id.get(eid)
            if not isinstance(ev, dict):
                continue
            src = src_by_id.get(ev.get("sourceId"))
            su = (src or {}).get("url") if isinstance(src, dict) else ""
            # _match_claim_spans читает quote/text (model-JSON форма).
            spans.append({"source_url": su, "quote":
                          (ev.get("excerpt") or "")})
        if not spans:
            # claim без evidence — не проверяется.
            match_detail.append({"statement": (c.get("statement") or "")[:60],
                                 "verified": False,
                                 "match_type": "no_evidence"})
            unmatched += 1
            continue
        model_claim["evidence_spans"] = spans
        # production-функция сопоставления на реальных страницах.
        # Конфликтный URL не подтверждает claim (AUD-05).
        su = spans[0].get("source_url") or ""
        if su in conflicting_urls:
            unmatched += 1
            match_detail.append({"statement": (c.get("statement") or "")[:60],
                                 "verified": False,
                                 "match_type": "conflicted_url"})
            continue
        res = _match_claim_spans(
            model_claim, pages_by_url,
            source_url=su,
        )
        if res is None:
            unmatched += 1
            match_detail.append({"statement": (c.get("statement") or "")[:60],
                                 "verified": False})
        else:
            mtype, srecs = res
            ok = mtype in ("exact", "normalized_exact", "exact_fold",
                           "multi_span")
            matched += 1 if ok else 0
            unmatched += 0 if ok else 1
            match_detail.append({
                "statement": (c.get("statement") or "")[:60],
                "verified": ok, "match_type": mtype,
                "ambiguous": [s.get("ambiguous_quote") for s in srecs],
            })
    if not pages_by_url:
        match_status = "MISSING"
    elif matched > 0 and unmatched == 0:
        match_status = "PASS"
    elif matched == 0 and unmatched > 0:
        match_status = "FAIL"
    else:
        match_status = "PARTIAL"
    amb = sum(1 for d in match_detail
              if any(x for x in (d.get("ambiguous") or []) if x))
    match_notes = [f"ambiguous spans: {amb}"] if match_detail else []
    stages.append(_stage(
        "evidence-matching", "research.gemini_pipeline._match_claim_spans",
        inputs={"pages": len(pages_by_url), "claims": len(claims)},
        outputs={"matched": matched, "unmatched": unmatched},
        accepted=matched, rejected=unmatched, status=match_status,
        notes=match_notes))

    # --- Stage: semantic verification (AUD-08: независимая перепроверка) ---
    # Порядок фиксирует независимость: НЕЗАВИСИМЫЙ проход выполняется
    # первым и НЕ читает semantic-assessments.json (stored verdict не
    # является основанием). Сравнение с сохранёнными вердиктами —
    # отдельный шаг после пересчёта.
    indep = independent_pass(bundle or {}, sm or [])
    assessments = _load_json(run_dir / "semantic-assessments.json") or {}
    as_map = assessments.get("assessments") or {}
    cmp_result = compare_with_stored(indep, as_map)
    indep_summary = indep["summary"]
    cmp_counts = cmp_result["counts"]
    # Claim без сохранённого вердикта — не проверен при сравнении
    # (не уменьшает contradictions молча).
    claims_missing_assessment = cmp_counts.get("no_stored_verdict", 0)
    contradicted = (indep_summary["structural_defects"]
                    + cmp_counts.get("contradicted_by_structure", 0)
                    + cmp_counts.get("invalid_stored_verdict", 0))
    downgrade_required = cmp_counts.get(
        "downgrade_required_missing_numbers", 0)
    if not as_map:
        sem_status = "MISSING"
    elif contradicted:
        sem_status = "ERROR"
    elif claims_missing_assessment:
        sem_status = "PARTIAL"
    else:
        sem_status = "PASS"
    stages.append(_stage(
        "semantic-verification",
        "scripts.independent_semantic_recheck.independent_pass "
        "+ compare_with_stored",
        inputs={"claims": indep_summary["claims_total"],
                "pages": len(sm or []),
                "assessments_saved": len(as_map)},
        outputs={"independent_ok": indep_summary["ok"],
                 "numbers_missing": indep_summary[
                     "numbers_missing_from_excerpt"],
                 "structural_defects": indep_summary["structural_defects"],
                 "consistent_deterministic": cmp_counts.get(
                     "consistent_deterministic", 0),
                 "downgrade_required": downgrade_required,
                 "not_recomputable_free": cmp_counts.get(
                     "not_recomputable_free", 0),
                 "claims_missing_assessment": claims_missing_assessment},
        accepted=indep_summary["ok"], rejected=contradicted,
        status=sem_status,
        notes=["AUD-08: независимый проход (присутствие цитаты в странице, "
               "числовая согласованность, целостность связей "
               "evidence→source→page) выполняется БЕЗ сохранённого verdict; "
               "сравнение с stored — отдельный шаг",
               "граница честности: model-semantic суждение не пересчитывается "
               "(платная модель в production, не имитируется); не_воспроизво"
               "димые бесплатно stored-вердикты учитываются отдельно"]))

    # --- Stage: use-case research (validate_use_case + saved verifier) ---
    use_cases = _load_json(run_dir / "use-cases.json")
    uc_supported = uc_partial = uc_insufficient = 0
    # AUD-05: конфликтующие URL исключаются из подтверждения claims.
    pages_clean = {url: p["text"] for url, p in pages_by_url.items()
                   if url not in conflicting_urls}
    if isinstance(use_cases, dict):
        canonical_index = _build_canonical_page_index(pages_clean)
        # AUD-08: индекс claim -> {source_url, excerpt} по evidenceIds.
        claims_by_id = {}
        for c in claims:
            if not isinstance(c, dict) or not c.get("id"):
                continue
            spans = []
            for eid in (c.get("evidenceIds") or []):
                ev = ev_by_id.get(eid)
                if not isinstance(ev, dict):
                    continue
                src = src_by_id.get(ev.get("sourceId"))
                su = (src or {}).get("url") if isinstance(src, dict) else ""
                spans.append({"source_url": su, "excerpt": ev.get("excerpt", "")})
            claims_by_id[c.get("id")] = {
                "source_url": spans[0].get("source_url", "") if spans else "",
                "excerpt": spans[0].get("excerpt", "") if spans else "",
            }

        def _verifier(statement, excerpt, source_url, claim_id=None):
            """AUD-08: проверка связи step -> claim -> quote -> url.

            Не возвращает вердикт чужого claim по совпадению текста шага.
            Требует явной claim_id; проверяет, что claim принадлежит
            source_url и что excerpt — доказательство этого claim.
            """
            if not claim_id:
                # Без явной привязки — не подтвердить связь.
                return None
            claim = claims_by_id.get(claim_id)
            if not claim:
                return None
            # Привязка claim -> source_url (каноническое представление).
            claim_su = claim.get("source_url") or ""
            if claim_su and source_url and canonicalize_url(claim_su) != canonicalize_url(source_url):
                return None
            # Excerpt должен быть доказательством claim (excerpt evidence).
            claim_ex = claim.get("quote") or claim.get("excerpt") or ""
            if excerpt and claim_ex and excerpt.strip().lower() != claim_ex.strip().lower():
                return None
            v = (as_map.get(claim_id) or {}).get("verdict")
            return v if v in ("entailed", "inconclusive", "contradicted") else None

        page_texts = [p["text"].lower() for url, p in pages_by_url.items()
                      if url not in conflicting_urls]
        for uc in use_cases.get("use_cases") or []:
            if not isinstance(uc, dict):
                continue
            status, _ = validate_use_case(
                uc, page_texts, canonical_index=canonical_index,
                verifier=_verifier)
            if status == "supported":
                uc_supported += 1
            elif status == "partial":
                uc_partial += 1
            else:
                uc_insufficient += 1
    # PASS только если хотя бы один сценарий supported и нет
    # insufficient (недостаточные сценарии не дают PASS).
    uc_total = uc_supported + uc_partial + uc_insufficient
    if not use_cases:
        uc_status = "MISSING"
    elif uc_supported == 0:
        uc_status = "ERROR"
    elif uc_insufficient > 0:
        uc_status = "PARTIAL"
    else:
        uc_status = "PASS"
    stages.append(_stage(
        "use-case-research", "research.use_case_agent.validate_use_case",
        inputs={"use_cases": bool(use_cases)},
        outputs={"supported": uc_supported, "partial": uc_partial,
                 "insufficient": uc_insufficient},
        accepted=uc_supported, rejected=uc_partial + uc_insufficient,
        status=uc_status))

    # --- Stage: price classification (production detect_price) ---
    facts = [
        {"category": c.get("category", ""), "statement": c.get("statement", ""),
         "evidenceClass": c.get("evidenceClass", "fact"),
         "excerpt": c.get("quote", ""), "url": c.get("source_url", "")}
        for c in claims if isinstance(c, dict)
    ]
    price_classes = {}
    for f in facts:
        try:
            pc = detect_price(f.get("statement", ""), f)
            price_classes[pc] = price_classes.get(pc, 0) + 1
        except Exception:
            price_classes["error"] = price_classes.get("error", 0) + 1
    price_status = "PASS" if facts else "MISSING"
    stages.append(_stage(
        "price-classification", "scripts.price_classifier.detect_price",
        inputs={"facts": len(facts)},
        outputs={"classes": price_classes},
        accepted=len(facts), status=price_status))

    # --- Stage: approved dataset (не сохранён в kids-6-check-06) ---
    stages.append(_stage(
        "approved-dataset", "scripts.export-approved-dataset",
        inputs={"artifact": "auto-approved-dataset.json"},
        outputs={}, status="MISSING",
        notes=["approved dataset не сохранён в kids-6-check-06"]))

    # --- Stage: build-full-cards (требует approved dataset) ---
    stages.append(_stage(
        "build-full-cards", "scripts.build-full-cards",
        inputs={"depends_on": "approved-dataset"},
        outputs={}, status="NOT_REPLAYABLE",
        notes=["зависит от отсутствующего approved dataset"]))

    # --- NetworkBlocked self-check (многоуровневая защита) ---
    stages.append(_stage(
        "network-isolation",
        "NetworkBlocked (adapter + socket-block + counters)",
        inputs={"fetcher": "NetworkBlocked"},
        outputs={"network_calls": fetcher.network_calls},
        status="PASS" if fetcher.network_calls == 0 else "ERROR",
        notes=["adapter на fetch_page/direct/fallback + socket-level блок"]))


def main():
    root = find_artifacts_root()
    runs = load_run_dirs(root)
    # Сохранённые raw HTTP-ответы (для NetworkBlocked) — absent в kids-6.
    fetcher = install_network_block(NetworkBlocked(stored_responses={}))

    report = {
        "schema_version": CURRENT_SCHEMA_VERSION,
        "source_run": "kids-6-check-06",
        "artifacts_root": str(root),
        "commit_sha": None,
        "stages": [],
    }
    try:
        report["commit_sha"] = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
            cwd=str(Path(__file__).resolve().parents[2])).stdout.strip() or None
    except OSError:
        report["commit_sha"] = None

    # Прогон NetworkBlocked-самопроверки (многоуровневая защита):
    # 1) попытка сетевого вызова через production fetch_with_fallback;
    # 2) отрицательный тест — прямой socket-вызов должен блокироваться.
    before = fetcher.network_calls
    blocked_ok = False
    socket_blocked = False
    try:
        import research.gemini_pipeline as gp
        gp._fetch_with_fallback("https://blocked.example")
        blocked_ok = False  # не заблокировано — вернулось значение
    except Exception:
        blocked_ok = fetcher.network_calls > before
    # Отрицательный тест: прямой socket.socket(...) должен блокироваться.
    try:
        import socket as _sock
        _sock.socket(_sock.AF_INET, _sock.SOCK_STREAM)
        socket_blocked = False
    except ReplayNetworkError:
        socket_blocked = True
    except Exception:
        socket_blocked = False
    # Счётчик сетевых вызовов: isolated в реальных replay-стажах
    # (self-check выше — отдельная самопроверка).
    fetcher.network_calls = 0

    for slug, run_dir in runs:
        stages = []
        t0 = time.monotonic()
        replay_run(slug, run_dir, fetcher, stages)
        report["stages"].append({"slug": slug, "run_dir": str(run_dir),
                                 "stages": stages,
                                 "duration_s": round(time.monotonic() - t0, 3)})

    report["network_isolation_self_check"] = blocked_ok
    report["network_socket_blocked"] = socket_blocked
    report["network_calls_total"] = fetcher.network_calls
    # M-1: fingerprint без timing-метрик (duration_s) — детерминирован.
    report["input_sha256_run"] = sha256_obj(_fingerprint_stages(
        report["stages"]))

    out = Path(os.environ.get("MC_REPLAY_OUT", "/tmp/kids6-replay/replay-full.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    summary = []
    for item in report["stages"]:
        for st in item["stages"]:
            summary.append({"slug": item["slug"], "stage": st["stage_id"],
                            "status": st["status"],
                            "accepted": st["accepted"],
                            "rejected": st["rejected"]})
    print(json.dumps({
        "commit_sha": report["commit_sha"],
        "network_isolation_self_check": blocked_ok,
        "network_socket_blocked": socket_blocked,
        "network_calls_total": fetcher.network_calls,
        "input_sha256": report["input_sha256_run"][:16],
        "stages": summary,
    }, ensure_ascii=False, indent=2))
    print(f"\nREPORT: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

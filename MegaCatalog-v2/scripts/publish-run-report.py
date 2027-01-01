import datetime as dt, json, os, pathlib, re, shutil, subprocess, sys

# Модуль снимка датасета (побайтовая копия, SHA-256, проверка контракта) — из корня проекта.
_ROOT = str(pathlib.Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from scripts.dataset_snapshot import (  # noqa: E402
    DatasetSnapshotError, dataset_items, read_dataset_once, resolve_exports_dir,
    snapshot_metadata, write_snapshot_copy,
)

req_id = sys.argv[1] if len(sys.argv) > 1 else "manual"

# Multi-catalog: пути из env с дефолтами, защищающими текущий каталог.
MC_ROOT = pathlib.Path(os.environ.get("MC_ROOT", "/opt/megacatalog"))
MC_DATA = pathlib.Path(os.environ.get("MC_DATA", "/var/lib/megacatalog"))
MC_CATALOG = (os.environ.get("MC_CATALOG", "").strip() or "").strip()

# C.1 / PR-3: изоляция по MC_CATALOG. Пустая или пробельная MC_EXPORTS_DIR считается
# не заданной: при MC_CATALOG — /var/lib/megacatalog-<MC_CATALOG>/exports, иначе
# MC_ROOT/data/exports (тот же fallback, что в export-approved-dataset.mjs).
MC_EXPORTS_DIR = resolve_exports_dir(os.environ, MC_ROOT, MC_CATALOG)

# Рабочие каталоги снимка. MC_STATUS_WORK_DIR — только для изолированных тестов; по умолчанию /tmp.
_WORK = pathlib.Path(os.environ.get("MC_STATUS_WORK_DIR") or "/tmp")
out_root = _WORK / "mc-status-export"
if out_root.exists():
    shutil.rmtree(out_root)
# А namespace: для отдельного каталога всё идёт в latest/<catalog>/,
# чтобы не перезаписывать отчёт основного каталога в latest/.
run_dir = out_root / "latest" / (MC_CATALOG if MC_CATALOG else "")
raw_dir = run_dir / "raw"
raw_dir.mkdir(parents=True, exist_ok=True)

RAW_FILES = (
    "source-materials.json",
    "evidence-store-bundle.json",
    "semantic-assessments.json",
    "use-cases.json",
    "draft-report.json",
    "report.json",
    "dropped-claims.json",
    "discovery-files.json",
    "url-registry.json",
    "discovery-manifest.json",
)
MAX_BYTES = 2 * 1024 * 1024

def copy_latest_run(slug: str, runs_root: pathlib.Path, bucket: str):
    if not runs_root.exists():
        return
    cands = sorted(p for p in runs_root.iterdir() if p.is_dir())
    if not cands:
        return
    latest = cands[-1]
    dst = raw_dir / bucket / slug / latest.name
    dst.mkdir(parents=True, exist_ok=True)
    for fn in RAW_FILES:
        src = latest / fn
        if src.exists() and src.stat().st_size <= MAX_BYTES:
            shutil.copy2(src, dst / fn)

# PR-3: датасет читается один раз в буфер; проверка JSON и контракта (approved-dataset)
# без подмены на пустой объект; побайтовая копия с SHA-256 в exports/ снимка.
# Любая ошибка — код 7 до коммита: run-batch.sh переводит его в SNAPSHOT_FAILED (exit 5).
try:
    ds_bytes, ds_sha256, ds_obj = read_dataset_once(MC_EXPORTS_DIR / "auto-approved-dataset.json")
    _snap_copy = run_dir / "exports" / "auto-approved-dataset.json"
    # Внутри: запись, fsync, закрытие, перечитывание и сверка SHA-256 с буфером.
    write_snapshot_copy(ds_bytes, ds_sha256, _snap_copy)
except DatasetSnapshotError as _exc:
    print(f"SNAPSHOT_DATASET_INVALID: {_exc.reason}: {_exc.detail}", file=sys.stderr)
    sys.exit(7)
items = dataset_items(ds_obj)
approved_slugs = [x.get("slug") for x in items if isinstance(x, dict) and x.get("slug")]

approved_runs = []
res_root = MC_DATA / "research"
for sl in approved_slugs:
    gr = res_root / sl / "gemini-runs"
    if gr.exists():
        sub = sorted(p for p in gr.iterdir() if p.is_dir())
        if sub:
            approved_runs.append((sub[-1].stat().st_mtime, sl, gr))
for _, sl, gr in sorted(approved_runs, reverse=True)[:5]:
    copy_latest_run(sl, gr, "approved")

rej_root = MC_DATA / "rejected-runs"
rej_dirs = sorted(p for p in rej_root.iterdir() if p.is_dir()) if rej_root.exists() else []
rejected_report = []
if rej_dirs:
    last_rej = rej_dirs[-1]
    rp = last_rej / "report.json"
    if rp.exists():
        rejected_report = json.loads(rp.read_text(encoding="utf-8"))
        shutil.copy2(rp, run_dir / "rejected-report.json")
    for sub in sorted(p for p in last_rej.iterdir() if p.is_dir()):
        copy_latest_run(sub.name, sub / "gemini-runs", "rejected")

lt_p = MC_DATA / "discovery" / "legacy-targets.json"
lt = json.loads(lt_p.read_text(encoding="utf-8")) if lt_p.exists() else {}

# Лог прогона (run-<req_id>.log) — публикуем для диагностики.
run_log = MC_DATA / f"run-{req_id}.log"
if run_log.exists() and run_log.stat().st_size <= MAX_BYTES:
    shutil.copy2(run_log, run_dir / "run.log")

# Черновик предложений новых вкладок витрины (suggest_tabs.py) — публикуем
# как черновик, без автоматического переименования существующих вкладок.
sugg_p = MC_DATA / "tab-suggestions" / "tab-suggestions.json"
if sugg_p.exists() and sugg_p.stat().st_size <= MAX_BYTES:
    shutil.copy2(sugg_p, run_dir / "tab-suggestions.json")

# C.2: профиль — для непустого MC_CATALOG не подставляем дефолт "saas",
# а используем MC_CATALOG (или явный MC_PROFILE). Иначе kids-прогон откатывался
# к profile=saas и смешивался с основным каталогом.
MC_PROFILE_VAL = os.environ.get("MC_PROFILE", "").strip()
if not MC_PROFILE_VAL:
    MC_PROFILE_VAL = MC_CATALOG or "saas"

# C.3: перенос 5 полей из .last-deploy-status.json в status.json
_deploy_status = {}
_ds_status_p = MC_DATA / ".last-deploy-status.json"
if _ds_status_p.exists():
    try:
        _deploy_status = json.loads(_ds_status_p.read_text(encoding="utf-8"))
    except Exception:
        _deploy_status = {}

from scripts.schema_version import CURRENT_SCHEMA_VERSION
from research.publication_reporting import publication_summary

status = {
    "schema_version": CURRENT_SCHEMA_VERSION,  # AUD-09: run-manifest
    "request_id": req_id,
    "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "catalog": MC_CATALOG or "main",
    # PR-3: полный SHA-256 и размер побайтовой копии датасета в снимке (старые снимки без поля — допустимы).
    "dataset_snapshot": snapshot_metadata(len(ds_bytes), ds_sha256),
    "profile": MC_PROFILE_VAL,
    "vercel_deploy_status": _deploy_status.get("vercel_deploy_status"),
    "deployment_id": _deploy_status.get("deployment_id"),
    "deployment_url": _deploy_status.get("deployment_url"),
    "production_verified": _deploy_status.get("production_verified"),
    "deployment_error": _deploy_status.get("deployment_error"),
    **publication_summary(items),
    "last_rejected": rejected_report,
    "legacy_missing_count": len(lt.get("missing") or []),
    "legacy_attempted_count": len(lt.get("attempted") or []),
}
(run_dir / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

# MC_LIVE_CODE_SNAPSHOT
import hashlib as _hl
live_dst = run_dir / "live-code"
live_dst.mkdir(parents=True, exist_ok=True)
skip_dirs = {".git", ".venv", "node", "node_modules", "__pycache__", "data"}
skip_exts = {".pyc", ".bak", ".env", ".key", ".pem", ".log"}
allow_exts = {".py", ".mjs", ".ts", ".js", ".sh", ".json", ".html", ".css", ".md", ".txt", ".yml", ".yaml"}
src_root = MC_ROOT
manifest = []
for p in sorted(src_root.rglob("*")):
    if not p.is_file():
        continue
    rel = p.relative_to(src_root)
    if any(part in skip_dirs for part in rel.parts):
        continue
    name_l = p.name.lower()
    if p.suffix.lower() in skip_exts or name_l.startswith(".env") or any(w in name_l for w in ("secret", "token", "credential")):
        continue
    if p.suffix.lower() not in allow_exts or p.stat().st_size > 512 * 1024:
        continue
    out_f = live_dst / rel
    out_f.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, out_f)
    h = _hl.sha256(p.read_bytes()).hexdigest()[:16]
    manifest.append({"path": str(rel).replace("\\", "/"), "size": p.stat().st_size, "sha256": h})
(run_dir / "live-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

sync_proc = subprocess.run(
    [
        "rsync", "-anic",
        "--exclude", ".venv/",
        "--exclude", "node/",
        "--exclude", "node_modules/",
        "--exclude", "__pycache__/",
        "--exclude", "*.pyc",
        "--exclude", "*.bak",
        "--exclude", ".env",
        "--exclude", "*.env",
        "--exclude", "data/",
        "/opt/creator-directory-git/MegaCatalog-v2/",
        str(MC_ROOT) + "/",
    ],
    capture_output=True,
    text=True,
    check=False,
)
(run_dir / "sync-diff.txt").write_text((sync_proc.stdout or "") + (sync_proc.stderr or ""), encoding="utf-8")

# MC_FULL_RAW_AND_HTTP_EXPORT
import pathlib as _pl
import shutil as _sh
import os as _os
import json as _js
import re as _re

_mc_data = _pl.Path(_os.environ.get("MC_DATA") or "/var/lib/megacatalog")
_max_file_bytes = 15 * 1024 * 1024
_raw_manifest = {"copied": [], "skipped": [], "discovery_artifacts": [], "daily_http_index_audit": None}

for _sub in ("research", "rejected-runs"):
    _base = _mc_data / _sub
    if not _base.exists():
        continue
    _slug_dirs = set()
    for _gr in _base.rglob("gemini-runs"):
        if _gr.is_dir():
            _slug_dirs.add(_gr.parent)
    for _sd in sorted(_slug_dirs):
        _runs = sorted(p for p in (_sd / "gemini-runs").iterdir() if p.is_dir())
        if not _runs:
            continue
        _latest = _runs[-1]
        _bucket = "rejected" if _sub == "rejected-runs" else "approved"
        _dst = run_dir / "raw" / _bucket / _sd.name / _latest.name
        _dst.mkdir(parents=True, exist_ok=True)
        for _jf in sorted(_latest.glob("*.json")):
            if not _jf.is_file():
                continue
            _sz = _jf.stat().st_size
            _rel = str(_dst.relative_to(run_dir) / _jf.name).replace("\\", "/")
            if _sz > _max_file_bytes:
                _raw_manifest["skipped"].append({"path": _rel, "bytes": _sz, "reason": "exceeds_15mb"})
                continue
            _sh.copy2(_jf, _dst / _jf.name)
            _raw_manifest["copied"].append({"path": _rel, "bytes": _sz})
            if _jf.name in ("discovery-files.json", "url-registry.json", "discovery-manifest.json"):
                _raw_manifest["discovery_artifacts"].append({"slug": _sd.name, "run_id": _latest.name, "path": _rel})
        # Guarantee discovery-manifest robots & parsed sitemap references are tracked in raw-manifest.
        _dm_path = _latest / "discovery-manifest.json"
        if _dm_path.is_file():
            try:
                _dm = _js.loads(_dm_path.read_text(encoding="utf-8"))
                for _r_entry in (_dm.get("robots") or []):
                    _raw_manifest["discovery_artifacts"].append({
                        "slug": _sd.name, "run_id": _latest.name, "kind": "robots",
                        "url": _r_entry.get("url"), "status": _r_entry.get("status"),
                        "raw_http": _r_entry.get("raw_http"),
                    })
                for _s_entry in (_dm.get("sitemaps") or []):
                    if str(_s_entry.get("status") or "").startswith("parsed") or _s_entry.get("entries", 0) > 0:
                        _raw_manifest["discovery_artifacts"].append({
                            "slug": _sd.name, "run_id": _latest.name, "kind": "sitemap",
                            "url": _s_entry.get("url"), "status": _s_entry.get("status"),
                            "entries": _s_entry.get("entries", 0),
                            "raw_http": _s_entry.get("raw_http"),
                        })
            except (OSError, ValueError):
                pass

_http_env = _os.environ.get("MC_RAW_HTTP_DIR")
_http_src = _pl.Path(_http_env) if _http_env else None
if not _http_src or not _http_src.exists():
    _http_root = _mc_data / "raw-http"
    if _http_root.exists():
        _cands = sorted((p for p in _http_root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
        if _cands:
            _http_src = _cands[-1]

if _http_src and _http_src.exists():
    _http_dst = run_dir / "raw-http" / _http_src.name
    _http_dst.mkdir(parents=True, exist_ok=True)
    for _hf in sorted(_http_src.iterdir()):
        if not _hf.is_file():
            continue
        _sz = _hf.stat().st_size
        _rel = str(_http_dst.relative_to(run_dir) / _hf.name).replace("\\", "/")
        if _sz > _max_file_bytes:
            _raw_manifest["skipped"].append({"path": _rel, "bytes": _sz, "reason": "exceeds_15mb"})
            continue
        _sh.copy2(_hf, _http_dst / _hf.name)
        _raw_manifest["copied"].append({"path": _rel, "bytes": _sz})
    # Non-destructive audit of daily index.jsonl (historical lines never rewritten).
    _idx_path = _http_src / "index.jsonl"
    if _idx_path.is_file():
        _total = _full_sha = _has_rid = _has_run = _has_hdr = _has_lineage = 0
        for _ln in _idx_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not _ln.strip():
                continue
            try:
                _row = _js.loads(_ln)
            except ValueError:
                continue
            _total += 1
            if _re.fullmatch(r"[0-9a-f]{64}", str(_row.get("sha256") or "")):
                _full_sha += 1
            if _row.get("request_id"):
                _has_rid += 1
            if _row.get("run_id"):
                _has_run += 1
            if isinstance(_row.get("headers"), dict):
                _has_hdr += 1
            if "parent_request_id" in _row and _row.get("root_request_id"):
                _has_lineage = _has_lineage + 1
        _raw_manifest["daily_http_index_audit"] = {
            "file": str(_http_dst.relative_to(run_dir) / "index.jsonl").replace("\\", "/"),
            "total_lines": _total,
            "full_64_sha256": _full_sha,
            "has_request_id": _has_rid,
            "has_run_id": _has_run,
            "has_filtered_headers": _has_hdr,
            "has_request_lineage": _has_lineage,
            "compliant": _total > 0 and _full_sha == _total and _has_rid == _total and _has_run == _total and _has_hdr == _total and _has_lineage == _total,
        }

(run_dir / "raw-manifest.json").write_text(
    _js.dumps(_raw_manifest, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)

# PR-3 (безопасная публикация server-status).
# 1) Ожидаемое состояние удалённой ветки фиксируется через `git ls-remote` ДО клонирования.
# 2) Клонируется только существующая ветка. Сбой clone или отсутствие .git — выход с ошибкой;
#    git init / remote add НЕ выполняются (иначе push создал бы новую историю).
# 3) push только с --force-with-lease по ожидаемому SHA. Обычного --force нет, повтора с новым
#    SHA нет. Конфликт lease или любой сбой git — код 6 (run-batch.sh: PUBLISH_STATUS_FAILED).
PUBLISH_BRANCH = "server-status"
PUBLISH_REF = "refs/heads/" + PUBLISH_BRANCH
PUBLISH_REMOTE = "git@creator-directory-mega:kostruband-blip/creator-directory.git"
PUBLISH_GIT_FAILED_EXIT = 6


def _publish_fail(message, *, lease_conflict=False):
    tag = "PUBLISH_LEASE_CONFLICT" if lease_conflict else "PUBLISH_GIT_FAILED"
    print(f"{tag}: {message}", file=sys.stderr)
    sys.exit(PUBLISH_GIT_FAILED_EXIT)


def _git(args):
    """Один вызов git без check: вызывающий решает, что считать сбоем."""
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    except OSError as exc:
        _publish_fail(f"git не запускается ({type(exc).__name__})")


try:
    wt = _WORK / "mc-status-wt"
    if wt.exists():
        shutil.rmtree(wt)
    ls = _git(["ls-remote", PUBLISH_REMOTE, PUBLISH_REF])
    if ls.returncode != 0:
        _publish_fail(f"ls-remote rc={ls.returncode}")
    refs = [ln.split("\t") for ln in ls.stdout.splitlines() if ln.strip()]
    if len(refs) != 1 or len(refs[0]) != 2 or refs[0][1] != PUBLISH_REF \
            or not re.fullmatch(r"[0-9a-f]{40}", refs[0][0]):
        _publish_fail(f"удалённая {PUBLISH_BRANCH} не найдена или ответ неожиданный")
    expected_sha = refs[0][0]
    cl = _git(["clone", "--depth", "1", "--branch", PUBLISH_BRANCH, PUBLISH_REMOTE, str(wt)])
    if cl.returncode != 0:
        _publish_fail(f"clone rc={cl.returncode}; публикация остановлена без создания истории")
    if not (wt / ".git").exists():
        _publish_fail("после clone нет .git; публикация остановлена без создания истории")
    head = _git(["-C", str(wt), "rev-parse", "HEAD"])
    if head.returncode != 0 or head.stdout.strip() != expected_sha:
        _publish_fail("удалённая ветка изменилась между ls-remote и clone")

    # Для отдельного каталога удалим только его подпапку, оставляя отчёт
    # основного каталога (и других каталогов) в server-status нетронутым.
    # Для основного каталога (MC_CATALOG="") удаляем только свои файлы в
    # latest/ — иначе переpublish основного каталога стирает сырые данные и
    # отчёты параллельных каталогов (latest/<catalog>/), как случилось с
    # kids-products при redeploy saas.
    target = wt / "latest"
    if MC_CATALOG:
        target = target / MC_CATALOG
        if target.exists():
            shutil.rmtree(target)
    else:
        # Основной каталог: удаляем только свои файлы в latest/, сохраняя
        # подпапки других каталогов (latest/kids-products/ и т.д.).
        latest_dir = wt / "latest"
        if latest_dir.exists():
            main_entries = {
                "status.json", "run.log", "rejected-report.json", "sync-diff.txt",
                "live-code", "live-manifest.json", "raw", "tab-suggestions.json", "exports",
            }
            for entry in latest_dir.iterdir():
                if entry.name in main_entries:
                    if entry.is_dir():
                        shutil.rmtree(entry)
                    else:
                        entry.unlink()
    shutil.copytree(run_dir, target, dirs_exist_ok=True)
    for cfg_args in (["config", "user.name", "oracle-megacatalog"],
                     ["config", "user.email", "oracle-megacatalog@local"],
                     ["add", "-A"]):
        r = _git(["-C", str(wt), *cfg_args])
        if r.returncode != 0:
            _publish_fail(f"git {cfg_args[0]} rc={r.returncode}")
    diff = _git(["-C", str(wt), "diff", "--cached", "--quiet"])
    if diff.returncode not in (0, 1):
        _publish_fail(f"git diff rc={diff.returncode}")
    if diff.returncode == 1:
        label = ("[" + MC_CATALOG + "] ") if MC_CATALOG else ""
        r = _git(["-C", str(wt), "commit", "-m", "report: " + label + req_id + " (" + status["updated_at"] + ")"])
        if r.returncode != 0:
            _publish_fail(f"git commit rc={r.returncode}")
        # Lease по ожидаемому SHA: если удалённая ветка сдвинулась, push отклоняется.
        # Никакого обычного --force и никакого повтора с новым SHA.
        p = _git(["-C", str(wt), "push", f"--force-with-lease={PUBLISH_REF}:{expected_sha}",
                  "origin", PUBLISH_BRANCH])
        if p.returncode != 0:
            stderr = p.stderr or ""
            _publish_fail(f"push rc={p.returncode}: {stderr.strip()[-300:]}",
                          lease_conflict="stale info" in stderr)
    print("REPORT_PUBLISHED:", req_id, "catalog:", MC_CATALOG or "main")
except OSError as _exc:
    # Сбой файловых операций на этапе публикации (копия в worktree): статусы не менялись.
    _publish_fail(f"файловая операция: {type(_exc).__name__}")

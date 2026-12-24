import datetime as dt, json, os, pathlib, shutil, subprocess, sys

req_id = sys.argv[1] if len(sys.argv) > 1 else "manual"

# Multi-catalog: пути из env с дефолтами, защищающими текущий каталог.
MC_ROOT = pathlib.Path(os.environ.get("MC_ROOT", "/opt/megacatalog"))
MC_DATA = pathlib.Path(os.environ.get("MC_DATA", "/var/lib/megacatalog"))
MC_EXPORTS_DIR = pathlib.Path(os.environ.get("MC_EXPORTS_DIR", str(MC_ROOT / "data" / "exports")))
MC_CATALOG = (os.environ.get("MC_CATALOG", "").strip() or "").strip()

out_root = pathlib.Path("/tmp/mc-status-export")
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

ds_p = MC_EXPORTS_DIR / "auto-approved-dataset.json"
ds = json.loads(ds_p.read_text(encoding="utf-8")) if ds_p.exists() else {}
items = ds if isinstance(ds, list) else (ds.get("items") or [])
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

status = {
    "request_id": req_id,
    "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "catalog": MC_CATALOG or "main",
    "profile": os.environ.get("MC_PROFILE", "saas"),
    "approved_count": len(approved_slugs),
    "approved_slugs": approved_slugs,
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

wt = pathlib.Path("/tmp/mc-status-wt")
if wt.exists():
    shutil.rmtree(wt)
subprocess.run(
    ["git", "clone", "--depth", "1", "--branch", "server-status",
     "git@creator-directory-mega:kostruband-blip/creator-directory.git", str(wt)],
    check=False,
)
if not (wt / ".git").exists():
    wt.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(wt), "init", "-b", "server-status"], check=True)
    subprocess.run(["git", "-C", str(wt), "remote", "add", "origin",
                    "git@creator-directory-mega:kostruband-blip/creator-directory.git"], check=True)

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
            "live-code", "live-manifest.json", "raw", "tab-suggestions.json",
        }
        for entry in latest_dir.iterdir():
            if entry.name in main_entries:
                if entry.is_dir():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
shutil.copytree(run_dir, target)
subprocess.run(["git", "-C", str(wt), "config", "user.name", "oracle-megacatalog"], check=True)
subprocess.run(["git", "-C", str(wt), "config", "user.email", "oracle-megacatalog@local"], check=True)
subprocess.run(["git", "-C", str(wt), "add", "-A"], check=True)
diff = subprocess.run(["git", "-C", str(wt), "diff", "--cached", "--quiet"])
if diff.returncode != 0:
    label = ("[" + MC_CATALOG + "] ") if MC_CATALOG else ""
    subprocess.run(["git", "-C", str(wt), "commit", "-m", "report: " + label + req_id + " (" + status["updated_at"] + ")"], check=True)
    subprocess.run(["git", "-C", str(wt), "push", "--force", "origin", "server-status"], check=True)
print("REPORT_PUBLISHED:", req_id, "catalog:", MC_CATALOG or "main")

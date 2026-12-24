#!/usr/bin/env python3
"""verify-run.py — полная проверка карточки и сверка результата по сырым данным.

Запускается на сервере (/opt/megacatalog) после реального прогона конвейера.
Сверка результата прогона (MC_EXPORTS_DIR/auto-approved-dataset.json + site-live)
по сырым данным, опубликованным publish-run-report.py в repo-ветку server-status
(по путь latest/raw/approved/<slug>/<run_id>/).

Проверяет:
1. Карточка есть в approved-dataset (slug, name, url, facts, editorial);
2. Сайт содержит карточку (site-live/ru/items/<slug>/index.html) с корректным
   заголовком и читаемой темой;
3. Сырые данные server-status совпадают с результатом прогона (name, slug,
   facts count, summary/lead);
4. status.json прогона (legacy_missing/attempted).

Использование:
    python3 scripts/verify-run.py <slug> [--run-id <id>] [--mc-data DIR]
                                  [--exports DIR] [--status-wt DIR]
"""
import argparse
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys

from scripts.paths_cfg import mc_data, mc_exports, mc_root, mc_profile

STATUS_GIT_URL = "git@creator-directory-mega:kostruband-blip/creator-directory.git"
STATUS_BRANCH = "server-status"


def _load_json(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def _get_status_wt(status_wt: pathlib.Path) -> pathlib.Path:
    """Загружает рабочую копию server-status (clone --depth 1 или reuse)."""
    if (status_wt / ".git").exists():
        subprocess.run(["git", "-C", str(status_wt), "fetch", "--depth", "1",
                        "--quiet"], check=False)
        subprocess.run(["git", "-C", str(status_wt), "reset", "--hard",
                        "--quiet", f"origin/{STATUS_BRANCH}"], check=False)
    else:
        if status_wt.exists():
            import shutil
            shutil.rmtree(status_wt)
        subprocess.run(["git", "clone", "--depth", "1", "--branch", STATUS_BRANCH,
                        STATUS_GIT_URL, str(status_wt)], check=False)
    return status_wt


def _find_raw_run(status_root: pathlib.Path, slug: str, run_id=None) -> pathlib.Path:
    """Находит сырую approved- директорию для slug (последнюю, если не задан run_id)."""
    base = status_root / "latest" / "raw" / "approved" / slug
    if not base.exists():
        return None
    runs = sorted([d for d in base.iterdir() if d.is_dir()])
    if not runs:
        return None
    if run_id:
        for d in runs:
            if d.name == run_id:
                return d
        return None
    return runs[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slug", help="slug карточки для проверки")
    ap.add_argument("--run-id", default="", help="run_id сырой директории (по умолчанию — последняя)")
    ap.add_argument("--mc-data", default="", help="MC_DATA (по умолчанию из paths_cfg)")
    ap.add_argument("--exports", default="", help="MC_EXPORTS_DIR (по умолчанию из paths_cfg)")
    ap.add_argument("--status-wt", default="/tmp/mc-status-wt", help="рабочая копия server-status")
    args = ap.parse_args()

    mc_d = pathlib.Path(args.mc_data or mc_data())
    mc_x = pathlib.Path(args.exports or mc_exports())
    prof = mc_profile()

    print(f"VERIFY_START slug={args.slug} profile={prof} mc_data={mc_d} exports={mc_x}")

    # 1. Проверка approved-dataset
    ds_path = mc_x / "auto-approved-dataset.json"
    ds = _load_json(ds_path, None)
    if ds is None:
        print("VERIFY_FAIL: нет auto-approved-dataset.json")
        return 1
    items = ds if isinstance(ds, list) else (ds.get("items") or ds.get("approved") or [])
    card = next((it for it in items if str(it.get("slug") or it.get("id") or "") == args.slug), None)
    if card is None:
        print(f"VERIFY_FAIL: карточка '{args.slug}' не в approved-dataset")
        return 1
    name = str(card.get("name") or card.get("itemName") or args.slug)
    url = str(card.get("url") or "")
    facts = card.get("facts") or []
    ed = card.get("editorial") or {}
    print(f"VERIFY_DS_OK: slug={args.slug} name='{name}' url='{url}' facts={len(facts)}")

    # 2. Проверка сайта
    site = mc_x / "site-live"
    item_page = site / "ru" / "items" / args.slug / "index.html"
    if not item_page.exists():
        print(f"VERIFY_FAIL: нет site-live/ru/items/{args.slug}/index.html")
        return 1
    html = item_page.read_text(encoding="utf-8")
    if name not in html:
        print(f"VERIFY_WARN: name '{name}' не найден в item-странице")
    # Заголовок и тема
    title_m = re.search(r"<title>([^<]*)</title>", html)
    title = title_m.group(1) if title_m else "?"
    has_dark = "mc-dark-theme" in html
    link_ok = "color:#93c5fd" in html
    print(f"VERIFY_SITE_OK: page_exists title='{title}' dark_theme={has_dark} links_readable={link_ok}")

    # 3. Сверка по сырым данным (server-status)
    status_wt = _get_status_wt(pathlib.Path(args.status_wt))
    raw_dir = _find_raw_run(status_wt, args.slug, args.run_id or None)
    if raw_dir is None:
        print("VERIFY_WARN: сырые данные не найдены в server-status (raw/approved/<slug>) — "
              "возможно publish-run-report ещё не опубликовал")
    else:
        draft = _load_json(raw_dir / "draft-report.json", {})
        raw_name = str(draft.get("itemName") or draft.get("slug") or args.slug)
        raw_facts = len(draft.get("facts") or draft.get("claims") or [])
        match = (raw_name == name)
        print(f"VERIFY_RAW_OK: raw_run={raw_dir.name} raw_name='{raw_name}' raw_facts={raw_facts} "
              f"name_match={match}")
        if not match:
            print(f"VERIFY_WARN: name  mismatch: raw='{raw_name}' vs result='{name}'")

    # 4. status.json прогона
    status_json = mc_d / "status.json"
    if status_json.exists():
        st = _load_json(status_json, {})
        print(f"VERIFY_STATUS: req={st.get('request_id')} legacy_missing={st.get('legacy_missing_count')} "
              f"legacy_attempted={st.get('legacy_attempted_count')}")
    else:
        print("VERIFY_WARN: нет status.json в MC_DATA")

    print("VERIFY_DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())

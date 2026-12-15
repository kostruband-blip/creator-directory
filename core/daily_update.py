#!/usr/bin/env python3
"""Daily catalog update with automatic publishing (workflow .github/workflows/daily_update.yml).

One catalog per day, in turn (Kyiv date):
  creators  CreatorDirectory (root tools.json)        auto_update_directory.py
  tales     TaleNook tales (kids-directory/tales.json)  core/replenish.py talenook
  classes   TaleNook online classes (classes.json)    core/replenish.py classes
WedWonders is not in the rotation (the owner keeps it as it is; core/replenish.py wedwonders still works by hand).

    python3 core/daily_update.py run [--catalog auto|creators|tales|classes] [--count N] [--today YYYY-MM-DD] [--dry-run]
    python3 core/daily_update.py notify --file report.txt     # send a text file to Telegram (TELEGRAM_* secrets)

"run" finds and adds the entries (every link opened, name on the page, duplicates, RU / BY and .ru / .by / .su
rejected - the same checks as the weekly pull requests), then runs the publishing checks below. Only when every check
passes does it print ready=1 (GITHUB_OUTPUT); the workflow then commits to main and deploys. When a check fails, the
changes are thrown away (git checkout / clean of the catalog files) and the report says why - nothing is published.

Publishing checks: the catalog validator, a second build gives the same pages, only the catalog's own files changed,
no published page disappears (and url_guard after the commit), the old addresses of the merged catalogs still land on real pages, the
core build tests of that catalog.

Before those checks the Research Engine (core/quality/research.py, docs/human-enrichment/RESEARCH_ENGINE.md) reads
the official pages of the new cards into quality/evidence/<catalog>/ - observe mode: reported, it does not decide
publication yet; "enabled": false in core/quality.json switches it off.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
ROTATION = ["creators", "tales", "classes"]
KYIV = datetime.timezone(datetime.timedelta(hours=2))  # the date only decides the turn; DST does not matter at 10:00

CATALOGS = {
    "creators": {
        "brand": "CreatorDirectory", "site": "https://creator-directory-chi.vercel.app",
        "data": "tools.json", "key": "tools", "page": "/tools/{id}/", "count": 6,
        "cmd": [PY, "auto_update_directory.py", "--count", "{count}", "--category", "any", "--no-notify", "--no-outreach"],
        # files the update may touch (everything else changing = something is wrong)
        "paths": ("tools.json", "index.html", "sitemap.xml", "robots.txt", "tools/", "best/", "stacks/",
                  "youtube-monetization-rules/", "assets/app.js", "ads.txt", "quality/evidence/creators/"),
        "checks": [(".", [PY, "validate_tools.py"]), (".", [PY, "build_site.py"]), (".", [PY, "core/test_root_site.py"])],
    },
    "tales": {
        "brand": "TaleNook (сказки)", "site": "https://talenook.vercel.app",
        "data": "kids-directory/tales.json", "key": "tales", "page": "/t/{id}/", "count": 5,
        "cmd": [PY, "core/replenish.py", "talenook", "--count", "{count}", "--today", "{today}"],
        "paths": ("kids-directory/", "quality/evidence/tales/"),
        "checks": [("kids-directory", [PY, "validate_tales.py"]), ("kids-directory", [PY, "build_site.py"]),
                   (".", [PY, "core/test_core.py"])],
    },
    "classes": {
        "brand": "TaleNook (онлайн-занятия)", "site": "https://talenook.vercel.app",
        "data": "kids-directory/classes.json", "key": "classes", "page": "/classes/{id}/", "count": 5,
        "cmd": [PY, "core/replenish.py", "classes", "--count", "{count}", "--today", "{today}"],
        "paths": ("kids-directory/", "quality/evidence/classes/"),
        "checks": [("kids-directory", [PY, "validate_tales.py"]), ("kids-directory", [PY, "build_site.py"]),
                   (".", [PY, "core/test_core.py"])],
    },
}
_PIPELINE = []


def pipeline():
    """core/quality/pipeline.py (stage 10): the run mode decides which quality stages run. Loaded by path: it imports
    only the standard library at the top, so this script stays independent of the package layout."""
    if not _PIPELINE:
        import importlib.util
        spec = importlib.util.spec_from_file_location("quality_pipeline", os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "quality", "pipeline.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PIPELINE.append(mod)
    return _PIPELINE[0]


def stage_on(cfg, stage):
    return pipeline().stage_on(cfg, stage)


# Research Engine (docs/human-enrichment, stage 3): evidence records of the new cards. core/quality.json
# "enabled": false switches it off; mode "observe" = reported only, publication is decided as before.
QUALITY = os.path.join("core", "quality.json")
FIELD_RU = {"pricing.type": "цена", "ages": "возраст", "langs": "языки", "ads": "реклама", "offline": "офлайн",
            "type": "тип", "platforms": "платформы", "subject": "предмет", "learning_lang": "язык занятий",
            "name": "название", "url": "ссылка", "purpose": "назначение"}
# url_guard compares commits: the workflow runs it again after the local commit, before the push
COMMON_CHECKS = [(".", [PY, "core/test_moved_sites.py"])]


def log(msg):
    print(msg, flush=True)


def pick(today, override=""):
    """Today's catalog: the override, or the rotation by the Kyiv date (every catalog every third day)."""
    if override and override != "auto":
        if override not in CATALOGS:
            raise SystemExit("unknown catalog %s (known: %s)" % (override, ", ".join(CATALOGS)))
        return override
    return ROTATION[datetime.date.fromisoformat(today).toordinal() % len(ROTATION)]


def items(cat, repo=REPO):
    with open(os.path.join(repo, CATALOGS[cat]["data"]), encoding="utf-8") as f:
        return json.load(f)[CATALOGS[cat]["key"]]


def sh(cmd, cwd, repo=REPO, cat="creators"):
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_OUTPUT"}  # the outputs of this run are ours
    if cat != "creators":
        # SITE_URL (set by the workflow) is CreatorDirectory's address and core/site.py lets it override site.json:
        # a TaleNook build with it would get CreatorDirectory canonical links. Other catalogs use their site.json.
        env.pop("SITE_URL", None)
    r = subprocess.run(cmd, cwd=os.path.join(repo, cwd), capture_output=True, text=True, env=env)
    return r.returncode, (r.stdout + r.stderr)


def changed_files(repo=REPO):
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=repo, capture_output=True,
                         text=True, check=True).stdout
    return [line[3:].split(" -> ")[-1].strip('"') for line in out.splitlines() if line.strip()]


def discard(cat, repo=REPO):
    """Throw the update away: the catalog's files back to the last commit, new files removed."""
    paths = [p.rstrip("/") for p in CATALOGS[cat]["paths"]]
    # only paths git knows: one unknown path (e.g. a brand-new quality/evidence/<catalog>/) makes checkout do nothing
    tracked = [p for p in paths if subprocess.run(["git", "ls-files", "--error-unmatch", p], cwd=repo,
                                                  capture_output=True).returncode == 0]
    if tracked:
        subprocess.run(["git", "checkout", "--"] + tracked, cwd=repo, capture_output=True)
    subprocess.run(["git", "clean", "-fdq", "--"] + paths, cwd=repo, capture_output=True)


def publish_checks(cat, repo=REPO):
    """[] when the update may go live, else the problems (the first lines of each failing check)."""
    c = CATALOGS[cat]
    problems = []
    stray = [f for f in changed_files(repo) if not f.startswith(c["paths"]) and "__pycache__" not in f]
    if stray:
        problems.append("changed files outside the catalog: %s" % ", ".join(stray[:8]))
    gone = subprocess.run(["git", "diff", "--name-only", "--no-renames", "--diff-filter=D", "HEAD"], cwd=repo,
                          capture_output=True, text=True).stdout.split()
    if gone:  # adding entries never removes a published page
        problems.append("published pages would disappear: %s" % ", ".join(gone[:8]))
    for cwd, cmd in c["checks"] + COMMON_CHECKS:
        code, out = sh(cmd, cwd, repo, cat)
        if code:
            problems.append("%s failed: %s" % (" ".join(os.path.basename(x) for x in cmd[1:]), failure(out)))
    before = changed_files(repo)
    for cwd, cmd in c["checks"]:  # a second build must not change anything (the committed pages are final)
        if "build_site.py" in cmd:
            sh(cmd, cwd, repo, cat)
    if changed_files(repo) != before:
        problems.append("a second build changed the pages again")
    return problems


def failure(out):
    """The useful part of a failed check: the last error line (a traceback's message) rather than the stack."""
    lines = [l.strip() for l in out.strip().splitlines() if l.strip()]
    for l in reversed(lines):
        if "Error" in l or l.startswith(("FAIL", "ERROR")):
            return l[:280]
    return (lines[-1] if lines else "no output")[:280]


def research(cat, ids, repo=REPO):
    """Evidence records for new cards (core/quality/research.py) -> Russian report lines. Never blocks publishing:
    any failure becomes a line of the report."""
    try:
        with open(os.path.join(repo, QUALITY), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return []
    if not stage_on(cfg, "research") or not ids:
        return []
    code, out = sh([PY, os.path.join("core", "quality", "research.py"), "run", "--catalog", cat, "--ids",
                    ",".join(ids)], ".", repo, cat)
    log(out[-4000:])
    m = re.search(r"^RESEARCH_SUMMARY (.+)$", out, re.M)
    try:
        s = json.loads(m.group(1)) if m and not code else None
    except ValueError:
        s = None
    if not s:
        return ["Проверка источников не сработала (на публикацию не влияет): %s" % failure(out)]
    return research_lines(s, cfg.get("mode", "observe"))


ENRICH_WHY = [("is not in the cited facts", "число не из фактов"), ("promise / superlative", "обещание или «лучший»"),
              ("cites no fact", "пункт без факта"), ("not a supported fact", "ссылка на неподтверждённый факт"),
              ("trial is not a free plan", "пробный период выдан за бесплатный план"),
              ("no free-plan", "«бесплатно» без подтверждения"), ("numbers differ", "перевод меняет числа"),
              ("names another product", "упомянут другой продукт"), ("age", "возраст без подтверждения"),
              ("letters", "буквы другого языка"), ("not written in", "перевод не на том языке"),
              ("length differs", "перевод добавляет или теряет смысл"), ("not a card", "ответ модели — не карточка"),
              ("no usable answer", "модель не дала ответа")]


def enrich(cat, ids, repo=REPO):
    """Stage 4: texts from the evidence for the new (and still waiting) researched cards -> report lines. Like
    research(), it never blocks publishing, and nothing of it reaches the sites yet."""
    try:
        with open(os.path.join(repo, QUALITY), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return []
    if not stage_on(cfg, "enrichment"):
        return []
    code, out = sh([PY, os.path.join("core", "quality", "enrich.py"), "run", "--catalog", cat, "--ids", ",".join(ids),
                    "--pending"], ".", repo, cat)
    log(out[-4000:])
    m = re.search(r"^ENRICH_SUMMARY (.+)$", out, re.M)
    try:
        s = json.loads(m.group(1)) if m and not code else None
    except ValueError:
        s = None
    if not s:
        return ["Тексты по фактам не сработали (на публикацию не влияет): %s" % failure(out)]
    return enrich_lines(s)


def enrich_lines(s):
    st = s.get("statuses", {})
    waiting = [x for x in s.get("skipped", []) if "unavailable" in x.get("why", "") or "budget" in x.get("why", "")
               or "limit" in x.get("why", "")]
    if s.get("disabled") or not (s.get("items") or waiting):
        return []
    head = "✍️ Тексты по фактам (EN/RU/UK, на сайт пока не выводятся): готово %d" % st.get("enriched", 0)
    if st.get("enrichment_review"):
        head += ", на проверку человеком — %d" % st["enrichment_review"]
    if st.get("enrichment_failed"):
        head += ", не получилось — %d" % st["enrichment_failed"]
    if waiting:
        paused = any("unavailable" in x.get("why", "") for x in waiting)
        head += ", ждут следующего запуска — %d%s" % (len(waiting), " (Gemini на паузе)" if paused else "")
    lines = [head + "."]
    for it in s.get("items", []):
        if it.get("status") == "enriched" or len(lines) > 3:
            continue
        why = []
        for p in it.get("problems", []):
            ru = next((r for k, r in ENRICH_WHY if k in p), "не прошёл проверку")
            if ru not in why:
                why.append(ru)
        lines.append("  – %s: %s" % (it.get("name") or it.get("id"), ", ".join(why[:3]) or "не прошёл проверку"))
    return lines


FACTCHECK_KIND = {"unsupported": "утверждение без подтверждения", "contradicted": "противоречит источнику",
                  "wrong_free": "неверно про бесплатный тариф", "number": "число не из источника",
                  "age": "возраст без подтверждения издателя", "safety": "заявление о безопасности",
                  "translation": "перевод добавляет или меняет факт", "card_field": "карточка расходится с источниками",
                  "outdated": "источник устарел", "education": "обещание результата обучения",
                  "licence": "лицензия не подтверждена", "comparison": "сравнение с другими продуктами",
                  "not_checked": "проверяющая модель не ответила"}


def factcheck(cat, ids, repo=REPO):
    """Stage 5: the independent fact check of the new (and still waiting) enriched texts -> report lines. Like
    research() and enrich(), it never blocks publishing yet."""
    try:
        with open(os.path.join(repo, QUALITY), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return []
    if not stage_on(cfg, "fact_check"):
        return []
    code, out = sh([PY, os.path.join("core", "quality", "factcheck.py"), "run", "--catalog", cat, "--ids",
                    ",".join(ids), "--pending"], ".", repo, cat)
    log(out[-4000:])
    m = re.search(r"^FACTCHECK_SUMMARY (.+)$", out, re.M)
    try:
        s = json.loads(m.group(1)) if m and not code else None
    except ValueError:
        s = None
    if not s:
        return ["Проверка фактов не сработала (на публикацию не влияет): %s" % failure(out)]
    return factcheck_lines(s)


def factcheck_lines(s):
    st = s.get("statuses", {})
    waiting = [x for x in s.get("skipped", []) if any(w in x.get("why", "") for w in ("unavailable", "budget", "limit"))]
    if s.get("disabled") or not (s.get("items") or waiting):
        return []
    head = "🧪 Проверка фактов (независимая, режим наблюдения): проверено %d — без замечаний %d" % (
        len(s.get("items", [])), st.get("fact_check_passed", 0))
    for key, label in (("fact_check_warning", "с замечаниями"), ("fact_check_human_review", "решает человек"),
                       ("fact_check_failed", "не прошли")):
        if st.get(key):
            head += ", %s — %d" % (label, st[key])
    if waiting:
        head += ", ждут следующего запуска — %d%s" % (len(waiting), " (Gemini на паузе)" if any(
            "unavailable" in x.get("why", "") for x in waiting) else "")
    lines = [head + "."]
    for it in s.get("items", []):
        if it.get("status") not in ("fact_check_failed", "fact_check_human_review") or len(lines) > 3:
            continue
        kinds = it.get("kinds") or it.get("human") or []
        lines.append("  – %s: %s" % (it.get("name") or it.get("id"), ", ".join(
            FACTCHECK_KIND.get(k, k) for k in kinds[:3]) or "нужно решение человека"))
    return lines


SEO_KIND = {"near_duplicate": "почти копия другой карточки", "similar": "похожа на другую карточку",
            "template": "шаблонные фразы, как на других карточках", "thin_content": "почти нет содержания",
            "few_facts": "мало конкретных фактов", "superlative": "превосходные степени без подтверждения",
            "fake_experience": "выдуманный личный опыт", "fact_check_failed": "не прошла проверку фактов",
            "fact_check_human_review": "проверка фактов ждёт человека", "noindex": "страница закрыта от поиска",
            "canonical": "неверный canonical", "schema": "ошибка в структурированных данных",
            "fake_rating": "рейтинг в разметке без данных", "title": "нет заголовка страницы", "h1": "нет заголовка H1",
            "wrong_script": "чужой алфавит в переводе", "numbers_differ": "числа в переводе другие",
            "language_missing": "нет перевода", "translation_fact": "перевод добавляет или меняет факт",
            "ai_human": "редактор просит решение человека"}


def seo_review(cat, ids, repo=REPO):
    """Stage 6: the SEO & editorial review of the new (and still waiting) enriched texts and their built pages ->
    report lines. Runs after the publishing checks (the pages exist then); never blocks publishing yet."""
    try:
        with open(os.path.join(repo, QUALITY), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return []
    if not stage_on(cfg, "seo_review"):
        return []
    code, out = sh([PY, os.path.join("core", "quality", "seo.py"), "run", "--catalog", cat, "--ids", ",".join(ids),
                    "--pending"], ".", repo, cat)
    log(out[-4000:])
    m = re.search(r"^SEO_SUMMARY (.+)$", out, re.M)
    try:
        s = json.loads(m.group(1)) if m and not code else None
    except ValueError:
        s = None
    if not s:
        return ["SEO-проверка не сработала (на публикацию не влияет): %s" % failure(out)]
    return seo_lines(s)


def seo_lines(s):
    st = s.get("statuses", {})
    if s.get("disabled") or not s.get("items"):
        return []
    head = "🔍 SEO и редактура (режим наблюдения): проверено %d — без замечаний %d" % (
        len(s["items"]), st.get("seo_passed", 0))
    for key, label in (("seo_warning", "с замечаниями"), ("seo_human_review", "решает человек"),
                       ("seo_failed", "не прошли")):
        if st.get(key):
            head += ", %s — %d" % (label, st[key])
    lines = [head + "."]
    for it in s["items"]:
        if it.get("status") not in ("seo_failed", "seo_human_review") or len(lines) > 3:
            continue
        lines.append("  – %s: %s" % (it.get("name") or it.get("id"), ", ".join(
            SEO_KIND.get(k, k) for k in (it.get("kinds") or [])[:3]) or "нужно решение человека"))
    return lines


QC_LABELS = (("APPROVE", "одобрено"), ("APPROVE_WITH_WARNINGS", "одобрено с замечаниями"), ("REVISE", "на доработку"),
             ("REJECT", "отклонено"), ("HUMAN_REVIEW_REQUIRED", "решает человек"),
             ("INSUFFICIENT_DATA", "мало данных"))


def quality_decision(cat, ids, problems, repo=REPO):
    """Stage 7: one Quality Controller decision per new (and changed) card, with the publishing checks' problems ->
    report lines. Observe mode: the decision is stored and reported, publishing is not stopped by it yet."""
    try:
        with open(os.path.join(repo, QUALITY), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return []
    if not stage_on(cfg, "quality_gate"):
        return []
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(list(problems or []), f, ensure_ascii=False)
    try:
        code, out = sh([PY, os.path.join("core", "quality", "controller.py"), "run", "--catalog", cat, "--ids",
                        ",".join(ids), "--pending", "--checks", path], ".", repo, cat)
    finally:
        os.remove(path)
    log(out[-4000:])
    m = re.search(r"^QC_SUMMARY (.+)$", out, re.M)
    try:
        s = json.loads(m.group(1)) if m and not code else None
    except ValueError:
        s = None
    if not s:
        return ["Контроль качества не сработал (на публикацию не влияет): %s" % failure(out)]
    return quality_lines(s)


def pipeline_note(repo=REPO):
    try:
        with open(os.path.join(repo, QUALITY), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return []
    if not cfg.get("enabled"):
        return []
    P = pipeline()
    mode, warnings = P.mode_of(cfg)
    if mode == P.DEFAULT_MODE and not warnings:
        return []
    lines = ["⚙️ Режим проверки качества: %s." % P.MODE_RU.get(mode, mode)]
    if warnings:
        lines.append("  – настройка не принята, включён безопасный пробный режим (сайты не меняются): %s"
                     % warnings[0][:200])
    return lines


def quality_gate(cat, ids, repo=REPO):
    """Stage 10, PUBLISH_READY: only when the owner allowed production (pipeline.mode PRODUCTION_APPROVED with
    every condition, see core/quality/pipeline.py) - a new card that is not publish-ready stops the update
    (15.12: "не публиковать"; the reasons go to the report). Otherwise [] and nothing is asked."""
    try:
        with open(os.path.join(repo, QUALITY), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return []
    if not ids or not pipeline().enforcing(cfg):
        return []
    code, out = sh([PY, os.path.join(os.path.dirname(os.path.abspath(__file__)), "quality", "pipeline.py"), "--root",
                    repo, "ready", "--catalog", cat,
                    "--ids", ",".join(ids)], ".", repo, cat)
    m = re.search(r"^READY_SUMMARY (.+)$", out, re.M)
    try:
        s = json.loads(m.group(1)) if m and not code else None
    except ValueError:
        s = None
    if not s:  # the gate cannot answer: in production nothing unchecked goes out
        return ["quality gate did not answer: %s" % failure(out)]
    return ["quality gate: %s — %s (%s)" % (it.get("name") or it["id"], it.get("decision") or "no decision",
                                            ", ".join(Q_KIND.get(k, k) for k in (it.get("reasons") or [])[:3]))
            for it in s.get("items", []) if not it.get("may_publish")]


def review_queue(repo=REPO):
    """Stage 8: how many cards wait for a person (the queue pull request is refreshed by the workflow after the
    push) -> report lines. Nothing is decided here."""
    try:
        with open(os.path.join(repo, QUALITY), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return []
    hr = cfg.get("human_review") or {}
    if not stage_on(cfg, "human_review"):
        return []
    code, out = sh([PY, os.path.join("core", "quality", "review.py"), "queue", "--json"], ".", repo, "creators")
    m = re.search(r"^HR_SUMMARY (.+)$", out, re.M)
    try:
        s = json.loads(m.group(1)) if m and not code else None
    except ValueError:
        s = None
    if not s:
        return ["Очередь ручной проверки не посчиталась: %s" % failure(out)]
    return review_lines(s, os.environ.get("GITHUB_REPOSITORY") or "kostruband-blip/creator-directory",
                        hr.get("branch") or "quality/review-queue")


def review_lines(s, repo_name, branch):
    if s.get("disabled") or not (s.get("open") or s.get("deferred")):
        return []
    line = "🧑‍⚖️ Ждут решения человека: %d" % s.get("open", 0)
    if s.get("deferred"):
        line += " (и отложено: %d)" % s["deferred"]
    return [line + ". Очередь: https://github.com/%s/pulls?q=is%%3Apr+is%%3Aopen+head%%3A%s" % (repo_name, branch)]


def quality_lines(s):
    if s.get("disabled") or not s.get("items"):
        return []
    d = s.get("decisions", {})
    parts = ["%s — %d" % (label, d[k]) for k, label in QC_LABELS if d.get(k)]
    lines = ["🧭 Решение контроля качества (%s): %s." % (
        "действует" if s.get("enforced") else "наблюдение, на публикацию пока не влияет", ", ".join(parts))]
    its = s["items"]
    good = sum(1 for it in its if it.get("decision") in ("APPROVE", "APPROVE_WITH_WARNINGS"))
    human = sum(1 for it in its if it.get("decision") == "HUMAN_REVIEW_REQUIRED")
    lines[0] += " Итого: обработано %d, успешно %d, с проблемами %d, ждут человека %d." % (
        len(its), good, len(its) - good - human, human)  # spec 12.6: one summary, not a message per card
    held = [it for it in s["items"] if not it.get("may_publish")]
    if held and not s.get("enforced"):
        lines[0] += " В рабочем режиме не были бы опубликованы: %d." % len(held)
    for it in held:
        if len(lines) > 3:
            break
        lines.append("  – %s: %s" % (it.get("name") or it.get("id"), ", ".join(
            Q_KIND.get(k, k) for k in (it.get("kinds") or [])[:3]) or dict(QC_LABELS).get(it.get("decision"), "")))
    return lines


Q_KIND = {"no_evidence": "нет источников", "research_incomplete": "не подтверждены обязательные факты",
          "sources_unavailable": "официальные страницы недоступны", "source_conflict": "источники противоречат",
          "evidence_invalid": "ошибки в записи доказательств", "no_text": "текст ещё не написан",
          "text_stale": "факты изменились", "enrichment_failed": "текст не получился",
          "enrichment_review": "замечания к тексту", "fact_check_pending": "факты ещё не проверены",
          "fact_errors": "ошибки в фактах", "card_field_contradicted": "карточка противоречит источникам",
          "fact_human": "факты решает человек", "seo_pending": "SEO ещё не проверено",
          "duplicate": "копия другой карточки", "thin": "почти нет содержания", "page_problem": "ошибка страницы",
          "seo_text": "редакторские ошибки", "seo_human": "SEO-вопрос к человеку", "card_invalid": "карточка неполная",
          "excluded_domain": "сайт .ru / .by", "publish_checks": "не прошли проверки публикации",
          "age_unconfirmed": "возраст не подтверждён", "child_safety": "возраст / безопасность без подтверждения",
          "low_score": "низкая оценка", "revisions_used_up": "доработки исчерпаны"}


def research_lines(s, mode="observe"):
    if s.get("disabled") or not (s.get("items") or s.get("skipped")):
        return []
    st = s.get("statuses", {})
    n = len(s.get("items", []))
    head = "🔎 Источники%s: подтверждено %d из %d" % (" (режим наблюдения, на публикацию пока не влияет)"
                                                     if mode == "observe" else "", st.get("researched", 0), n)
    if st.get("research_incomplete"):
        head += ", не хватает данных — %d" % st["research_incomplete"]
    if st.get("research_conflict"):
        head += ", источники противоречат — %d" % st["research_conflict"]
    if s.get("skipped"):
        head += ", не проверено — %d" % len(s["skipped"])
    lines = [head + "."]
    for it in s.get("items", []):
        if len(lines) > 4:
            break
        diff = ["%s: в карточке %s, в источниках %s" % (FIELD_RU.get(m["field"], m["field"]), short(m["card"]),
                                                     short(m["evidence"])) for m in it.get("mismatches", [])[:2]]
        lack = [FIELD_RU.get(f, f) for f in it.get("unconfirmed", [])]
        if it.get("status") == "research_conflict":
            diff.insert(0, "источники противоречат друг другу")
        if diff or lack:
            lines.append("  – %s: %s" % (it.get("name") or it.get("id"), "; ".join(
                diff + (["не подтверждено: " + ", ".join(lack)] if lack else []))))
    return lines


def short(v):
    if isinstance(v, list):
        v = ", ".join(map(str, v))
    return "«%s»" % str(v)[:40]


def report(cat, added, problems, warnings, dry_run, today, notes=()):
    c = CATALOGS[cat]
    lines = ["<b>Ежедневное пополнение — %s</b> (%s)" % (esc(c["brand"]), today)]
    if dry_run:
        lines.append("Пробный запуск: ничего не сохранено и не опубликовано. Вот что было бы добавлено:")
    if added and not problems:
        if not dry_run:
            lines.append("Готово: добавлено %d, на сайте через 2–5 минут." % len(added))
        for x in added:
            page = c["site"] + c["page"].format(id=x["id"])
            lines.append("• <b>%s</b> — %s\n  на сайте: %s" % (esc(x.get("name_en") or x["name"]), esc(x.get("url") or "-"), page))
        if not dry_run:
            lines.append("Если какая-то карточка не нравится — напишите, какую убрать.")
    elif added and problems:
        lines.append("Найдено %d, но проверка перед публикацией не прошла — ничего не опубликовано:" % len(added))
        lines += ["  – %s" % esc(p[:300]) for p in problems[:5]]
    else:
        lines.append("Новых проверенных карточек сегодня нет (кандидаты не прошли проверку ссылок или Gemini на паузе).")
    if added and not problems:
        lines += [esc(str(n)[:300]) for n in list(notes)[:18]]
    for w in warnings[:3]:
        lines.append("⚠ %s" % esc(str(w)[:300]))
    lines.append("Следующий каталог по кругу — завтра.")
    return "\n".join(lines)


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def run(cat, count, today, dry_run=False, repo=REPO, notes=None):
    """-> (added items, problems, warnings). Leaves the changes in the working tree only when they may go live.
    `notes` (a list) gets the Research Engine's report lines."""
    c = CATALOGS[cat]
    before = {x["id"] for x in items(cat, repo)}
    # a dry run goes the whole way (entries written, publishing checks) and is thrown away at the end
    cmd = [x.replace("{count}", str(count)).replace("{today}", today) for x in c["cmd"]]
    log("$ " + " ".join(cmd))
    code, out = sh(cmd, ".", repo, cat)
    log(out[-6000:])
    warnings = [l.strip("- ").strip() for l in out.splitlines() if "stopped:" in l or "paused" in l.lower()][:3]
    if code:
        warnings.append("the update script stopped with code %d" % code)
    added = [x for x in items(cat, repo) if x["id"] not in before]
    if not added:
        discard(cat, repo)
        return added, [], warnings
    new_ids = [x["id"] for x in added]
    lines = pipeline_note(repo)  # the run mode, only when it is not the default DRY_RUN or a setting is wrong
    lines += research(cat, new_ids, repo)  # observe mode: written + reported, never decides
    lines += enrich(cat, new_ids, repo)   # texts from the evidence: stored, not shown on the sites yet
    lines += factcheck(cat, new_ids, repo)  # the independent check of those texts: stored and reported
    problems = publish_checks(cat, repo)
    lines += seo_review(cat, new_ids, repo)  # after the build: the text and the page, stored and reported
    lines += quality_decision(cat, new_ids, problems, repo)  # one decision per card (observe: not enforced yet)
    problems += quality_gate(cat, new_ids, repo)  # only in PRODUCTION_APPROVED (owner's permission): enforced
    if problems or dry_run:
        discard(cat, repo)
    lines += review_queue(repo)  # after a discard: only the cards that stay count
    if notes is not None:
        notes.extend(lines)
    return added, problems, warnings


def notify(text):
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log("telegram: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set, report skipped")
        return False
    body = json.dumps({"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}).encode()
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendMessage" % token, data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            log("telegram: report sent (%d)" % r.status)
            return True
    except Exception as e:  # noqa: BLE001 - the report must never fail the update
        log("telegram: failed (%s)" % e)
        return False


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--catalog", default="auto")
    r.add_argument("--count", default="")
    r.add_argument("--today", default="")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--report", default="")
    n = sub.add_parser("notify")
    n.add_argument("--file", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "notify":
        with open(a.file, encoding="utf-8") as f:
            notify(f.read())
        return 0
    today = a.today or datetime.datetime.now(KYIV).date().isoformat()
    cat = pick(today, a.catalog)
    count = int(a.count) if str(a.count).isdigit() and int(a.count) > 0 else CATALOGS[cat]["count"]
    count = min(count, 20)
    log("Daily update %s: %s, %d new entries wanted%s" % (today, cat, count, " (dry run)" if a.dry_run else ""))
    notes = []
    added, problems, warnings = run(cat, count, today, a.dry_run, notes=notes)
    text = report(cat, added, problems, warnings, a.dry_run, today, notes)
    log("\n" + text)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text)
    ready = bool(added) and not problems and not a.dry_run
    names = ", ".join((x.get("name_en") or x["name"]) for x in added)[:200]
    gout = os.environ.get("GITHUB_OUTPUT")
    if gout:
        with open(gout, "a", encoding="utf-8") as f:
            f.write("catalog=%s\nbrand=%s\nadded=%d\nready=%d\nnames=%s\n" % (
                cat, CATALOGS[cat]["brand"], len(added), int(ready), names.replace("\n", " ")))
    plain = re.sub(r"<[^>]+>", "", text).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    summ = os.environ.get("GITHUB_STEP_SUMMARY")
    if summ:
        with open(summ, "a", encoding="utf-8") as f:
            f.write(plain.replace("\n", "  \n") + "\n")
    if os.environ.get("GITHUB_ACTIONS"):  # annotations can be read through the API (logs not always)
        enc = plain[:3500].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print("::notice title=Daily update %s::%s" % (cat, enc))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

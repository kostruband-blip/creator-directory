
OWN_SLUGS = {"koshorts-ai-studio", "nicheradar-ai", "thumbnail-title-lab"}
DARK_CSS = '''
<style id="mc-dark-theme">
body{background:#090a12!important;color:#e5e7eb!important;font-family:Inter,system-ui,-apple-system,sans-serif!important}
a{color:#c4b5fd}
h1,h2,h3{color:#f8fafc!important}
input[type="search"],input[type="text"],.search input{background:#121422!important;color:#f8fafc!important;border:1px solid #2b2f47!important;border-radius:12px!important}
button,.pill,.chip,.filter{background:#151829!important;color:#cbd5e1!important;border:1px solid #2b2f47!important;border-radius:999px!important}
button.active,.pill.active,.chip.active,.filter.active{background:#6d28d9!important;color:#fff!important;border-color:#7c3aed!important}
.card,.item-card,article{background:#121422!important;color:#e2e8f0!important;border:1px solid #25283d!important;border-radius:16px!important;transition:transform .15s ease,border-color .15s ease}
.card:hover,.item-card:hover,article:hover{transform:translateY(-2px);border-color:#4c527a!important}
.card.mc-own,.item-card.mc-own,article.mc-own{border:1.5px solid #eab308!important;box-shadow:0 0 0 1px rgba(234,179,8,.28),0 10px 28px rgba(234,179,8,.10)!important;order:-10!important}
.mc-pin{display:inline-flex;align-items:center;gap:4px;margin-bottom:8px;padding:2px 9px;border-radius:999px;background:rgba(234,179,8,.16);border:1px solid rgba(234,179,8,.55);color:#facc15;font-size:11.5px;font-weight:600}
</style>
<script id="mc-own-boost">
document.addEventListener("DOMContentLoaded",()=>{
  const own=["koshorts-ai-studio","nicheradar-ai","thumbnail-title-lab"];
  document.querySelectorAll(".card,.item-card,article").forEach(el=>{
    const a=el.querySelector("a[href*='/items/']");
    const href=a?a.getAttribute("href"):"";
    if(own.some(s=>href.includes("/"+s+"/")||href.endsWith("/"+s))){
      el.classList.add("mc-own");
      if(el.parentElement) el.parentElement.prepend(el);
      if(!el.querySelector(".mc-pin")){
        const b=document.createElement("div");
        b.className="mc-pin";
        b.textContent="★ Закреплено · Наш продукт";
        el.prepend(b);
      }
    }
  });
});
</script>
'''

def _fix_lead(v):
    s = str(v or "")
    # Только начало строки и целое слово: внутренние «такие»/«подойдёт» не трогаем.
    s = re.sub(r"^одойдёт\b", "Подойдёт", s)
    return re.sub(r"^акие\b", "Какие", s)

from scripts.paths_cfg import mc_data, mc_dataset, mc_exports, mc_profile, mc_root, mc_site
from scripts.price_classifier import (
    detect_price, PRICE_LABELS,
    classify_product_type, resolve_item_kind, validate_category_for_profile,
)
import html, json, os, pathlib, re, shutil, sys, traceback

# Декларативные вкладки витрины из профиля (storefront.tabs).
# Группировочный слой — build-full-cards.py (не src/lib/*): вкладки задаются
# в profiles/*.json ключами, ключевыми словами и переводами ru/uk/en, без
# изменения контрактов фактов.
def _load_storefront_tabs():
    prof_id = mc_profile()
    prof_path = mc_root() / "profiles" / f"{prof_id}.json"
    if not prof_path.exists():
        return []
    try:
        prof = json.loads(prof_path.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
    tabs = (prof.get("storefront") or {}).get("tabs") or []
    out = []
    for t in tabs:
        if not isinstance(t, dict) or not t.get("key"):
            continue
        out.append({
            "key": str(t.get("key")).strip(),
            "label_ru": str(t.get("label_ru") or t["key"]).strip(),
            "label_uk": str(t.get("label_uk") or t.get("label_ru") or t["key"]).strip(),
            "label_en": str(t.get("label_en") or t.get("label_ru") or t["key"]).strip(),
            "keywords": [str(k).lower() for k in (t.get("keywords") or []) if str(k).strip()],
        })
    return out

STOREFRONT_TABS = _load_storefront_tabs()

# Заголовок каталога — декларативно из профиля (storefront.title), чтобы
# при дублировании каталога на новую тематику название переносилось автоматически
# (иначе каждый каталог назывался бы "MegaCatalog — каталог AI-инструментов").
# Структура: {"ru": "...", "uk": "...", "en": "..."}; дефолт — AI-инструментов.
_DEFAULT_TITLES = {
    "ru": "MegaCatalog — каталог AI-инструментов",
    "uk": "MegaCatalog — каталог AI-інструментів",
    "en": "MegaCatalog — AI Tools Directory",
}

def _apply_title_dict(merged, title):
    """Слияние заголовка из dict {"ru","uk","en"} или простой строки."""
    if isinstance(title, dict):
        for lang in ("ru", "uk", "en"):
            v = str(title.get(lang) or "").strip()
            if v:
                merged[lang] = v
    elif isinstance(title, str) and title.strip():
        # Одна строка — применяем для всех языков; i18n-хук потом
        # переведёт её в uk/en и сохранит в i18n-cache.json.
        for lang in ("ru", "uk", "en"):
            merged[lang] = title.strip()
    return merged


def _load_catalog_title():
    # Приоритет: MC_SITE_TITLE (env) > $MC_DATA/site.json > профиль > дефолт.
    # Так для каждого каталога достаточно одной строки MC_SITE_TITLE="..."
    # в .env (или в заявке batch-request*.json), и заголовок не «залипает»
    # на "MegaCatalog — каталог AI-інструментів" из шаблона.
    merged = dict(_DEFAULT_TITLES)
    import os
    env_title = (os.environ.get("MC_SITE_TITLE") or "").strip()
    if env_title:
        try:
            parsed = json.loads(env_title)
            merged = _apply_title_dict(merged, parsed)
        except Exception:
            merged = _apply_title_dict(merged, env_title)
        # D.4: защита от потери заглавной «Д» (первого символа). Если после
        # слияния заголовок RU остался пустым (например, dict без ru-ключа
        # или потеря символа при round-trip), принудительно возвращаем
        # исходный MC_SITE_TITLE как заголовок RU, не теряя «Д».
        if not (merged.get("ru") or "").strip():
            if isinstance(parsed, dict):
                _fallback = str(parsed.get("ru") or "").strip()
            else:
                _fallback = env_title.strip()
            if _fallback:
                merged["ru"] = _fallback
        # MC_SITE_TITLE — наивысший приоритет: не перезаписываем профилем/дефолтом.
        return merged
    site_title = None
    if not env_title:
        try:
            site_p = mc_data() / "site.json"
            if site_p.exists():
                sj = json.loads(site_p.read_text(encoding="utf-8-sig"))
                title = sj.get("title") if isinstance(sj, dict) else None
                merged = _apply_title_dict(merged, title)
                site_title = title
        except Exception:
            pass
    # Профиль применяется только если env и site.json не задали заголовок.
    if not env_title and not site_title:
        prof_id = mc_profile()
        prof_path = mc_root() / "profiles" / f"{prof_id}.json"
        if prof_path.exists():
            try:
                prof = json.loads(prof_path.read_text(encoding="utf-8-sig"))
                title = (prof.get("storefront") or {}).get("title")
                if isinstance(title, dict):
                    merged = _apply_title_dict(merged, title)
            except Exception:
                pass
    return merged

CATALOG_TITLE = _load_catalog_title()

# D.5: строгий порядок SITE_ORIGIN: env -> https://<VERCEL_PROJECT>.vercel.app
# -> https://megacatalog-ai.vercel.app. Без завершающего /. Так второй каталог
# никогда не наследует домен основного megacatalog-ai.vercel.app (и не
# попадает на брошенный https://vercel.app).
def _site_origin():
    _o = (os.environ.get("SITE_ORIGIN") or "").strip()
    if _o:
        return _o.rstrip("/")
    _v = (os.environ.get("VERCEL_PROJECT") or "").strip()
    if _v:
        return f"https://{_v}.vercel.app"
    return "https://megacatalog-ai.vercel.app"


def _catalog_title(lang):
    return CATALOG_TITLE.get(lang) or _DEFAULT_TITLES.get(lang, "MegaCatalog")


# --- Общая аналитика и индексация (общий конфиг — автоматически на все каталоги) ---
# Приоритет: MC_ANALYTICS_JSON (env) > $MC_DATA/site.json (.analytics) >
# deploy/analytics.json (общий дефолт в repo). Конфиг синхронизируется на все
# каталоги через rsync, поэтому при дублировании нового каталога через
# new-catalog.sh настройки аналитики и индексации переносятся автоматически —
# код ядра и шаблон mc-theme.html общие, перенастраивать ничего не нужно.
_DEFAULT_ANALYTICS = {
    "enabled": True,
    "yandex_metrika_id": "",
    "google_site_verification": "",
    "google_analytics_id": "",
    "facebook_pixel_id": "",
    "indexing": {
        "robots": "index, follow",
        "sitemap_priority": "1.0",
        "item_priority": "0.8",
        "changefreq_index": "daily",
        "changefreq_item": "weekly",
    },
}


def _load_analytics():
    merged = dict(_DEFAULT_ANALYTICS)
    merged["indexing"] = dict(_DEFAULT_ANALYTICS["indexing"])
    # 1) Общий конфиг в repo (deploy/analytics.json) — синхронизируется на все каталоги.
    try:
        cfg_p = mc_root() / "deploy" / "analytics.json"
        if cfg_p.exists():
            cfg = json.loads(cfg_p.read_text(encoding="utf-8-sig"))
            if isinstance(cfg, dict):
                for k in ("enabled", "yandex_metrika_id", "google_site_verification",
                          "google_analytics_id", "facebook_pixel_id"):
                    if k in cfg:
                        merged[k] = cfg[k]
                if isinstance(cfg.get("indexing"), dict):
                    merged["indexing"].update(cfg["indexing"])
    except Exception:
        pass
    # 2) Per-catalog override: $MC_DATA/site.json (.analytics)
    try:
        site_p = mc_data() / "site.json"
        if site_p.exists():
            sj = json.loads(site_p.read_text(encoding="utf-8-sig"))
            if isinstance(sj, dict) and isinstance(sj.get("analytics"), dict):
                a = sj["analytics"]
                for k in ("enabled", "yandex_metrika_id", "google_site_verification",
                          "google_analytics_id", "facebook_pixel_id"):
                    if k in a:
                        merged[k] = a[k]
                if isinstance(a.get("indexing"), dict):
                    merged["indexing"].update(a["indexing"])
    except Exception:
        pass
    # 3) MC_ANALYTICS_JSON (env) — высший приоритет (строка JSON).
    env_a = (os.environ.get("MC_ANALYTICS_JSON") or "").strip()
    if env_a:
        try:
            parsed = json.loads(env_a)
            if isinstance(parsed, dict):
                for k in ("enabled", "yandex_metrika_id", "google_site_verification",
                          "google_analytics_id", "facebook_pixel_id"):
                    if k in parsed:
                        merged[k] = parsed[k]
                if isinstance(parsed.get("indexing"), dict):
                    merged["indexing"].update(parsed["indexing"])
        except Exception:
            pass
    return merged


ANALYTICS = _load_analytics()


def _analytics_script():
    """HTML-скрипты аналитики (Яндекс Метрика, Google Analytics, Facebook Pixel)
    + мета-тег верификации Google Search Console. Пустые id = блок не формируется.
    Вставляется в <head> через общий шаблон mc-theme.html (плейсхолдер)."""
    a = ANALYTICS
    parts = []
    # Google Search Console verification (мета-тег).
    gsv = str(a.get("google_site_verification") or "").strip()
    if gsv:
        parts.append(f'<meta name="google-site-verification" content="{esc(gsv)}">')
    # Яндекс Метрика.
    ym = str(a.get("yandex_metrika_id") or "").strip()
    if ym:
        parts.append(
            '<script type="text/javascript">'
            'var ym=ym||{};ym.a=ym.a||function(){ym.a.qp=ym.a.qp||[];ym.a.qp.push(arguments);},'
            'ym.q=ym.q||[];window.ym=ym;'
            '(function(d,w,c){(w[c]=w[c]||[]).push(function(){try{ym.init(' + esc(ym) + ');ym.hit();}catch(e){}});'
            'var n=d.getElementsByTagName("script")[0],s=d.createElement("script"),'
            'f=function(){n.parentNode.insertBefore(s,n);};s.type="text/javascript";s.async=true;'
            's.src="https://mc.yandex.ru/metrika/"+' + esc(ym) + '+".js";w.addEventListener("load",f,false);'
            '})(document,window,"ym_snippets");</script>'
        )
    # Google Analytics (gtag.js).
    ga = str(a.get("google_analytics_id") or "").strip()
    if ga:
        parts.append(
            '<script async src="https://www.googletagmanager.com/gtag/js?id=' + esc(ga) + '"></script>'
            '<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}'
            'gtag("js",new Date());gtag("config","' + esc(ga) + '");</script>'
        )
    # Facebook Pixel.
    fb = str(a.get("facebook_pixel_id") or "").strip()
    if fb:
        parts.append(
            '<script>!function(f,b,e,v,n,t,s){if(f.fbq)return;n=f.fbq=function(){n.callMethod?n.callMethod.apply(n,arguments):n.queue.push(arguments)};'
            'if(!f._fbq)f._fbq=n;n.push=n;n.loaded=!0;n.version="2.0";n.queue=[];'
            't=b.createElement(e);t.async=!0;t.src=v;s=b.getElementsByTagName(e)[0];s.parentNode.insertBefore(t,s);'
            '}(window,document,"script","https://connect.facebook.net/en_US/fbevents.js");'
            'fbq("init","' + esc(fb) + '");fbq("track","PageView");</script>'
        )
    return "\n".join(parts)


def _seo_head_block(title, description, canonical, og_type="website", images=None):
    """SEO-блок метатегов: description, canonical, Open Graph, Twitter Card, JSON-LD.
    Используется в shell() для index и item-страниц."""
    parts = []
    if description:
        parts.append(f'<meta name="description" content="{esc(description)}">')
    if canonical:
        parts.append(f'<link rel="canonical" href="{esc(canonical)}">')
    og = [f'<meta property="og:title" content="{esc(title)}">',
          f'<meta property="og:description" content="{esc(description)}">',
          f'<meta property="og:type" content="{esc(og_type)}">']
    if canonical:
        og.append(f'<meta property="og:url" content="{esc(canonical)}">')
    for img in (images or []):
        if img:
            og.append(f'<meta property="og:image" content="{esc(img)}">')
    parts.extend(og)
    parts.append(f'<meta name="twitter:card" content="summary_large_image">')
    parts.append(f'<meta name="twitter:title" content="{esc(title)}">')
    parts.append(f'<meta name="twitter:description" content="{esc(description)}">')
    # JSON-LD.
    parts.append(
        '<script type="application/ld+json">'
        + json.dumps({"@context": "https://schema.org", "@type": "WebSite",
                      "name": title, "url": canonical or ""}, ensure_ascii=False)
        + '</script>'
    )
    return "\n".join(parts)


root = mc_root()
ds = json.loads(mc_dataset().read_text(encoding="utf-8"))
# AUD-09: schema gate на approved-dataset до использования.
from scripts.schema_version import validate_artifact_version as _validate_ds
_validate_ds(ds, "approved-dataset")
out_dir = mc_site()
if out_dir.exists():
    shutil.rmtree(out_dir)
(out_dir / "ru" / "items").mkdir(parents=True, exist_ok=True)

esc = lambda v: html.escape(str(v or ""), quote=True)
safe_url = lambda u: str(u) if re.match(r"^https?://", str(u or ""), re.I) else ""
CAT_LBL = {
    "shorts": "Shorts и нарезка",
    "captions": "Субтитры и транскрибация",
    "voice": "Озвучка и дубляж",
    "avatars": "AI-аватары и генерация",
    "editing": "Видеомонтаж",
    "telegram": "Telegram-боты",
}
# Декларативные вкладки профиля накладываются на CAT_LBL (группировочный
# слой — build-full-cards.py, не src/lib/*).
for _t in STOREFRONT_TABS:
    if _t["key"] not in CAT_LBL:
        CAT_LBL[_t["key"]] = _t["label_ru"]
PRICE_LBL = PRICE_LABELS  # free / freemium / paid / unknown
SRC_LBL = {
    "official": "официальный сайт",
    "pricing": "страница тарифов",
    "docs": "документация",
    "independent": "независимые отзывы",
    "community": "сообщество",
}

def detect_cat(raw):
    active_tab_keys = {t["key"] for t in STOREFRONT_TABS} if STOREFRONT_TABS else set()
    explicit = re.sub(r'[^a-z0-9-]+', '-', str(raw.get('category') or '').strip().lower()).strip('-')
    if explicit and explicit not in {'general', 'other', 'saas', 'tool', 'ai'}:
        if not active_tab_keys or explicit in active_tab_keys:
            lbl = str(raw.get('categoryLabel') or '').strip()
            if explicit not in CAT_LBL:
                CAT_LBL[explicit] = lbl or explicit.replace('-', ' ').title()
            return explicit
    slug = str(raw.get('slug') or '').lower()
    name = str(raw.get('itemName') or raw.get('name') or '').lower()
    lead = str((raw.get('editorial') or {}).get('lead') or '').lower()
    head = f'{slug} {name} {lead}'
    caps = ' '.join(
        f"{f.get('statement', '')} {f.get('quote', '')}"
        for f in (raw.get('facts') or [])
        if f.get('category') == 'capability'
    ).lower()
    if (not active_tab_keys or 'telegram' in active_tab_keys) and ('telegram' in f'{slug} {name}' or 't.me/' in caps or 'koshorts' in slug):
        return 'telegram'
    # Декларативные вкладки из профиля (storefront.tabs): ключевые слова
    # по slug/name/lead/capability — приоритетнее захардкоженных правил.
    # Выбираем вкладку с максимальным score (head_hits*3 + cap_hits).
    best_tab, best_tab_score = None, 0
    for tab in STOREFRONT_TABS:
        kws = tab.get("keywords") or []
        if not kws:
            continue
        head_hits = sum(head.count(kw) for kw in kws)
        cap_hits = sum(caps.count(kw) for kw in kws)
        score = head_hits * 3 + cap_hits
        if score > best_tab_score:
            best_tab, best_tab_score = tab["key"], score
    if best_tab:
        return best_tab
    # Если активный профиль задаёт собственные вкладки (например kids-products),
    # запрещён fallback на SaaS-категорию 'shorts' («Shorts и нарезка»).
    if active_tab_keys:
        ptype = classify_product_type(raw, raw.get('facts') or []).get('product_type')
        if ptype == 'physical_product' and 'toys' in active_tab_keys:
            return 'toys'
        if 'family' in active_tab_keys:
            return 'family'
        return STOREFRONT_TABS[0]['key']
    rules = [
        ('shorts', ('opus', 'repurpos', 'long video to short', 'long-to-short', 'viral clip', 'shorts', 'нарезк', 'клип')),
        ('avatars', ('heygen', 'avatar', 'lip-sync', 'lipsync', 'talking head', 'аватар')),
        ('voice', ('elevenlabs', 'voice clon', 'text to speech', 'text-to-speech', 'tts', 'dubbing', 'voiceover', 'клонирован', 'озвуч', 'дубляж')),
        ('captions', ('captions', 'subtitle', 'transcrib', 'srt', 'vtt', 'субтитр', 'транскриб')),
        ('editing', ('capcut', 'premiere', 'shotcut', 'kapwing', 'video editor', 'timeline', 'non-linear', 'color grading', 'open-source', 'таймлайн', 'видеоредактор', 'монтаж')),
    ]
    best_cat, best_score = 'shorts', 0
    for key, kws in rules:
        head_hits = sum(head.count(kw) for kw in kws)
        cap_hits = sum(caps.count(kw) for kw in kws)
        score = head_hits * 3 + cap_hits
        if score > best_score:
            best_cat, best_score = key, score
    return best_cat

# Служебная строка версии из card-composer.ts (summary CardVersion):
#   "<name>: draft vN (X supported, Y unverified claims)."
# Распознаётся только этот шаблон; обычный текст со словами draft/supported/unverified не совпадает.
_SERVICE_SUMMARY_RE = re.compile(
    r"^.*:\s*draft\s+v\d+\s*\(\s*\d+\s+supported,\s*\d+\s+unverified\s+claims?\s*\)\.?\s*$",
    re.IGNORECASE | re.DOTALL,
)
# Явно неподтверждённые статусы факта. Отсутствие статуса (после фильтрации экспорта) не исключает факт.
_UNCONFIRMED_FACT_STATUSES = frozenset({
    "unverified", "unsupported", "not_supported", "rejected", "contradicted",
    "expired", "stale", "pending", "unknown",
})

def _is_service_summary(text):
    return bool(_SERVICE_SUMMARY_RE.match(text or ""))

def _capability_statement(facts):
    for f in facts:
        if f.get("category") != "capability":
            continue
        statement = str(f.get("statement") or "").strip()
        if not statement:
            continue
        status = f.get("status")
        if isinstance(status, str) and status.strip().lower() in _UNCONFIRMED_FACT_STATUSES:
            continue
        return statement
    return ""

def clean_lead(raw, facts):
    """Публичный лид: editorial.lead -> summary -> подтверждённое capability -> CardDataError.

    Служебная строка версии (draft vN ... claims) никогда не становится лидом.
    """
    ed = raw.get("editorial")
    ed = ed if isinstance(ed, dict) else {}
    for candidate in (ed.get("lead"), raw.get("summary")):
        text = str(candidate or "").strip()
        if not text or _is_service_summary(text) or "позиция каталога" in text.lower():
            continue
        return text
    statement = _capability_statement(facts)
    if statement:
        return statement
    raise CardDataError("no_public_lead")

def fact_date(f):
    sd = f.get("sourceDate") or f.get("source_date")
    if sd:
        return str(sd)
    fa = str(f.get("fetchedAt") or f.get("fetched_at") or f.get("checkedAt") or "")[:10]
    return f"проверено {fa}" if fa else ""
CSS = (
    "*{box-sizing:border-box}body{margin:0;padding:24px 16px 56px;font-family:system-ui,-apple-system,sans-serif;background:#f1f5f9;color:#0f172a;line-height:1.55}"
    ".wrap{max-width:1040px;margin:0 auto}nav{display:flex;gap:8px;margin-bottom:14px}"
    "nav a{padding:6px 14px;border-radius:999px;background:#fff;border:1px solid #cbd5e1;color:#1d4ed8;text-decoration:none;font-size:13px;font-weight:600}"
    "main{padding:28px;border-radius:16px;background:#fff;border:1px solid #e2e8f0;box-shadow:0 8px 24px rgba(15,23,42,.06)}"
    "h1{margin:6px 0 10px;font-size:30px}h2{margin:26px 0 10px;font-size:19px}h3{margin:0 0 8px;font-size:15px}"
    ".lead{margin:0 0 14px;color:#334155;font-size:15.5px}.badges{display:flex;flex-wrap:wrap;gap:8px}"
    ".b{padding:3px 10px;border-radius:999px;font-size:12px;font-weight:700;background:#eef2ff;color:#3730a3}"
    ".p-free{background:#dcfce7;color:#166534}.p-freemium{background:#fef3c7;color:#92400e}.p-paid{background:#fee2e2;color:#991b1b}.p-unknown{background:#e2e8f0;color:#475569}"
    ".btn{display:inline-block;margin:6px 0 4px;padding:9px 16px;border-radius:9px;background:#1d4ed8;color:#fff;text-decoration:none;font-size:14px;font-weight:600}"
    ".cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;margin-top:14px}"
    ".box{padding:16px;border-radius:12px;border:1px solid #e2e8f0}.pros{background:#f0fdf4;border-color:#bbf7d0}.cons{background:#fef2f2;border-color:#fecaca}"
    ".verdict{margin-top:12px;padding:14px 16px;border-radius:12px;background:#eff6ff;border:1px solid #bfdbfe;font-size:14.5px}"
    "ul.clean{margin:0;padding-left:18px;display:flex;flex-direction:column;gap:7px;font-size:14.5px}.meta{color:#64748b;font-size:12px}"
    "table{width:100%;border-collapse:collapse;margin-top:8px;font-size:14px}th,td{text-align:left;padding:9px 10px;border-bottom:1px solid #e2e8f0;vertical-align:top}"
    "th{background:#f8fafc;font-size:12px;text-transform:uppercase;color:#475569}"
    ".caveat{padding:12px 14px;border-radius:10px;border:1px solid #fed7aa;background:#fff7ed;margin-bottom:10px}"
    ".caveat blockquote{margin:6px 0 4px;padding-left:10px;border-left:3px solid #fb923c;color:#475569;font-size:13px}"
    ".exp-badge{display:inline-block;margin:0 0 8px;padding:2px 9px;border-radius:999px;font-size:11px;font-weight:700;letter-spacing:.2px;background:#fef3c7;border:1px solid #fcd34d;color:#92400e}"
    "details{border:1px solid #e2e8f0;border-radius:10px;padding:10px 14px;margin-bottom:8px;background:#f8fafc}summary{cursor:pointer;font-weight:600}"
    ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px;margin-top:16px}"
    ".mc-crumb{display:flex;align-items:center;gap:8px;margin-bottom:14px;font-size:13px;color:#64748b}"
    ".mc-crumb a{color:#1d4ed8;text-decoration:none;font-weight:600}"
    ".mc-crumb-sep{color:#94a3b8}"
    ".card{display:flex;flex-direction:column;padding:16px;border:1px solid #e2e8f0;border-radius:12px;background:#fff;color:#0f172a;text-decoration:none}"
    ".ct{font-weight:700;font-size:17px;margin:8px 0 6px}.cd{font-size:13.5px;color:#475569;margin-bottom:10px;flex:1}.cf{font-size:12.5px;font-weight:600;color:#1d4ed8}"
)

def shell(title, body, description=None, canonical=None, og_type="website", lang="ru"):
    # Загрузка шрифта Inter (иначе font-family:Inter падает на system-ui и
    # шрифты на сайте не меняются). Preconnect + stylesheet.
    fonts = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
             '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
             '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">')
    # SEO-метатеги + Open Graph + Twitter + JSON-LD (общие, перелинковка и индексация).
    seo = _seo_head_block(title, description, canonical, og_type=og_type)
    # Аналитика (общий конфиг) вставляется через общий шаблон mc-theme.html
    # (плейсхолдер <!--MC_ANALYTICS_SCRIPT-->) в MC_THEME_POST_HOOK — так она
    # переносится на все каталоги автоматически.
    return (f'<!doctype html><html lang="{esc(lang)}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)}</title>{seo}{fonts}<style>{CSS}</style>{DARK_CSS}</head><body><div class="wrap">{body}</div></body></html>')

import os as _os
_CJK_RE = re.compile(r'[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]')
_CYR_RE = re.compile(r'[\u0400-\u04FF]')
USE_CASES_LOADED = 'loaded'
USE_CASES_MISSING = 'missing'
USE_CASES_REJECTED_STATUS = 'rejected'
# Диагностика отказов use-cases (не публикуется на сайт): reason и file_run_id каждого
# USE_CASES_REJECTED. Правило публикации не зависит от этого списка.
USE_CASES_DIAGNOSTICS = []

def _reject_use_cases(sl, run_id, reason, file_run_id=None):
    print(f'USE_CASES_REJECTED {sl}: reason={reason}', file=sys.stderr)
    USE_CASES_DIAGNOSTICS.append({
        'slug': sl,
        'card_run_id': run_id if isinstance(run_id, str) else None,
        'file_run_id': file_run_id,
        'use_cases_status': USE_CASES_REJECTED_STATUS,
        'reason': reason,
    })
    return {'use_cases': [], 'alternatives': []}, USE_CASES_REJECTED_STATUS, reason

def _load_use_cases_status(sl, run_id):
    """Вариант B: use-cases.json строго из каталога текущего run_id карточки.

    Возвращает (payload, use_cases_status, use_cases_reason):
    - loaded   — файл есть, run_id внутри совпадает с run_id карточки;
    - missing  — файла нет (reason=FILE_MISSING); не ошибка, набор пуст;
    - rejected — run_id карточки отсутствует/некорректен, файл повреждён,
                 структура неверна, run_id в файле отсутствует или не совпадает.
    Fail-closed: при missing и rejected payload = пустой набор.
    Последний запуск (runs[-1]) чужого run_id не используется.
    """
    empty = {'use_cases': [], 'alternatives': []}
    if not isinstance(run_id, str) or not run_id.strip():
        return _reject_use_cases(sl, run_id, f'MISSING_OR_INVALID_RUN_ID (card run_id={run_id!r})')
    fp = mc_data() / 'research' / sl / 'gemini-runs' / run_id / 'use-cases.json'
    if not fp.exists():
        return empty, USE_CASES_MISSING, 'FILE_MISSING'
    try:
        payload = json.loads(fp.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        return _reject_use_cases(sl, run_id, f'CORRUPT_JSON ({type(exc).__name__})')
    if not isinstance(payload, dict):
        return _reject_use_cases(sl, run_id, 'INVALID_STRUCTURE')
    actual = payload.get('run_id')
    if not isinstance(actual, str) or not actual:
        return _reject_use_cases(sl, run_id, f'MISSING_OR_INVALID_RUN_ID (file run_id={actual!r})', file_run_id=actual)
    if actual != run_id:
        return _reject_use_cases(sl, run_id, f'RUN_ID_MISMATCH (file={actual} card={run_id})', file_run_id=actual)
    return payload, USE_CASES_LOADED, 'OK'

def _load_use_cases(sl, run_id):
    """Обёртка с прежним контрактом: только payload (fail-closed при любом отказе)."""
    return _load_use_cases_status(sl, run_id)[0]

def _is_verified_use_case(uc):
    """Шаги выводятся только для подтверждённого сценария без маркеров неполноты."""
    if uc.get('evidence_status') != 'supported':
        return False
    return not any(('_of_' in str(m) or 'step_not_supported' in str(m)) for m in (uc.get('missing_evidence') or []))

def _clean_steps(uc):
    """Шаги сценария без строк с CJK-символами внутри кириллицы (артефакт модели)."""
    out = []
    for st in (uc.get('workflow') or []):
        t = str(st or '').strip()
        if not t:
            continue
        if _CJK_RE.search(t) and _CYR_RE.search(t):
            continue
        out.append(t)
    return out

# Готовые поля из approved-dataset (экспорт уже прошёл стадии классификации).
# Значение используется как есть ТОЛЬКО если оно валидно; иначе — прямой fallback.

def _ready_price(raw):
    v = raw.get("price")
    return v if isinstance(v, str) and v in PRICE_LABELS else None

def _ready_product_type(raw):
    v = raw.get("product_type")
    allowed = {"physical_product", "ai_service", "digital_app", "unknown"}
    return v if isinstance(v, str) and v in allowed else None

def _ready_category(raw):
    v = raw.get("category")
    if not isinstance(v, str) or not v or v != v.strip() or v != v.lower():
        return None
    if STOREFRONT_TABS and v not in {t["key"] for t in STOREFRONT_TABS}:
        return None
    return v

def _resolve_card_stage_fields(raw, facts):
    """Этапы 1–3 и категория: готовое валидное поле или прямой fallback.

    kind всегда вычисляется через resolve_item_kind от итогового product_type.
    """
    _ptype = _ready_product_type(raw) or classify_product_type(raw, facts)["product_type"]
    _kind = resolve_item_kind(_ptype, raw)
    price = _ready_price(raw) or detect_price(raw, facts)
    cat = _ready_category(raw) or detect_cat(raw)
    return {"product_type": _ptype, "kind": _kind, "price": price, "category": cat}

# --- PR-8: ошибки карточек: CardDataError (ожидаемые), CARD_ERROR (неожиданные), статистика ---
class CardDataError(ValueError):
    """Ожидаемая ошибка данных отдельной карточки: карточка пропускается (CARD_SKIPPED)."""


CARD_STATS = {"skipped": 0, "errors": 0, "optional_missing": 0}


def _safe_msg(exc, limit=200):
    s = " ".join(str(exc).split())
    return s if len(s) <= limit else s[:limit] + "…"


def _note_optional(slug, section, reason, seen):
    """Необязательный раздел отсутствует или повреждён: диагностика и счётчик (один раз на раздел)."""
    if section in seen:
        return
    seen.add(section)
    CARD_STATS["optional_missing"] += 1
    print(f"OPTIONAL_MISSING {slug}: section={section} reason={reason}", file=sys.stderr)


def _optional_list(slug, section, value, seen):
    """Список словарей из необязательного раздела. Повреждённые элементы отбрасываются с диагностикой."""
    if value is None:
        _note_optional(slug, section, "absent", seen)
        return []
    if not isinstance(value, list):
        _note_optional(slug, section, f"invalid_type:{type(value).__name__}", seen)
        return []
    items = [x for x in value if isinstance(x, dict)]
    if len(items) != len(value):
        _note_optional(slug, section, f"dropped_items:{len(value) - len(items)}", seen)
    return items


def _optional_faq(slug, value, seen):
    """FAQ: словари с вопросом или непустые строки; остальное отбрасывается с диагностикой."""
    if value is None:
        _note_optional(slug, "faq", "absent", seen)
        return []
    if not isinstance(value, list):
        _note_optional(slug, "faq", f"invalid_type:{type(value).__name__}", seen)
        return []
    out = []
    for x in value:
        if isinstance(x, dict) and str(x.get("q") or "").strip():
            out.append(x)
        elif isinstance(x, str) and x.strip():
            out.append(x)
        else:
            _note_optional(slug, "faq", "dropped_items", seen)
    return out


def _uc_clean(slug, uc, seen):
    """Сценарий: если workflow не список, шаги не выводятся (пустой список), раздел помечается."""
    wf = uc.get("workflow")
    if wf is not None and not isinstance(wf, list):
        _note_optional(slug, "use_cases.workflow", f"invalid_type:{type(wf).__name__}", seen)
        return dict(uc, workflow=[])
    return uc


cards = []
for raw in ds.get("items") or []:
    _log_slug = str(raw.get("slug") or raw.get("id") or "?") if isinstance(raw, dict) else "?"
    # Изоляция карточки: ожидаемые ошибки данных — CardDataError → CARD_SKIPPED (код выхода не меняется);
    # неожиданные исключения — CARD_ERROR с traceback и errors>0 (сборка остальных продолжается для
    # диагностики, но скрипт завершится ненулевым кодом и частичный результат не публикуется).
    # Необязательные разделы (use_cases, alternatives, faq, редакционные списки) при повреждении
    # не исключают основную карточку: пишется OPTIONAL_MISSING и растёт optional_missing.
    seen = set()
    try:
        if not isinstance(raw, dict):
            raise CardDataError("item_not_object")
        _slug_val = raw.get("slug") or raw.get("id")
        if not isinstance(_slug_val, str) or not _slug_val.strip():
            raise CardDataError("missing_slug")
        slug = _slug_val.strip()
        if "/" in slug or "\\" in slug or slug in (".", ".."):
            raise CardDataError(f"invalid_slug:{slug!r}")
        facts, sources = raw.get("facts") or [], raw.get("sources") or []
        if not isinstance(facts, list) or not all(isinstance(f, dict) for f in facts):
            raise CardDataError("invalid_facts")
        if not isinstance(sources, list) or not all(isinstance(s, dict) for s in sources):
            raise CardDataError("invalid_sources")
        name = str(raw.get("name") or raw.get("itemName") or slug)
        # Ordered stages: (1) product_type -> (2) kind -> (3) price ->
        # (4) profile category -> (5) card/badges -> (6) pre-render check.
        _stage = _resolve_card_stage_fields(raw, facts)
        _ptype, _kind, price, cat = _stage["product_type"], _stage["kind"], _stage["price"], _stage["category"]
        if price not in PRICE_LBL:
            raise CardDataError(f"invalid_price:{price!r}")
        _cat_check = validate_category_for_profile(cat, STOREFRONT_TABS, stage="card")
        if STOREFRONT_TABS and not _cat_check["valid"]:
            raise CardDataError(f"category_not_in_profile:{cat!r} profile={mc_profile()}")
        lead = clean_lead(raw, facts)
        ed = raw.get("editorial") or {}
        if not isinstance(ed, dict):
            _note_optional(slug, "editorial", f"invalid_type:{type(ed).__name__}", seen)
            ed = {}
        off_url = safe_url(raw.get("url") or next((s.get("url") for s in sources if s.get("type") == "official"), ""))
        caps = [f for f in facts if f.get("category") == "capability"]
        pr_rows = [f for f in facts if f.get("category") in {"pricing", "limit"}]
        cavs = [f for f in facts if f.get("category") == "caveat"]
        _ed_pros = ed.get("pros")
        if _ed_pros is not None and not isinstance(_ed_pros, list):
            _note_optional(slug, "editorial.pros", f"invalid_type:{type(_ed_pros).__name__}", seen)
            _ed_pros = None
        _ed_cons = ed.get("tradeoffs")
        if _ed_cons is not None and not isinstance(_ed_cons, list):
            _note_optional(slug, "editorial.tradeoffs", f"invalid_type:{type(_ed_cons).__name__}", seen)
            _ed_cons = None
        # Обязательны только capability; пустые списки показываются явной меткой, а не пустым блоком.
        pros = _ed_pros or [f.get("statement") for f in caps[:3]] or ["Нет данных"]
        cons = _ed_cons or [f.get("statement") for f in (cavs + [x for x in facts if x.get("category") == "limit"])[:3]] or ["Нет данных"]
        parts = [
            f'<nav class="mc-crumb"><a href="/ru/">← Все инструменты</a><span class="mc-crumb-sep">›</span><span>{esc(CAT_LBL.get(cat, cat))}</span></nav><main>',
            f'<div class="badges"><span class="b">{esc(CAT_LBL.get(cat, cat))}</span><span class="b p-{price}">{esc(PRICE_LBL[price])}</span></div>',
            f'<h1>{esc(name)}</h1><p class="lead">{esc(lead)}</p>',
        ]
        if off_url:
            parts.append(f'<a class="btn" href="{esc(off_url)}" target="_blank" rel="noopener noreferrer">Открыть сайт сервиса →</a>')
        parts.append(
            '<div class="cols"><section class="box pros"><h3>Сильные стороны</h3><ul class="clean">'
            + "".join(f"<li>{esc(x)}</li>" for x in pros)
            + '</ul></section><section class="box cons"><h3>Ограничения и риски</h3><ul class="clean">'
            + "".join(f"<li>{esc(x)}</li>" for x in cons)
            + "</ul></section></div>"
        )
        if ed.get("verdict"):
            parts.append(f'<div class="verdict"><strong>Кому подойдёт:</strong> {esc(_fix_lead(ed["verdict"]))}</div>')
        _uc_data, _uc_status, _uc_reason = _load_use_cases_status(slug, raw.get('runId') or raw.get('run_id'))
        print(f'USE_CASES_STATUS {slug}: use_cases_status={_uc_status} use_cases_reason={_uc_reason}', file=sys.stderr)
        if _uc_status != USE_CASES_LOADED:
            _note_optional(slug, "use_cases", _uc_reason, seen)
        _uc_list = [_uc_clean(slug, x, seen) for x in _optional_list(slug, "use_cases", _uc_data.get("use_cases"), seen)]
        _sup_ucs = [x for x in _uc_list if _is_verified_use_case(x)]
        if _sup_ucs:
            parts.append('<h2>Какие задачи решает</h2><ul class="clean">' + ''.join(f'<li>{esc(x.get("problem"))}</li>' for x in _sup_ucs) + '</ul>')
            parts.append('<h2>Как это помогает</h2><ul class="clean">' + ''.join(f'<li><strong>{esc(x.get("target_user") or "")}:</strong> {esc(x.get("expected_output") or x.get("problem"))}</li>' for x in _sup_ucs) + '</ul>')
            parts.append('<h2>Как это работает по шагам</h2>' + ''.join('<ol class="clean">' + ''.join(f'<li>{esc(st)}</li>' for st in _clean_steps(x)) + '</ol>' for x in _sup_ucs))
        _par_ucs = [x for x in _uc_list if x.get('evidence_status') == 'partial']  # шаги НЕ выводятся: не подтверждены
        if _par_ucs:
            # Честная пометка: шаги частично подтверждены по документации, но не все
            # шаги workflow проверены exact_quote — показываем как сценарии, не
            # гарантию. Используется тот же exp-badge, что и для опыта пользователя.
            parts.append('<h2>Полезные сценарии</h2><div class="exp-badge">Шаги собраны по документации · не гарантия</div>' + ''.join(
                f'<h3>{esc(x.get("problem") or "")}</h3>'
                + (f'<p class="meta">{esc(x.get("target_user") or "")}: {esc(x.get("expected_output") or "")}</p>' if (x.get("target_user") or x.get("expected_output")) else '')
                for x in _par_ucs
            ))
        _alts = _optional_list(slug, "alternatives", _uc_data.get("alternatives"), seen)
        if _alts:
            parts.append('<h2>Альтернативы и сравнение</h2><ul class="clean">' + ''.join(f'<li><strong>{esc(a.get("name"))}:</strong> {esc(a.get("note") or "")}</li>' for a in _alts) + '</ul>')
        if caps:
            parts.append('<h2>Подтверждённые возможности</h2><ul class="clean">' + "".join(
                f'<li>{esc(f.get("statement"))} <span class="meta">({esc(SRC_LBL.get(f.get("sourceType") or f.get("source_type") or "official", "источник"))})</span></li>'
                for f in caps
            ) + "</ul>")
        # Тарифы и лимиты необязательны: отсутствие показываем метками «Неизвестно» / «Нет данных».
        _price_facts = [f for f in pr_rows if f.get("category") == "pricing"]
        _limit_facts = [f for f in pr_rows if f.get("category") == "limit"]
        if pr_rows:
            _rows = "".join(
                f'<tr><td>{"Лимит" if f.get("category")=="limit" else "Тариф"}</td><td>{esc(f.get("statement"))}</td><td>{esc(SRC_LBL.get(f.get("sourceType") or f.get("source_type") or "pricing", "источник"))}</td></tr>'
                for f in pr_rows
            )
            if not _price_facts:
                _rows = f'<tr><td>Тариф</td><td>{esc(PRICE_LBL[price])}</td><td>—</td></tr>' + _rows
            if not _limit_facts:
                _rows += '<tr><td>Лимит</td><td>Нет данных</td><td>—</td></tr>'
            parts.append("<h2>Тарифы и лимиты</h2><table><thead><tr><th>Тип</th><th>Условие</th><th>Источник</th></tr></thead><tbody>" + _rows + "</tbody></table>")
        else:
            parts.append(f'<h2>Тарифы и лимиты</h2><p class="meta">Тариф: {esc(PRICE_LBL[price])} · Лимиты: Нет данных</p>')
        if cavs:
            parts.append("<h2>Оговорки и отзывы пользователей</h2>")
            for f in cavs:
                tp = SRC_LBL.get(f.get("sourceType") or f.get("source_type") or "independent", "отзывы")
                dt = fact_date(f)
                u = safe_url(f.get("sourceUrl") or f.get("source_url"))
                bq = f'<blockquote>{esc(f.get("quote"))}</blockquote>' if f.get("quote") else ""
                lk = f' · <a href="{esc(u)}" target="_blank" rel="noopener noreferrer">источник</a>' if u else ""
                # A/B/C: опыт пользователя помечен отдельно от подтверждённого факта (doc §разделение факта и опыта)
                badge = '<div class="exp-badge">Опыт пользователя · не гарантия</div>' if f.get("evidenceClass") == "experience" else ""
                parts.append(f'<article class="caveat">{badge}<div>{esc(f.get("statement"))}</div>{bq}<div class="meta">{esc(tp)}{(" · " + esc(dt)) if dt else ""}{lk}</div></article>')
        _faq = _optional_faq(slug, ed.get("faq"), seen)
        if _faq:
            parts.append("<h2>Частые вопросы</h2>" + "".join(f'<details><summary>{esc(x.get("q"))}</summary><p>{esc(x.get("a"))}</p></details>' if isinstance(x, dict) else f'<p class="lead">{esc(x)}</p>' for x in _faq))
        parts.append("<h2>Первоисточники и проверка</h2>")
        if ed.get("disclosure"):
            parts.append(f'<p class="meta">{esc(ed["disclosure"])}</p>')
        parts.append('<ul class="clean">' + "".join(
            f'<li><a href="{esc(safe_url(s.get("url")))}" target="_blank" rel="noopener noreferrer">{esc(s.get("url"))}</a> <span class="meta">({esc(SRC_LBL.get(s.get("type"), s.get("type") or "источник"))})</span></li>'
            for s in sources if safe_url(s.get("url"))
        ) + "</ul></main>")
        d = out_dir / "ru" / "items" / slug
        d.mkdir(parents=True, exist_ok=True)
        _origin_ru = _site_origin()
        _item_desc = (lead[:220] if lead else f"{name} — описание в каталоге MegaCatalog")
        _item_canon = f"{_origin_ru}/ru/items/{slug}/"
        (d / "index.html").write_text(
            shell(f"{name} | MegaCatalog", "".join(parts),
                  description=_item_desc, canonical=_item_canon, og_type="article"),
            encoding="utf-8")
        cards.append((slug, name, cat, price, lead, len(facts)))
    except CardDataError as _cde:
        CARD_STATS["skipped"] += 1
        print(f"CARD_SKIPPED {_log_slug}: {type(_cde).__name__}: {_safe_msg(_cde)}", file=sys.stderr)
        continue
    except Exception as _card_exc:
        CARD_STATS["errors"] += 1
        print(f"CARD_ERROR {_log_slug}: {type(_card_exc).__name__}", file=sys.stderr)
        traceback.print_exception(type(_card_exc), _card_exc, _card_exc.__traceback__, file=sys.stderr)
        continue

# Запись диагностики отказов use-cases рядом с экспортом (не в публичный site/).
try:
    _uc_diag_p = mc_exports() / 'use-cases-diagnostics.json'
    _uc_diag_p.parent.mkdir(parents=True, exist_ok=True)
    _uc_diag_p.write_text(json.dumps({'rejected': USE_CASES_DIAGNOSTICS}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
except OSError as _diag_exc:
    print(f'USE_CASES_DIAGNOSTICS_WRITE_FAILED: {type(_diag_exc).__name__}: {_diag_exc}', file=sys.stderr)

grid = "".join(
    f'<a class="card" href="/ru/items/{esc(sl)}/" data-cat="{esc(ct)}" data-price="{esc(pr)}"><div class="badges"><span class="b">{esc(CAT_LBL.get(ct, ct))}</span><span class="b p-{pr}">{esc(PRICE_LBL[pr])}</span></div>'
    f'<div class="ct">{esc(nm)}</div><div class="cd">{esc(ld)}</div><div class="cf">Фактов: {cnt} · Подробнее →</div></a>'
    for sl, nm, ct, pr, ld, cnt in cards
)

_cat_counts = {}
for _sl, _nm, _ct, _pr, _ld, _cnt in cards:
    _cat_counts[_ct] = _cat_counts.get(_ct, 0) + 1
_cat_btns = (
    f'<button class="chip active" data-c="all">Все ({len(cards)})</button>'
    + "".join(f'<button class="chip" data-c="{esc(k)}">{esc(CAT_LBL.get(k, k))} ({n})</button>' for k, n in sorted(_cat_counts.items()))
)
_filter_js = (
    "<script>(function(){"
    "var q=document.getElementById('q'),cs=[].slice.call(document.querySelectorAll('.card')),"
    "cat='all',pr='all',cnt=document.getElementById('cnt');"
    "function go(){"
    "var s=(q&&q.value||'').toLowerCase().trim(),n=0;"
    "cs.forEach(function(c){"
    "var ok=(cat==='all'||c.dataset.cat===cat)&&(pr==='all'||c.dataset.price===pr)"
    "&&(!s||c.textContent.toLowerCase().indexOf(s)!==-1);"
    "c.style.display=ok?'flex':'none';if(ok)n++;});"
    "if(cnt)cnt.textContent='Показано: '+n+' из '+cs.length;}"
    "[].forEach.call(document.querySelectorAll('[data-c]'),function(b){"
    "b.onclick=function(){cat=b.dataset.c;"
    "[].forEach.call(document.querySelectorAll('[data-c]'),function(x){x.classList.toggle('active',x===b);});go();};});"
    "[].forEach.call(document.querySelectorAll('[data-p]'),function(b){"
    "b.onclick=function(){pr=b.dataset.p;"
    "[].forEach.call(document.querySelectorAll('[data-p]'),function(x){x.classList.toggle('active',x===b);});go();};});"
    "if(q)q.oninput=go;"
    "})();</script>"
)
_ru_title = _catalog_title("ru")
_index_desc = (_catalog_title("ru") + " — каталог с проверенными описаниями, тарифами и первоисточниками.")
_index_canon = _site_origin() + "/ru/"
(out_dir / "ru" / "index.html").write_text(
    shell(_ru_title, f'<main><h1>{esc(_ru_title)}</h1><div class="bar"><input id="q" class="q" type="search" placeholder="Поиск по названию или описанию..."><div class="chips"><button class="chip active" data-p="all">Любая цена</button><button class="chip" data-p="free">Бесплатно</button><button class="chip" data-p="freemium">Freemium</button><button class="chip" data-p="paid">Платный</button><button class="chip" data-p="unknown">Неизвестно</button></div><div class="chips">{_cat_btns}</div><p id="cnt" class="cnt">Показано: {len(cards)} из {len(cards)}</p></div><div class="grid">{grid}</div></main>{_filter_js}',
          description=_index_desc, canonical=_index_canon, og_type="website"),
    encoding="utf-8",
)
print("BUILT FULL CARDS:", len(cards), [c[0] for c in cards])
print(f"CARD_STATS built={len(cards)} skipped={CARD_STATS['skipped']} errors={CARD_STATS['errors']} optional_missing={CARD_STATS['optional_missing']}")
if CARD_STATS["errors"] > 0:
    # Неожиданные ошибки: частичная сборка не публикуется (SEO, перевод и sitemap не запускаются).
    print(f"CARD_BUILD_FAILED: errors={CARD_STATS['errors']}; частичный результат не публикуется", file=sys.stderr)
    sys.exit(1)


# MC_SEO_POST_HOOK
def _mc_write_seo_and_related():
    import datetime as _dt, html as _html, json as _json, os as _os, pathlib as _pl, re as _re
    site = mc_site()
    ds_path = mc_dataset()
    if not site.exists() or not ds_path.exists():
        return
    origin = _site_origin()
    raw = _json.loads(ds_path.read_text(encoding="utf-8"))
    rows = raw if isinstance(raw, list) else (raw.get("items") or raw.get("approved") or [])
    cards = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        sl = str(r.get("slug") or "").strip()
        if not sl:
            continue
        nm = str(r.get("name") or r.get("itemName") or sl).strip()
        cat = detect_cat(r)
        cards.append({"slug": sl, "name": nm, "cat": cat})

    rel_css = (
        '<style id="mc-related-css">'
        '.mc-rel{margin-top:28px;padding-top:20px;border-top:1px solid #25283d}'
        '.mc-rel h2{font-size:18px;margin:0 0 12px;color:#f8fafc}'
        '.mc-rel-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px}'
        '.mc-rel-link{display:block;padding:12px 14px;border-radius:12px;background:#121422;border:1px solid #25283d;color:#e2e8f0;text-decoration:none;font-size:14px;font-weight:600}'
        '.mc-rel-link:hover{border-color:#6d28d9;color:#fff}'
        '</style>'
    )
    linked = 0
    for cur in cards:
        page = site / "ru" / "items" / cur["slug"] / "index.html"
        if not page.exists():
            continue
        same = [x for x in cards if x["slug"] != cur["slug"] and x["cat"] == cur["cat"]]
        other = [x for x in cards if x["slug"] != cur["slug"] and x["cat"] != cur["cat"]]
        picks = (same + other)[:4]
        if not picks:
            continue
        items_html = "".join(
            f'<a class="mc-rel-link" href="/ru/items/{_html.escape(p["slug"])}/">{_html.escape(p["name"])} →</a>'
            for p in picks
        )
        block = f'<section id="mc-related" class="mc-rel"><h2>Похожие инструменты</h2><div class="mc-rel-grid">{items_html}</div></section>'
        txt = page.read_text(encoding="utf-8")
        txt = _re.sub(r'<style id="mc-related-css">.*?</style>', "", txt, flags=_re.S)
        txt = _re.sub(r'<section id="mc-related" class="mc-rel">.*?</section>', "", txt, flags=_re.S)
        txt = txt.replace("</head>", rel_css + "</head>", 1)
        if "</main>" in txt:
            txt = txt.replace("</main>", block + "</main>", 1)
        else:
            txt = txt.replace("</body>", block + "</body>", 1)
        page.write_text(txt, encoding="utf-8")
        linked += 1

    today = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    urls = [f"{origin}/ru/"] + [f"{origin}/ru/items/{c['slug']}/" for c in cards]
    idx_pr = ANALYTICS["indexing"].get("sitemap_priority", "1.0")
    item_pr = ANALYTICS["indexing"].get("item_priority", "0.8")
    idx_cf = ANALYTICS["indexing"].get("changefreq_index", "daily")
    item_cf = ANALYTICS["indexing"].get("changefreq_item", "weekly")
    xml_rows = (f'  <url><loc>{_html.escape(urls[0])}</loc><lastmod>{today}</lastmod>'
                f'<changefreq>{_html.escape(idx_cf)}</changefreq><priority>{_html.escape(idx_pr)}</priority></url>\n'
                + "".join(f'  <url><loc>{_html.escape(u)}</loc><lastmod>{today}</lastmod>'
                          f'<changefreq>{_html.escape(item_cf)}</changefreq><priority>{_html.escape(item_pr)}</priority></url>\n'
                          for u in urls[1:]))
    sitemap = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://sitemaps.org">\n' + xml_rows + "</urlset>\n"
    (site / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    (site / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {origin}/sitemap.xml\n",
        encoding="utf-8")
    print(f"SEO_OK: linked={linked} sitemap_urls={len(urls)} origin={origin}")

_mc_write_seo_and_related()

# MC_THEME_POST_HOOK
import pathlib as _mp, re as _mr
_mt = _mp.Path(mc_root() / 'scripts' / 'mc-theme.html').read_text(encoding='utf-8')
# Подставляем реальный аналитический скрипт из общего конфига в плейсхолдер
# общего шаблона. Конфиг общий (deploy/analytics.json), поэтому аналитика
# переносится на все каталоги автоматически — без доработки new-catalog.sh.
_analytics_html = _analytics_script() if ANALYTICS.get("enabled", True) else ""
_mt = _mt.replace("<!--MC_ANALYTICS_SCRIPT-->", _analytics_html)
for _hf in _mp.Path(mc_site()).rglob('*.html'):
    _hh = _mr.sub(r'<style id="mc-dark-theme">.*?</style>\s*(?:<script id="mc-own-boost">.*?</script>)?', '', _hf.read_text(encoding='utf-8'), flags=_mr.S).replace('{DARK_CSS}', '')
    _hf.write_text(_hh.replace('</head>', _mt + '</head>', 1), encoding='utf-8')



# MC_I18N_TEXT_TRANSLATOR
def _mc_translate_batch(texts, target_lang):
    import hashlib as _hl, json as _json, pathlib as _pl, sys as _sys
    uniq = [t for t in dict.fromkeys(texts) if t and t.strip()]
    if not uniq or target_lang == "ru":
        return {t: t for t in uniq}
    cache_p = mc_data() / "i18n-cache.json"
    cache = _json.loads(cache_p.read_text(encoding="utf-8")) if cache_p.exists() else {}
    lang_map = cache.setdefault(target_lang, {})
    missing = []
    keys = {}
    for t in uniq:
        k = _hl.sha1(t.encode("utf-8")).hexdigest()[:16]
        keys[t] = k
        if k not in lang_map:
            missing.append((k, t))
    if missing:
        _mc_root_str = str(mc_root())
        if _mc_root_str not in _sys.path:
            _sys.path.insert(0, _mc_root_str)
        from research.gemini_dispatcher import generate_content as _gen
        from scripts.pipeline_guards import parse_json_resilient as _parse
        lang_name = "Ukrainian" if target_lang == "uk" else "English"
        for i in range(0, len(missing), 15):
            chunk = missing[i:i + 15]
            payload = [{"id": k, "text": t} for k, t in chunk]
            prompt = (
                f"Translate every item text into natural {lang_name}. "
                "Keep product names, numbers, currencies, URLs, and HTML tags unchanged. "
                'Return JSON array only: [{"id":"...","text":"..."}].\n'
                + _json.dumps(payload, ensure_ascii=False)
            )
            try:
                res = _gen(prompt, temperature=0.1, max_output_tokens=4096, system_instruction="Return valid JSON array only.")
                parsed = _parse(res.get("text", ""))
                if isinstance(parsed, list):
                    for row in parsed:
                        if isinstance(row, dict) and row.get("id") and row.get("text"):
                            lang_map[str(row["id"])] = str(row["text"])
            except Exception as exc:
                print(f"I18N_WARN {target_lang}: {exc}")
        cache_p.write_text(_json.dumps(cache, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {t: lang_map.get(keys[t], t) for t in uniq}

def _mc_translate_page_text(page, lang_code):
    """Переводит русские текстовые узлы страницы одним проходом.

    Узлы собираются из исходной страницы, уникальные тексты уходят в _mc_translate_batch
    одним вызовом, результат подставляется однократной заменой. Уже переведённый текст
    повторно не отправляется и не сканируется.
    """
    import re as _re
    _pat = _re.compile(r'>([^<>]*[А-Яа-яЁё][^<>]*)<')
    _segs = []
    for _raw in _pat.findall(page):
        _s = _raw.strip()
        if _s and "{" not in _s and _s not in _segs:
            _segs.append(_s)
    if not _segs:
        return page
    _tr = _mc_translate_batch(_segs, lang_code)

    def _sub(m):
        _inner = m.group(1)
        _s = _inner.strip()
        _dst = _tr.get(_s, _s) if "{" not in _s else _s
        if not _dst or _dst == _s:
            return m.group(0)
        return ">" + _inner.replace(_s, _dst, 1) + "<"

    return _pat.sub(_sub, page)

# MC_I18N_POST_HOOK
def _mc_build_i18n():
    import datetime as _dt, html as _html, os as _os, pathlib as _pl, re as _re
    site = mc_site()
    ru_dir = site / "ru"
    if not ru_dir.exists():
        return
    origin = _site_origin()

    uk_map = [
        ('lang="ru"', 'lang="uk"'),
        (_catalog_title("ru"), _catalog_title("uk")),
        ("Любая цена", "Будь-яка ціна"),
        ("Бесплатно", "Безкоштовно"),
        ("Платный", "Платний"),
        ("Все (", "Усі ("),
        ("AI-аватары и генерация", "AI-аватари та генерація"),
        ("Субтитры и транскрибация", "Субтитри та транскрибація"),
        ("Видеомонтаж", "Відеомонтаж"),
        ("Shorts и нарезка", "Shorts та нарізка"),
        ("Telegram-боты", "Telegram-боти"),
        ("Озвучка и дубляж", "Озвучка та дубляж"),
        # Декларативные вкладки профиля (storefront.tabs)
        ("Приложения и платформы", "Застосунки та платформи"),
        ("Образование и обучение", "Освіта та навчання"),
        ("Аудиосказки и контент", "Аудіосказки та контент"),
        ("Родительский контроль", "Родительський контроль"),
        ("Подписки и боксы", "Підписки та бокси"),
        ("Игрушки и товары", "Іграшки та товари"),
        ("Семейные сервисы", "Сімейні сервіси"),
        ("Показано:", "Показано:"),
        (" из ", " із "),
        ("Фактов:", "Фактів:"),
        ("Подробнее →", "Детальніше →"),
        ("Похожие инструменты", "Схожі інструменти"),
        ("Опыт пользователя · не гарантия", "Досвід користувача · не гарантія"),
        ("Полезные сценарии", "Корисні сценарії"),
        ("Шаги собраны по документации · не гарантия", "Шаги зібрані за документацією · не гарантія"),
        ("Кому подойдёт:", "Кому підійде:"),
        ("★ Закреплено · Лучший продукт", "★ Закріплено · Найкращий продукт"),
        ("Поиск", "Пошук"),
        ("/ru/", "/uk/"),
    ]
    en_map = [
        ('lang="ru"', 'lang="en"'),
        (_catalog_title("ru"), _catalog_title("en")),
        ("Любая цена", "Any price"),
        ("Бесплатно", "Free"),
        ("Платный", "Paid"),
        ("Все (", "All ("),
        ("AI-аватары и генерация", "AI Avatars & Video"),
        ("Субтитры и транскрибация", "Captions & Transcription"),
        ("Видеомонтаж", "Video Editing"),
        ("Shorts и нарезка", "Shorts & Clipping"),
        ("Telegram-боты", "Telegram Bots"),
        ("Озвучка и дубляж", "Voice & Dubbing"),
        # Декларативные вкладки профиля (storefront.tabs)
        ("Приложения и платформы", "Apps & Platforms"),
        ("Образование и обучение", "Education & Learning"),
        ("Аудиосказки и контент", "Audio Stories & Content"),
        ("Родительский контроль", "Parental Control"),
        ("Подписки и боксы", "Subscriptions & Boxes"),
        ("Игрушки и товары", "Toys & Goods"),
        ("Семейные сервисы", "Family Services"),
        ("Показано:", "Showing:"),
        (" из ", " of "),
        ("Фактов:", "Facts:"),
        ("Подробнее →", "Details →"),
        ("Похожие инструменты", "Related Tools"),
        ("Опыт пользователя · не гарантия", "User experience · not a guarantee"),
        ("Полезные сценарии", "Practical Scenarios"),
        ("Шаги собраны по документации · не гарантия", "Steps compiled from documentation · not a guarantee"),
        ("Кому подойдёт:", "Best for:"),
        ("★ Закреплено · Лучший продукт", "★ Pinned · Top Pick"),
        ("Поиск", "Search"),
        ("/ru/", "/en/"),
    ]

    nav_css = (
        '<style id="mc-lang-css">'
        '.mc-lang{display:inline-flex;gap:6px;margin:8px 0 12px}'
        '.mc-lang a{padding:4px 10px;border-radius:999px;border:1px solid #2b2f47;background:#151829;color:#cbd5e1;text-decoration:none;font-size:12px;font-weight:600}'
        '.mc-lang a.mc-lang-on{background:#6d28d9;border-color:#7c3aed;color:#fff}'
        '</style>'
    )

    rel_paths = [p.relative_to(ru_dir) for p in sorted(ru_dir.rglob("index.html"))]
    all_urls = []
    for rel in rel_paths:
        suffix = "" if str(rel.parent) == "." else str(rel.parent).replace("\\", "/") + "/"
        ru_url = f"{origin}/ru/{suffix}"
        uk_url = f"{origin}/uk/{suffix}"
        en_url = f"{origin}/en/{suffix}"
        all_urls.extend([ru_url, uk_url, en_url])

        hreflang = (
            f'<link rel="alternate" hreflang="ru" href="{_html.escape(ru_url)}">'
            f'<link rel="alternate" hreflang="uk" href="{_html.escape(uk_url)}">'
            f'<link rel="alternate" hreflang="en" href="{_html.escape(en_url)}">'
            f'<link rel="alternate" hreflang="x-default" href="{_html.escape(ru_url)}">'
        )
        base_ru = (ru_dir / rel).read_text(encoding="utf-8")
        base_ru = _re.sub(r'<link rel="alternate" hreflang="[^"]+" href="[^"]+">', "", base_ru)
        base_ru = _re.sub(r'<style id="mc-lang-css">.*?</style>', "", base_ru, flags=_re.S)
        base_ru = _re.sub(r'<nav class="mc-lang">.*?</nav>', "", base_ru, flags=_re.S)

        for lang_code, repls in (("ru", []), ("uk", uk_map), ("en", en_map)):
            out_file = site / lang_code / rel
            out_file.parent.mkdir(parents=True, exist_ok=True)
            page = base_ru
            for old_s, new_s in repls:
                page = page.replace(old_s, new_s)
            if lang_code in ("uk", "en"):
                # Один проход: каждый текстовый узел переводится ровно один раз (см. _mc_translate_page_text).
                page = _mc_translate_page_text(page, lang_code)
            sw = (
                '<nav class="mc-lang">'
                f'<a class="{"mc-lang-on" if lang_code == "ru" else ""}" href="/ru/{suffix}">RU</a>'
                f'<a class="{"mc-lang-on" if lang_code == "uk" else ""}" href="/uk/{suffix}">UA</a>'
                f'<a class="{"mc-lang-on" if lang_code == "en" else ""}" href="/en/{suffix}">EN</a>'
                '</nav>'
            )
            page = page.replace("</head>", nav_css + hreflang + "</head>", 1)
            page = _re.sub(r'(<body[^>]*>)', r'\1' + sw, page, count=1)
            out_file.write_text(page, encoding="utf-8")

    # D.2: корневой index.html — копируем ru/index.html, чтобы домен
    # отображал русскую витрину по корню (редирект / -> /ru/ уже есть в
    # vercel.json, но корневой index.html нужен как запасной вариант и для
    # предпросмотра).
    _ru_idx = ru_dir / "index.html"
    if _ru_idx.exists():
        _root_idx = site / "index.html"
        _root_idx.parent.mkdir(parents=True, exist_ok=True)
        _root_idx.write_text(_ru_idx.read_text(encoding="utf-8"), encoding="utf-8")
        print("I18N_ROOT_INDEX: copied ru/index.html -> site-live/index.html")

    today = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    idx_pr = ANALYTICS["indexing"].get("sitemap_priority", "1.0")
    item_pr = ANALYTICS["indexing"].get("item_priority", "0.8")
    idx_cf = ANALYTICS["indexing"].get("changefreq_index", "daily")
    item_cf = ANALYTICS["indexing"].get("changefreq_item", "weekly")
    xml_rows = ""
    for u in all_urls:
        is_index = u.rstrip("/").endswith("/ru") or u.rstrip("/").endswith("/uk") or u.rstrip("/").endswith("/en")
        pr = idx_pr if is_index else item_pr
        cf = idx_cf if is_index else item_cf
        xml_rows += (f'  <url><loc>{_html.escape(u)}</loc><lastmod>{today}</lastmod>'
                     f'<changefreq>{_html.escape(cf)}</changefreq><priority>{_html.escape(pr)}</priority></url>\n')
    sitemap = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://sitemaps.org">\n' + xml_rows + "</urlset>\n"
    (site / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    print(f"I18N_OK: langs=ru,uk,en pages_per_lang={len(rel_paths)} sitemap_urls={len(all_urls)}")

_mc_build_i18n()

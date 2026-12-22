from scripts.paths_cfg import mc_data, mc_root
import html, json, pathlib, re, shutil

root = mc_root()
ds = json.loads((root / "data" / "exports" / "auto-approved-dataset.json").read_text(encoding="utf-8"))
out_dir = root / "data" / "exports" / "site-live"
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
PRICE_LBL = {"free": "Бесплатно", "freemium": "Freemium", "paid": "Платный"}
SRC_LBL = {
    "official": "официальный сайт",
    "pricing": "страница тарифов",
    "docs": "документация",
    "independent": "независимые отзывы",
    "community": "сообщество",
}

def detect_cat(raw):
    explicit = re.sub(r'[^a-z0-9-]+', '-', str(raw.get('category') or '').strip().lower()).strip('-')
    if explicit and explicit not in {'general', 'other', 'saas', 'tool', 'ai'}:
        lbl = str(raw.get('categoryLabel') or '').strip()
        if explicit not in CAT_LBL:
            CAT_LBL[explicit] = lbl or explicit.replace('-', ' ').title()
        return explicit
    slug = str(raw.get('slug') or '').lower()
    caps = ' '.join(
        f"{f.get('statement', '')} {f.get('quote', '')}"
        for f in (raw.get('facts') or [])
        if f.get('category') == 'capability'
    ).lower()
    blob = f'{slug} {caps}'
    if 'telegram' in blob or 't.me/' in blob or 'koshorts' in slug:
        return 'telegram'
    rules = [
        ('avatars', ('avatar', 'lip-sync', 'lipsync', 'аватар')),
        ('voice', ('voice clon', 'text to speech', 'text-to-speech', 'tts', 'dubbing', 'клонирован', 'озвуч')),
        ('captions', ('subtitle', 'caption', 'transcrib', 'субтитр', 'транскриб')),
        ('editing', ('timeline', 'non-linear', 'color grading', 'open-source', 'таймлайн', 'монтаж')),
    ]
    best_cat, best_hits = 'shorts', 0
    for key, kws in rules:
        hits = sum(blob.count(kw) for kw in kws)
        if hits > best_hits:
            best_cat, best_hits = key, hits
    return best_cat

def detect_price(raw, facts):
    s = str(raw.get("slug") or "").lower()
    blob = " ".join(f"{f.get('statement','')} {f.get('quote','')}" for f in facts).lower()
    if s == "shotcut" or (re.search(r"open[- ]source|открытым исходным кодом", blob) and not re.search(r"\$\s*[1-9]", blob)):
        return "free"
    if re.search(r"free plan|start for free|\$0\b|бесплатн\w* (тариф|режим|верси|старт|10 видео)", blob):
        return "freemium"
    return "paid"

def clean_lead(raw, facts):
    lead = str((raw.get("editorial") or {}).get("lead") or raw.get("summary") or "").strip()
    if lead and "позиция каталога" not in lead.lower():
        return lead
    return str(next((f.get("statement") for f in facts if f.get("category") == "capability"), facts[0].get("statement") if facts else "")).strip()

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
    ".p-free{background:#dcfce7;color:#166534}.p-freemium{background:#fef3c7;color:#92400e}.p-paid{background:#fee2e2;color:#991b1b}"
    ".btn{display:inline-block;margin:6px 0 4px;padding:9px 16px;border-radius:9px;background:#1d4ed8;color:#fff;text-decoration:none;font-size:14px;font-weight:600}"
    ".cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;margin-top:14px}"
    ".box{padding:16px;border-radius:12px;border:1px solid #e2e8f0}.pros{background:#f0fdf4;border-color:#bbf7d0}.cons{background:#fef2f2;border-color:#fecaca}"
    ".verdict{margin-top:12px;padding:14px 16px;border-radius:12px;background:#eff6ff;border:1px solid #bfdbfe;font-size:14.5px}"
    "ul.clean{margin:0;padding-left:18px;display:flex;flex-direction:column;gap:7px;font-size:14.5px}.meta{color:#64748b;font-size:12px}"
    "table{width:100%;border-collapse:collapse;margin-top:8px;font-size:14px}th,td{text-align:left;padding:9px 10px;border-bottom:1px solid #e2e8f0;vertical-align:top}"
    "th{background:#f8fafc;font-size:12px;text-transform:uppercase;color:#475569}"
    ".caveat{padding:12px 14px;border-radius:10px;border:1px solid #fed7aa;background:#fff7ed;margin-bottom:10px}"
    ".caveat blockquote{margin:6px 0 4px;padding-left:10px;border-left:3px solid #fb923c;color:#475569;font-size:13px}"
    "details{border:1px solid #e2e8f0;border-radius:10px;padding:10px 14px;margin-bottom:8px;background:#f8fafc}summary{cursor:pointer;font-weight:600}"
    ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px;margin-top:16px}"
    ".card{display:flex;flex-direction:column;padding:16px;border:1px solid #e2e8f0;border-radius:12px;background:#fff;color:#0f172a;text-decoration:none}"
    ".ct{font-weight:700;font-size:17px;margin:8px 0 6px}.cd{font-size:13.5px;color:#475569;margin-bottom:10px;flex:1}.cf{font-size:12.5px;font-weight:600;color:#1d4ed8}"
)

def shell(title, body):
    return f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title><style>{CSS}</style></head><body><div class="wrap">{body}</div></body></html>'

import os as _os
def _load_use_cases(sl):
    rd = mc_data() / 'research' / sl / 'gemini-runs'
    if not rd.exists():
        return {'use_cases': [], 'alternatives': []}
    runs = sorted(x for x in rd.iterdir() if (x / 'use-cases.json').exists())
    return json.loads((runs[-1] / 'use-cases.json').read_text(encoding='utf-8')) if runs else {'use_cases': [], 'alternatives': []}

cards = []
for raw in ds.get("items") or []:
    facts, sources = raw.get("facts") or [], raw.get("sources") or []
    slug = str(raw.get("slug") or raw.get("id"))
    name = str(raw.get("name") or raw.get("itemName") or slug)
    cat, price, lead = detect_cat(raw), detect_price(raw, facts), clean_lead(raw, facts)
    ed = raw.get("editorial") or {}
    off_url = safe_url(raw.get("url") or next((s.get("url") for s in sources if s.get("type") == "official"), ""))
    caps = [f for f in facts if f.get("category") == "capability"]
    pr_rows = [f for f in facts if f.get("category") in {"pricing", "limit"}]
    cavs = [f for f in facts if f.get("category") == "caveat"]
    pros = ed.get("pros") or [f.get("statement") for f in caps[:3]]
    cons = ed.get("tradeoffs") or [f.get("statement") for f in (cavs + [x for x in facts if x.get("category") == "limit"])[:3]]
    parts = [
        '<nav><a href="/ru/">← Все инструменты</a></nav><main>',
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
        parts.append(f'<div class="verdict"><strong>Кому подойдёт:</strong> {esc(ed["verdict"])}</div>')
    _uc_data = _load_use_cases(slug)
    _sup_ucs = [x for x in (_uc_data.get('use_cases') or []) if x.get('evidence_status') == 'supported']
    if _sup_ucs:
        parts.append('<h2>Какие задачи решает</h2><ul class="clean">' + ''.join(f'<li>{esc(x.get("problem"))}</li>' for x in _sup_ucs) + '</ul>')
        parts.append('<h2>Практические сценарии использования</h2><ul class="clean">' + ''.join(f'<li><strong>{esc(x.get("target_user") or "")}:</strong> {esc(x.get("expected_output") or x.get("problem"))}</li>' for x in _sup_ucs) + '</ul>')
        parts.append('<h2>Пошаговые рабочие процессы</h2>' + ''.join('<ol class="clean">' + ''.join(f'<li>{esc(st)}</li>' for st in (x.get('workflow') or [])) + '</ol>' for x in _sup_ucs))
    _alts = _uc_data.get('alternatives') or []
    if _alts:
        parts.append('<h2>Альтернативы и сравнение</h2><ul class="clean">' + ''.join(f'<li><strong>{esc(a.get("name"))}:</strong> {esc(a.get("note") or "")}</li>' for a in _alts) + '</ul>')
    if ed.get('verdict'):
        parts.append('<h2>Практический вывод</h2><div class="verdict">{esc(ed["verdict"])}</div>')
    if caps:
        parts.append('<h2>Подтверждённые возможности</h2><ul class="clean">' + "".join(
            f'<li>{esc(f.get("statement"))} <span class="meta">({esc(SRC_LBL.get(f.get("sourceType") or f.get("source_type") or "official", "источник"))})</span></li>'
            for f in caps
        ) + "</ul>")
    if pr_rows:
        parts.append("<h2>Тарифы и лимиты</h2><table><thead><tr><th>Тип</th><th>Условие</th><th>Источник</th></tr></thead><tbody>" + "".join(
            f'<tr><td>{"Лимит" if f.get("category")=="limit" else "Тариф"}</td><td>{esc(f.get("statement"))}</td><td>{esc(SRC_LBL.get(f.get("sourceType") or f.get("source_type") or "pricing", "источник"))}</td></tr>'
            for f in pr_rows
        ) + "</tbody></table>")
    if cavs:
        parts.append("<h2>Оговорки и отзывы пользователей</h2>")
        for f in cavs:
            tp = SRC_LBL.get(f.get("sourceType") or f.get("source_type") or "independent", "отзывы")
            dt = fact_date(f)
            u = safe_url(f.get("sourceUrl") or f.get("source_url"))
            bq = f'<blockquote>{esc(f.get("quote"))}</blockquote>' if f.get("quote") else ""
            lk = f' · <a href="{esc(u)}" target="_blank" rel="noopener noreferrer">источник</a>' if u else ""
            parts.append(f'<article class="caveat"><div>{esc(f.get("statement"))}</div>{bq}<div class="meta">{esc(tp)}{(" · " + esc(dt)) if dt else ""}{lk}</div></article>')
    if ed.get("faq"):
        parts.append("<h2>Частые вопросы</h2>" + "".join(f'<details><summary>{esc(x.get("q"))}</summary><p>{esc(x.get("a"))}</p></details>' if isinstance(x, dict) else f'<p class="lead">{esc(x)}</p>' for x in ed["faq"]))
    parts.append("<h2>Первоисточники и проверка</h2>")
    if ed.get("disclosure"):
        parts.append(f'<p class="meta">{esc(ed["disclosure"])}</p>')
    parts.append('<ul class="clean">' + "".join(
        f'<li><a href="{esc(safe_url(s.get("url")))}" target="_blank" rel="noopener noreferrer">{esc(s.get("url"))}</a> <span class="meta">({esc(SRC_LBL.get(s.get("type"), s.get("type") or "источник"))})</span></li>'
        for s in sources if safe_url(s.get("url"))
    ) + "</ul></main>")
    d = out_dir / "ru" / "items" / slug
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text(shell(f"{name} | MegaCatalog", "".join(parts)), encoding="utf-8")
    cards.append((slug, name, cat, price, lead, len(facts)))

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
(out_dir / "ru" / "index.html").write_text(
    shell("MegaCatalog — каталог AI-инструментов", f'<main><h1>MegaCatalog — каталог AI-инструментов</h1><div class="bar"><input id="q" class="q" type="search" placeholder="Поиск по названию или описанию..."><div class="chips"><button class="chip active" data-p="all">Любая цена</button><button class="chip" data-p="free">Бесплатно</button><button class="chip" data-p="freemium">Freemium</button><button class="chip" data-p="paid">Платный</button></div><div class="chips">{_cat_btns}</div><p id="cnt" class="cnt">Показано: {len(cards)} из {len(cards)}</p></div><div class="grid">{grid}</div></main>{_filter_js}'),
    encoding="utf-8",
)
print("BUILT FULL CARDS:", len(cards), [c[0] for c in cards])

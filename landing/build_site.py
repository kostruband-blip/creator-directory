#!/usr/bin/env python3
"""Landing page with every product: build the static pages from content.json.

    python3 build_site.py           # write the pages
    python3 build_site.py --check   # exit 1 if the committed pages differ from a fresh build

Pages (relative links, open without a server or build step):
    index.html kids.html tools.html wedding.html          Russian
    uk/...  en/...                                         Ukrainian, English
plus 404.html, robots.txt and (once site.json has site_url) sitemap.xml.
No external requests except Yandex Metrika, and only when site.json has metrika_id (the catalog publisher
creates the counter and rebuilds the pages). Product links get utm_* tags so the product's own counter sees
that the visitor came from this landing.
"""
import html
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
PAGES = ("index", "kids", "tools", "wedding")
HTML_LANG = {"ru": "ru", "uk": "uk", "en": "en"}
LANG_LABEL = {"ru": "RU", "uk": "UA", "en": "EN"}


def load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


def esc(s):
    return html.escape(str(s), quote=True)


def prefix(lang):
    return "" if lang == "ru" else lang + "/"


def rel(from_lang, to_lang, page):
    if from_lang == to_lang:
        return page + ".html"
    up = "" if from_lang == "ru" else "../"
    return up + prefix(to_lang) + page + ".html"


def text_on(color):
    """Dark or light text on a product colour (WCAG relative luminance)."""
    c = color.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))

    def lin(v):
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    lum = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
    return "#0c0d18" if lum > 0.32 else "#ffffff"


def tagged(url, campaign):
    if not url or "//t.me/" in url or "youtube.com/" in url:
        return url
    parts = urllib.parse.urlsplit(url)
    q = urllib.parse.parse_qsl(parts.query)
    q += [("utm_source", "landing"), ("utm_medium", "referral"), ("utm_campaign", campaign)]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urllib.parse.urlencode(q), parts.fragment))


def metrika(mid):
    if not (mid and str(mid).isdigit()):
        return ""
    mid = str(mid)
    return ("<script>(function(m,e,t,r,i,k,a){m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};"
            "m[i].l=1*new Date();k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,"
            "a.parentNode.insertBefore(k,a)})(window,document,'script','https://mc.yandex.ru/metrika/tag.js','ym');"
            "ym(%s,'init',{clickmap:true,trackLinks:true,accurateTrackBounce:true,webvisor:false});</script>"
            "<noscript><div><img src=\"https://mc.yandex.ru/watch/%s\" style=\"position:absolute;left:-9999px\" alt=\"\">"
            "</div></noscript>" % (mid, mid))


FAVICON = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
           "%3Cpath d='M0 0h16v32H0z' fill='%238b78d8'/%3E%3Cpath d='M16 0h16v32H16z' fill='%23ff6b4a'/%3E%3C/svg%3E")

CSS = """
*{box-sizing:border-box}
html,body{margin:0;background:#0c0d18;color:#eef0ff;font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-text-size-adjust:100%}
a{color:inherit}
.vh{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.langs{position:absolute;top:50%;right:14px;transform:translateY(-50%);display:flex;gap:6px;z-index:5}
.yt{position:relative;display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:10px 18px;min-height:104px;padding:18px 190px;background:linear-gradient(90deg,#1d0c12,#2a0f16 50%,#1d0c12);border-bottom:1px solid #3a1b24}
.yt-text{display:flex;align-items:center;gap:12px;margin:0;font-size:21px;font-weight:700}
.yt-ico{flex:none}
.yt-actions{display:flex;gap:10px}
.yt-btn,.yt-sub{display:inline-flex;align-items:center;justify-content:center;min-height:54px;padding:0 26px;border-radius:14px;font-weight:700;font-size:17px;text-decoration:none;white-space:nowrap}
.yt-btn{background:#ff0033;color:#fff}
.yt-sub{border:1px solid #eef0ff;color:#eef0ff}
.yt-btn:hover,.yt-sub:hover{filter:brightness(1.12)}
.screen{display:flex;flex-direction:column;min-height:100vh;min-height:100svh}
.screen main{flex:1;display:flex;flex-direction:column}
.langs a{display:inline-flex;align-items:center;justify-content:center;min-width:44px;min-height:44px;padding:0 12px;border:1px solid #33375c;border-radius:999px;font-size:13px;font-weight:600;text-decoration:none;color:#a8adcf;background:rgba(12,13,24,.55)}
.langs a[aria-current=page]{background:#eef0ff;color:#0c0d18;border-color:#eef0ff}
.split{position:relative;flex:1;display:grid;grid-template-columns:1fr 1fr}
.half{position:relative;display:flex;align-items:center;justify-content:center;padding:clamp(28px,5vw,76px);text-decoration:none;cursor:pointer;transition:filter .2s}
.half:hover,.half:focus-visible{filter:brightness(1.12)}
.half:focus-visible{outline:3px solid #eef0ff;outline-offset:-6px}
.kids{background:radial-gradient(circle at 30% 30%,#2b2352,#12121f 75%);--accent:#8b78d8}
.tools{background:radial-gradient(circle at 70% 30%,#3c1b1c,#12121f 75%);--accent:#ff6b4a;border-left:1px solid #2a2d4a}
.inner{width:100%;max-width:30em}
.badge{display:inline-block;padding:6px 12px;border-radius:999px;font-size:13px;font-weight:600;color:var(--accent);border:1px solid var(--accent)}
.half h2{font-size:clamp(26px,3.4vw,46px);line-height:1.08;letter-spacing:-.02em;margin:16px 0 12px}
.half p{color:#a8adcf;font-size:17px;line-height:1.5;margin:0 0 16px}
.points{list-style:none;margin:0 0 18px;padding:0}
.points li{position:relative;padding-left:20px;margin:7px 0;font-size:16px}
.points li:before{content:"";position:absolute;left:2px;top:.5em;width:8px;height:8px;border-radius:50%;background:var(--accent)}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 22px;padding:0;list-style:none}
.chips li{padding:6px 12px;border:1px solid #33375c;border-radius:999px;font-size:13px;color:#eef0ff}
.btn{display:inline-flex;align-items:center;justify-content:center;min-height:48px;padding:0 22px;border-radius:14px;background:var(--accent);color:#0c0d18;font-weight:700;font-size:16px;text-decoration:none}
.foot{position:absolute;left:0;right:0;bottom:10px;text-align:center;z-index:4}
.foot a{display:inline-flex;align-items:center;min-height:44px;padding:0 14px;font-size:13px;color:#a8adcf;text-decoration:none}
.foot a:hover{color:#eef0ff;text-decoration:underline}
.page{max-width:1100px;margin:0 auto;padding:22px clamp(16px,4vw,40px) 60px}
.top{display:flex;align-items:center;min-height:44px}
.back{display:inline-flex;align-items:center;min-height:44px;color:#a8adcf;text-decoration:none;font-size:15px}
.back:hover{color:#eef0ff}
.page h1{font-size:clamp(28px,4vw,44px);line-height:1.1;letter-spacing:-.02em;margin:22px 0 8px;border-bottom:3px solid var(--accent);display:inline-block;padding-bottom:8px}
.page h2{font-size:15px;text-transform:uppercase;letter-spacing:.06em;color:#a8adcf;margin:34px 0 14px;font-weight:600}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}
.card{position:relative;display:flex;flex-direction:column;gap:10px;padding:20px 20px 20px 25px;border-radius:16px;background:#151628;border:1px solid #23264a;overflow:hidden}
.card:before{content:"";position:absolute;left:0;top:0;bottom:0;width:5px;background:var(--c)}
.card h3{margin:0;font-size:20px}
.cap{margin:0;color:#a8adcf;font-size:15px;line-height:1.4}
.age{align-self:flex-start;padding:4px 10px;border:1px solid #33375c;border-radius:999px;font-size:13px}
.card .act{margin-top:auto;padding-top:6px}
.card .btn{background:var(--c);color:var(--t)}
.note{display:inline-flex;align-items:center;min-height:48px;color:#a8adcf;font-size:15px}
.soon{display:inline-block;padding:4px 10px;border-radius:999px;background:#2a2d4a;font-size:13px;margin-left:8px;vertical-align:middle}
.also{margin-top:42px}
.also a{display:inline-flex;align-items:center;min-height:44px;color:#a8adcf;text-decoration:none}
.also a:hover{color:#eef0ff;text-decoration:underline}
@media (max-width:1100px){
 .yt{justify-content:flex-start;padding:16px 190px 16px 20px}
}
@media (max-width:900px){
 .half{padding:28px 24px 64px}
 .half p{font-size:15px}
 .points li{font-size:15px}
 .chips{display:none}
}
@media (max-width:640px) and (max-height:760px){
 .half p{display:none}
}
@media (max-width:640px){
 .yt{display:grid;grid-template-columns:1fr auto;grid-template-areas:"text langs" "act act";gap:12px;padding:14px 14px 16px;min-height:0}
 .yt-text{grid-area:text;font-size:17px;gap:10px}
 .yt-actions{grid-area:act}
 .yt-btn,.yt-sub{min-height:50px;padding:0 12px;font-size:15px}
 .yt-btn{flex:1;min-width:0}
 .langs{grid-area:langs;position:static;transform:none}
 .langs a{min-width:40px;padding:0 9px}
 .split{grid-template-columns:1fr;grid-template-rows:1fr 1fr}
 .half{padding:18px 20px}
 .tools{border-left:0;border-top:1px solid #2a2d4a;padding-bottom:64px}
 .half h2{margin:12px 0 8px}
 .half p{font-size:15px;margin-bottom:10px}
 .points{margin-bottom:14px}
 .points li{font-size:15px;margin:4px 0}
 .chips{display:none}
 .top{padding-top:4px}
}
"""


def head(lang, page, title, desc, site, cfg):
    url = site.rstrip("/") + "/" + prefix(lang) + ("" if page == "index" else page + ".html") if site else ""
    out = ["<!doctype html>", '<html lang="%s">' % HTML_LANG[lang], "<head>", '<meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">',
           "<title>%s</title>" % esc(title), '<meta name="description" content="%s">' % esc(desc),
           '<meta name="theme-color" content="#0c0d18">', '<link rel="icon" href="%s">' % FAVICON,
           '<meta property="og:type" content="website">', '<meta property="og:title" content="%s">' % esc(title),
           '<meta property="og:description" content="%s">' % esc(desc)]
    if site:
        out.append('<link rel="canonical" href="%s">' % esc(url))
        out.append('<meta property="og:url" content="%s">' % esc(url))
        for l in ("ru", "uk", "en"):
            u = site.rstrip("/") + "/" + prefix(l) + ("" if page == "index" else page + ".html")
            out.append('<link rel="alternate" hreflang="%s" href="%s">' % (l, esc(u)))
        out.append('<link rel="alternate" hreflang="x-default" href="%s">' % esc(
            site.rstrip("/") + "/" + ("" if page == "index" else page + ".html")))
    out += ["<style>%s</style>" % " ".join(x.strip() for x in CSS.strip().splitlines()), "</head>"]
    return "\n".join(out)


def langs_nav(lang, page, label):
    links = []
    for l in ("ru", "uk", "en"):
        cur = ' aria-current="page"' if l == lang else ""
        links.append('<a href="%s" hreflang="%s" lang="%s"%s onclick="document.cookie=\'cd_lang=%s;path=/;'
                     'max-age=31536000;samesite=lax\'">%s</a>' % (rel(lang, l, page), l, l, cur, l, LANG_LABEL[l]))
    return '<nav class="langs" aria-label="%s">%s</nav>' % (esc(label), "".join(links))


PLAY = ('<svg class="yt-ico" viewBox="0 0 28 20" width="38" height="27" aria-hidden="true">'
        '<rect width="28" height="20" rx="5" fill="#ff0033"/><path d="M11 5.5v9l8-4.5z" fill="#fff"/></svg>')


def yt_bar(c, lang, page, label):
    y = c["youtube"]
    return ('<header class="yt">\n<p class="yt-text">%s<span>%s</span></p>\n<div class="yt-actions">'
            '<a class="yt-btn" href="%s" target="_blank" rel="noopener">%s</a>'
            '<a class="yt-sub" href="%s" target="_blank" rel="noopener">%s</a></div>\n%s\n</header>' % (
                PLAY, esc(y["text"][lang]), esc(y["url"]), esc(y["watch"][lang]), esc(y["subscribe_url"]),
                esc(y["subscribe"][lang]), langs_nav(lang, page, label)))


def chips(section, lang):
    names = [p["name"] for g in section["groups"] for p in g["products"]]
    return '<ul class="chips">%s</ul>' % "".join("<li>%s</li>" % esc(n) for n in names)


def home(c, lang, site, cfg):
    h, ui = c["home"][lang], c["ui"][lang]
    halves = []
    for key in ("kids", "tools"):
        t = h[key]
        halves.append(
            '<a class="half %s" href="%s">\n<div class="inner">\n<span class="badge">%s</span>\n<h2>%s</h2>\n<p>%s</p>\n'
            '<ul class="points">%s</ul>\n%s\n<span class="btn">%s</span>\n</div>\n</a>' % (
                key, rel(lang, lang, key), esc(t["badge"]), esc(t["heading"]), esc(t["text"]),
                "".join("<li>%s</li>" % esc(p) for p in t["points"]), chips(c["sections"][key], lang), esc(t["button"])))
    body = ["<body>", '<div class="screen">', yt_bar(c, lang, "index", ui["lang_label"]), "<main>",
            '<h1 class="vh">%s</h1>' % esc(h["title"]), '<div class="split">', halves[0], halves[1],
            '<div class="foot"><a href="%s">%s</a></div>' % (rel(lang, lang, "wedding"), esc(h["wedding_link"])),
            "</div>", "</main>", "</div>", metrika(cfg.get("metrika_id")), "</body>", "</html>"]
    return head(lang, "index", h["title"], h["description"], site, cfg) + "\n" + "\n".join(x for x in body if x) + "\n"


def card(p, lang, ui, campaign):
    age = '<span class="age">%s</span>' % esc(ui["age"].format(a=p["ages"])) if p.get("ages") else ""
    soon = ""
    if p["status"] == "ready" and p.get("url"):
        act = '<a class="btn" href="%s" target="_blank" rel="noopener">%s</a>' % (esc(tagged(p["url"], campaign)), esc(ui["open"]))
    elif p["status"] == "draft":
        soon = '<span class="soon">%s</span>' % esc(ui["soon"])
        act = '<span class="note">%s</span>' % esc(ui["soon"])
    elif p.get("request_url"):
        act = '<a class="btn" href="%s" target="_blank" rel="noopener">%s</a>' % (esc(tagged(p["request_url"], campaign)), esc(ui["request"]))
    else:
        act = '<span class="note">%s</span>' % esc(ui["on_request"])
    return ('<article class="card" style="--c:%s;--t:%s">\n<h3>%s%s</h3>\n<p class="cap">%s</p>\n%s\n<div class="act">%s</div>\n</article>'
            % (p["color"], text_on(p["color"]), esc(p["name"]), soon, esc(p["caption"][lang]), age, act))


def section_page(c, key, lang, site, cfg):
    s, ui = c["sections"][key], c["ui"][lang]
    title = s["title"][lang]
    names = ", ".join(p["name"] for g in s["groups"] for p in g["products"])
    body = ["<body>", yt_bar(c, lang, key, ui["lang_label"]), '<main class="page" style="--accent:%s">' % s["accent"],
            '<div class="top"><a class="back" href="%s">%s</a></div>' % (rel(lang, lang, "index"), esc(ui["back"])),
            "<h1>%s</h1>" % esc(title)]
    for g in s["groups"]:
        if g.get("title"):
            body.append("<h2>%s</h2>" % esc(g["title"][lang]))
        body.append('<div class="cards">\n%s\n</div>' % "\n".join(card(p, lang, ui, key) for p in g["products"]))
    other = {"kids": "tools", "tools": "kids", "wedding": "kids"}[key]
    body.append('<p class="also"><a href="%s">%s →</a></p>' % (rel(lang, lang, other), esc(c["sections"][other]["title"][lang])))
    body += ["</main>", metrika(cfg.get("metrika_id")), "</body>", "</html>"]
    return head(lang, key, "%s — %s" % (title, names), "%s: %s." % (title, names), site, cfg) + "\n" + \
        "\n".join(x for x in body if x) + "\n"


NOT_FOUND = """<!doctype html>
<html lang="ru">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>404</title><meta name="robots" content="noindex"><link rel="icon" href="%s">
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0c0d18;color:#eef0ff;font-family:system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;text-align:center}a{display:inline-flex;align-items:center;min-height:44px;padding:0 10px;color:#a8adcf}</style>
</head>
<body><main><h1>404</h1><p><a href="/">Все направления</a> · <a href="/uk/">Усі напрямки</a> · <a href="/en/">All sections</a></p></main></body>
</html>
""" % FAVICON


def build():
    c = load("content.json")
    cfg = load("site.json")
    site = (cfg.get("site_url") or "").strip()
    files = {}
    for lang in c["langs"]:
        files[prefix(lang) + "index.html"] = home(c, lang, site, cfg)
        for key in ("kids", "tools", "wedding"):
            files[prefix(lang) + key + ".html"] = section_page(c, key, lang, site, cfg)
    files["404.html"] = NOT_FOUND
    robots = "User-agent: *\nAllow: /\n"
    if site:
        robots += "Sitemap: %s/sitemap.xml\n" % site.rstrip("/")
        urls = [site.rstrip("/") + "/" + prefix(l) + ("" if p == "index" else p + ".html") for l in c["langs"] for p in PAGES]
        files["sitemap.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                + "".join("  <url><loc>%s</loc></url>\n" % esc(u) for u in urls) + "</urlset>\n")
    files["robots.txt"] = robots
    return files


def main(argv):
    files = build()
    check = "--check" in argv
    diff = []
    for rel_path, text in sorted(files.items()):
        path = os.path.join(HERE, rel_path)
        old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
        if old != text:
            diff.append(rel_path)
            if not check:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
    if check:
        if diff:
            print("Landing pages are out of date (run: cd landing && python3 build_site.py): " + ", ".join(diff))
            return 1
        print("Landing pages are up to date (%d files)." % len(files))
        return 0
    print("Landing: wrote %d of %d files." % (len(diff), len(files)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

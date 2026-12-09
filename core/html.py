"""Small HTML helpers shared by every catalog."""
import html
import json

OG_LOCALE = {"en": "en_US", "ru": "ru_RU", "uk": "uk_UA"}
LANG_BUTTON = {"en": "EN", "ru": "RU", "uk": "UA"}


def esc(s):
    return html.escape(str(s), quote=True)


def svg(paths, cls="ico"):
    return ('<svg class="%s" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" '
            'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">%s</svg>') % (cls, paths)


def icon_factory(icons):
    """icon = icon_factory(ICONS); icon("star", "ico ico--sm")"""
    def icon(name, cls="ico"):
        return svg(icons[name], cls)
    return icon


def jsonld_script(jsonld):
    if not jsonld:
        return ""
    return '<script type="application/ld+json">%s</script>' % json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/")


def metrika_script(metrika_id):
    if not metrika_id:
        return ""
    mid = esc(metrika_id)
    return ('<script>(function(m,e,t,r,i,k,a){m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};'
            'm[i].l=1*new Date();for(var j=0;j<document.scripts.length;j++){if(document.scripts[j].src===r){return;}}'
            'k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)})'
            '(window,document,"script","https://mc.yandex.ru/metrika/tag.js?id=%s","ym");'
            'ym(%s,"init",{ssr:true,webvisor:true,clickmap:true,ecommerce:"dataLayer",referrer:document.referrer,'
            'url:location.href,accurateTrackBounce:true,trackLinks:true});</script>') % (mid, mid)


def metrika_pixel(metrika_id):
    return ('<noscript><div><img src="https://mc.yandex.ru/watch/%s" style="position:absolute; left:-9999px;" alt=""></div></noscript>\n'
            % esc(metrika_id))

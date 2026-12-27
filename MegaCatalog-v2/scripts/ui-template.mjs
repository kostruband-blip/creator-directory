export const STYLE = `
*{box-sizing:border-box}
body{margin:0;padding:24px 16px 48px;font-family:system-ui,-apple-system,sans-serif;background:#f1f5f9;color:#0f172a;line-height:1.5}
nav{max-width:1060px;margin:0 auto 14px;display:flex;flex-wrap:wrap;gap:8px}
nav a{padding:6px 14px;border-radius:999px;background:#fff;border:1px solid #cbd5e1;color:#1d4ed8;text-decoration:none;font-size:13px;font-weight:600}
main{max-width:1060px;margin:0 auto;padding:28px;border-radius:16px;background:#fff;border:1px solid #e2e8f0;box-shadow:0 8px 24px rgba(15,23,42,.06)}
h1{margin:0 0 8px;font-size:28px}
.lead{margin:0 0 18px;color:#475569;font-size:15px}
.bar{display:flex;flex-direction:column;gap:10px;padding:14px;border-radius:12px;background:#f8fafc;border:1px solid #e2e8f0;margin-bottom:16px}
.q{width:100%;padding:9px 12px;border:1px solid #cbd5e1;border-radius:8px;font-size:14px}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{padding:5px 11px;border-radius:999px;border:1px solid #cbd5e1;background:#fff;color:#334155;font-size:12.5px;cursor:pointer}
.chip.active{background:#1d4ed8;border-color:#1d4ed8;color:#fff}
.cnt{font-size:12.5px;color:#64748b;margin:0 0 12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}
.card{display:flex;flex-direction:column;padding:16px;border:1px solid #e2e8f0;border-radius:12px;background:#fff;color:#0f172a;text-decoration:none}
.card:hover{border-color:#60a5fa;box-shadow:0 6px 18px rgba(37,99,235,.09)}
.top{display:flex;justify-content:space-between;gap:6px;margin-bottom:8px}
.b{padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#eef2ff;color:#3730a3}
.p-free{background:#dcfce7;color:#166534}.p-freemium{background:#fef3c7;color:#92400e}.p-paid{background:#fee2e2;color:#991b1b}.p-unknown{background:#e2e8f0;color:#475569}
.ct{font-weight:700;font-size:16px;margin-bottom:6px}
.cd{font-size:13px;color:#475569;margin-bottom:10px;flex:1}
.cf{font-size:12px;font-weight:600;color:#1d4ed8}
.dgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-top:16px}
.dbox{padding:14px;border-radius:10px;background:#f8fafc;border:1px solid #e2e8f0}
.dbox h2{margin:0 0 4px;font-size:12px;text-transform:uppercase;color:#475569}
.dbox p{margin:0;font-size:14px}
.btn{display:inline-block;margin-top:16px;padding:9px 16px;border-radius:9px;background:#1d4ed8;color:#fff;text-decoration:none;font-size:14px;font-weight:600}
`.trim();

export const CATS = {
  all: "Все",
  shorts: "Shorts и нарезка",
  captions: "Субтитры",
  dubbing: "Озвучка и дубляж",
  thumbnails: "Обложки и графика",
  analytics: "Аналитика и SEO",
  telegram: "Telegram-боты",
};

export const PRICES = { free: "Бесплатно", freemium: "Freemium", paid: "Платный", unknown: "Неизвестно" };

// Фильтр цены: точное сравнение категории. price_tier-категории
// (free/freemium/paid/unknown) сравниваются напрямую с data-price —
// без бинарной ветки free/paid, которая ошибочно включала unknown
// в категорию paid. Eдиный источник логики: функция используется и
// в браузере (через внешнюю вставку), и в тестах.
export function priceFilter(card, pr) {
  return pr === "all" || card.dataset.price === pr;
}

export const SCRIPT = `
(function(){
  var q=document.getElementById('q'),cs=[].slice.call(document.querySelectorAll('.card')),cat='all',pr='all',cnt=document.getElementById('cnt');
  var priceFilter=${priceFilter.toString()};
  function go(){
    var s=(q&&q.value||'').toLowerCase().trim(),n=0;
    cs.forEach(function(c){
      var ok=(cat==='all'||c.dataset.cat===cat)&&priceFilter(c,pr)&&(!s||c.textContent.toLowerCase().indexOf(s)!==-1);
      c.style.display=ok?'flex':'none';if(ok)n++;
    });
    if(cnt)cnt.textContent='Показано: '+n+' из '+cs.length;
  }
  [].forEach.call(document.querySelectorAll('[data-c]'),function(b){b.onclick=function(){cat=b.dataset.c;[].forEach.call(document.querySelectorAll('[data-c]'),function(x){x.classList.toggle('active',x===b)});go();};});
  [].forEach.call(document.querySelectorAll('[data-p]'),function(b){b.onclick=function(){pr=b.dataset.p;[].forEach.call(document.querySelectorAll('[data-p]'),function(x){x.classList.toggle('active',x===b)});go();};});
  if(q)q.oninput=go;go();
})();
`.trim();

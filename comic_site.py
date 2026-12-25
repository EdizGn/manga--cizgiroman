"""Add the comics price comparison to the ranking page, behind a one-click switch.

    python comic_site.py --base web/manga-base.html --output public/index.html

``add_comics`` takes the finished manga page and data/comics/catalog.json. Prices and stock
are embedded, so the page also works when it is opened directly from disk.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from comic_stores import DATA,ROOT,STORES

STOCK={"in":0,"preorder":1,"out":2,"unknown":3}
UNITS=[None,"volume","issue","omnibus"]
LANGUAGES={"tr":0,"en":1}


def safe_image(url):
    return url if url and re.fullmatch(r"https://[\w.-]+/[^\s\"'<>\\]+",url) else None


def compact(catalog):
    """Short arrays instead of repeated keys; the page reads them in the order written here."""
    ids=list(catalog["stores"]);series=[]
    bases={s:STORES[s]["base"] for s in ids}
    for entry in catalog["series"]:
        books=[]
        for book in entry["books"]:
            offers=[]
            for o in book["offers"]:
                base=bases[o["store"]]
                if urlsplit(o["url"]).scheme!="https" or urlsplit(o["url"]).hostname!=urlsplit(base).hostname:
                    raise ValueError(f"Unexpected store URL: {o['url']}")
                offers.append([ids.index(o["store"]),o["url"][len(base):],o["price"],o["list_price"],STOCK[o["stock"]],
                    o["qty"],int(o["stale"]),(o["checked_at"] or "")[:16],", ".join(o["labels"]),o["isbn"] if o["isbn"]!=book["isbn"] else 0,o.get("discount") or 0])
            books.append([book["volume"],book["title"],book["subtitle"],book["isbn"],safe_image(book["image"]),book["best"],
                1 if book["kind"]=="set" else 0,offers,UNITS.index(book.get("unit"))])
        series.append([entry["id"],entry["name"],LANGUAGES[entry["language"]],entry["authors"],entry["publisher"],
            safe_image(entry["image"]),entry["in_stock"],entry["total"],entry["from_price"],books,int(entry["unit"]=="issue")])
    return {"at":catalog["generated_at"],"stores":[{"id":i,"name":s["name"],"base":bases[i],"status":s["status"],
        "at":s["checked_at"],"products":s["products"]} for i,s in catalog["stores"].items()],"series":series}


CSS=r'''
/* ================= Manga / Çizgi roman geçişi ================= */
.modes{display:flex;gap:4px;padding:4px;border-radius:14px;border:1px solid var(--line);background:var(--surface);box-shadow:var(--shadow);width:max-content;max-width:100%}
.modes button{all:unset;box-sizing:border-box;cursor:pointer;padding:9px 20px;border-radius:10px;font-family:var(--f-display);font-weight:800;font-size:16px;color:var(--muted);text-align:center}
.modes button:hover{color:var(--fg)}
.modes button[aria-pressed="true"]{background:var(--fg);color:var(--bg)}
.modes button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.mode{display:flex;flex-direction:column;gap:22px;min-width:0}
.mode[hidden]{display:none}

#mode-comics{--accent:#b4410e;--bar-fill:#d9622b;--hit:#1d7a4a}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]) #mode-comics{--accent:#ffa764;--bar-fill:#ff9950;--hit:#6fd39c}}
:root[data-theme="dark"] #mode-comics{--accent:#ffa764;--bar-fill:#ff9950;--hit:#6fd39c}
.cbar{display:flex;flex-direction:column;gap:10px;padding:12px;border:1px solid var(--line);border-radius:var(--radius);background:color-mix(in srgb,var(--surface) 90%,transparent);backdrop-filter:saturate(1.4) blur(12px);-webkit-backdrop-filter:saturate(1.4) blur(12px);box-shadow:var(--shadow);position:sticky;top:calc(env(safe-area-inset-top,0px) + 8px);z-index:5}
.cswitch{display:flex;align-items:center;gap:9px;height:40px;padding:0 14px 0 10px;border:1px solid var(--line);border-radius:12px;background:var(--field);font-weight:700;font-size:13.5px;cursor:pointer;user-select:none}
.cswitch input{appearance:none;-webkit-appearance:none;margin:0;width:34px;height:20px;border-radius:999px;background:var(--line);position:relative;cursor:pointer;transition:background .15s;flex:none}
.cswitch input::after{content:"";position:absolute;width:16px;height:16px;left:2px;top:2px;border-radius:50%;background:#fff;box-shadow:0 1px 2px rgb(0 0 0/.3);transition:transform .15s}
.cswitch input:checked{background:var(--hit)}
.cswitch input:checked::after{transform:translateX(14px)}
.cswitch input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.cstores{display:flex;flex-wrap:wrap;gap:6px}
.cstores button{all:unset;box-sizing:border-box;cursor:pointer;display:flex;align-items:baseline;gap:6px;height:34px;line-height:32px;padding:0 13px;border:1px solid var(--line);border-radius:999px;background:var(--field);font-size:13.5px;font-weight:700;white-space:nowrap;flex:none}
.cstores button small{font-weight:400;font-size:11.5px;color:var(--muted);font-variant-numeric:tabular-nums}
.cstores button:hover{border-color:var(--muted)}
.cstores button[aria-pressed="true"]{background:var(--fg);border-color:var(--fg);color:var(--bg)}
.cstores button[aria-pressed="true"] small{color:inherit;opacity:.75}
.cstores button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.sel.cnum{min-width:0;width:104px;padding-right:12px;cursor:text}
.sel.cnum::after{content:none}
.sel.cnum input{all:unset;font:inherit;font-size:13.5px;font-weight:700;color:var(--fg);line-height:1.3;width:100%;-moz-appearance:textfield}
.sel.cnum input::placeholder{color:var(--muted);font-weight:400}
.sel.cnum input::-webkit-inner-spin-button,.sel.cnum input::-webkit-outer-spin-button{-webkit-appearance:none;margin:0}
.coff{font-style:normal;font-size:11.5px;font-weight:700;color:var(--hit);margin-right:7px}
.celse{font-size:12.5px;color:var(--muted);padding:4px 2px 0}
.celse a{color:var(--fg);font-weight:700}
.clist{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:14px}
.crow{display:grid;grid-template-columns:104px minmax(0,1fr);gap:0 20px;padding:16px;border:1px solid var(--line);border-radius:var(--radius);background:var(--surface);box-shadow:var(--shadow)}
.crow .cover{--c:#8a5a3c}
.chead{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 18px;align-items:start}
.cwho{margin-top:3px;font-size:13.5px;color:var(--muted)}
.cprice{text-align:right;display:flex;flex-direction:column;gap:2px}
.cprice small{font-size:11.5px;color:var(--muted)}
.cprice b{font-family:var(--f-display);font-weight:800;font-size:25px;line-height:1.1;letter-spacing:-.02em;font-variant-numeric:tabular-nums;white-space:nowrap}
.cprice.none b{font-size:17px;color:var(--muted);letter-spacing:0}
.cstock{display:flex;align-items:center;gap:12px;font-size:13.5px}
.cstock b{font-family:var(--f-display);font-size:18px;font-weight:800;font-variant-numeric:tabular-nums;white-space:nowrap}
.cstock .bar{flex:1;height:8px;max-width:320px;align-self:center}
.cbooks{display:flex;flex-direction:column;border:1px solid var(--line);border-radius:12px;background:var(--field);overflow:hidden}
.cbook+.cbook{border-top:1px solid var(--line)}
.cbook>summary{list-style:none;cursor:pointer;display:grid;grid-template-columns:minmax(0,1fr) auto 14px;gap:12px;align-items:center;padding:9px 13px;font-size:14px}
.cbook>summary::-webkit-details-marker{display:none}
.cbook>summary::after{content:"";width:7px;height:7px;border-right:1.5px solid var(--muted);border-bottom:1.5px solid var(--muted);transform:translateY(-2px) rotate(45deg);transition:transform .15s;justify-self:center}
.cbook[open]>summary::after{transform:translateY(2px) rotate(225deg)}
.cbook>summary:hover{background:color-mix(in srgb,var(--fg) 4%,transparent)}
.cbook>summary:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.cname{min-width:0;overflow-wrap:anywhere}
.cname b{font-weight:700}
.cname span{color:var(--muted)}
.cbest{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.cbest b{font-weight:700}
.cbest small{display:block;color:var(--muted);font-size:11.5px}
.cbook.sold .cname b{font-weight:400;color:var(--muted)}
.cbook.sold .cbest{color:var(--muted);font-size:13px}
.coffers{list-style:none;margin:0;padding:2px 13px 11px;display:flex;flex-direction:column;gap:6px}
.coffer{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:4px 14px;align-items:center;padding:8px 12px;border:1px solid var(--line);border-radius:10px;background:var(--surface);color:var(--fg);text-decoration:none;font-size:13.5px}
.coffer:hover{border-color:var(--muted)}
.coffer:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.coffer .cs{font-weight:700;min-width:0;overflow-wrap:anywhere}
.coffer .cs small{display:block;font-weight:400;font-size:11.5px;color:var(--muted)}
.coffer .cp{font-weight:700;font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
.coffer .cp s{display:block;font-weight:400;font-size:11.5px;color:var(--muted)}
.coffer.best{border-color:var(--hit)}
.coffer.best .cp{color:var(--hit)}
.coffer.off{opacity:.78;background:transparent}
.cst{font-size:11.5px;font-weight:700;padding:3px 9px;border-radius:999px;white-space:nowrap;min-width:74px;text-align:center;color:var(--muted);background:var(--bar)}
.cst.s0{color:var(--done);background:var(--done-bg)}
.cst.s1{color:var(--ongoing);background:var(--ongoing-bg)}
.camazon{align-self:flex-start;font-size:12.5px;color:var(--muted);padding:4px 2px}
.camazon a,.cmore{color:var(--fg)}
.csoldbtn,.cmore{font:inherit;cursor:pointer;border:0;background:transparent}
.csoldbtn{padding:9px 13px;font-size:13px;color:var(--muted);text-align:left;border-top:1px solid var(--line)}
.csoldbtn:first-child{border-top:0}
.csoldbtn:hover{color:var(--fg)}
.cmore{align-self:center;padding:11px 24px;border:1px solid var(--line);border-radius:12px;background:var(--surface);font-weight:700;box-shadow:var(--shadow)}
.cmore[hidden]{display:none}
.cwarn{margin:0;padding:11px 14px;border-radius:12px;background:var(--ongoing-bg);color:var(--ongoing);font-size:13.5px}
.cwarn[hidden]{display:none}
.csources{width:100%;border-collapse:collapse;font-size:13.5px;margin-top:10px}
.csources th,.csources td{text-align:left;padding:6px 10px 6px 0;border-bottom:1px solid var(--line);font-weight:400}
.csources th{color:var(--muted);font-size:12px}
.csources td:nth-child(2){font-variant-numeric:tabular-nums}
@media (max-width:900px){.chead{grid-template-columns:minmax(0,1fr) auto}}
@media (max-width:1000px),(max-height:999px){.cbar{position:static}}
@media (max-width:760px){.cstores{flex-wrap:nowrap;overflow-x:auto;margin:0 -12px;padding:2px 12px;scrollbar-width:none}.cstores::-webkit-scrollbar{display:none}.sel.cnum{width:auto}}
@media (max-width:560px){
  .modes{width:100%}.modes button{flex:1;padding:10px 8px}
  .mode{gap:16px}
  .crow{grid-template-columns:72px minmax(0,1fr);gap:12px;padding:12px}
  .crow .main{display:contents}
  .crow .cwide{grid-column:1/-1}
  .chead{grid-template-columns:minmax(0,1fr)}
  .cprice{text-align:left}
  .cprice b{font-size:21px}
  .coffer{grid-template-columns:minmax(0,1fr) auto;gap:6px 12px}
  .coffer .cst{grid-column:2;grid-row:2}
  .coffer .cp{grid-row:1;grid-column:2}
  .coffer .cs{grid-row:1/3}
  .cswitch{flex:1 1 100%}
}
@media (prefers-reduced-motion:reduce){.cswitch input,.cswitch input::after,.cbook>summary::after{transition:none}}
'''

SWITCH='''  <nav class="modes" aria-label="Bölüm"><button type="button" data-mode="manga" aria-pressed="true">Manga</button><button type="button" data-mode="comics" aria-pressed="false">Çizgi roman</button></nav>
'''

SECTION='''  <div class="mode" id="mode-comics" hidden>
  <header class="hero">
    <div class="mosaic" id="c-mosaic" aria-hidden="true"></div>
    <span class="eyebrow" id="c-eyebrow"></span>
    <h1>Çizgi roman fiyatları</h1>
    <p class="sub">Marvel, DC, Image ve benzeri çizgi romanlar: hangi cilt stokta, en ucuzu hangi mağazada.</p>
    <div class="herostats" id="c-stats"></div>
    <details class="about"><summary>Bu sayfa nasıl okunur?</summary><p class="lede">“4/6 stokta”, mağazalarda kaydı bulunan 6 farklı kitaptan 4'ünün en az bir mağazada satın alınabildiğini gösterir; özgün serinin toplam cilt sayısı değildir. Fiyatlara kargo dahil değildir. Fiyat ve stok, mağaza adının altında yazan saatte okunmuştur; satın almadan önce mağaza sayfasındaki son durumu kontrol et. Mağaza seçersen fiyatlar, indirimler ve sıralama yalnız o mağazalara göre hesaplanır. İndirim oranı mağazanın kendi liste fiyatına göredir; liste fiyatı veya oran bildirmeyen mağazada (ör. Arkabahçe) görünmez. Üç günden eski okumalar “eski kayıt” diye işaretlenir ve en ucuz hesabına girmez.</p></details>
  </header>
  <div class="cbar" role="toolbar" aria-label="Çizgi roman arama ve filtre">
    <div class="tb">
      <label class="search"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg><input id="c-q" type="search" placeholder="Seri, cilt adı, yazar veya ISBN" autocomplete="off" aria-label="Çizgi roman ara"></label>
      <label class="cswitch"><input type="checkbox" id="c-stock" role="switch" checked>Yalnız stoktakiler</label>
      <label class="sel"><span>Sırala</span><select id="c-sort"><option value="size">En çok kitap</option><option value="name">Ada göre (A-Z)</option><option value="cheap">Fiyat: önce en ucuz</option><option value="dear">Fiyat: önce en pahalı</option><option value="sale">En yüksek indirim</option></select></label>
    </div>
    <div class="cstores" id="c-stores" role="group" aria-label="Mağaza filtresi"></div>
    <div class="tb">
      <label class="sel"><span>Dil</span><select id="c-lang"><option value="all">Hepsi</option><option value="0">Türkçe</option><option value="1">İngilizce</option></select></label>
      <label class="sel"><span>Yayınevi</span><select id="c-pub"><option value="all">Hepsi</option></select></label>
      <label class="sel"><span>Fırsat</span><select id="c-deal"><option value="0">Hepsi</option><option value="1">İndirimde</option><option value="20">%20 ve üstü indirim</option><option value="30">%30 ve üstü indirim</option><option value="40">%40 ve üstü indirim</option><option value="best">En ucuzu burada</option></select></label>
      <label class="sel cnum"><span>En az</span><input id="c-min" type="number" min="0" step="any" inputmode="decimal" placeholder="TL"></label>
      <label class="sel cnum"><span>En çok</span><input id="c-max" type="number" min="0" step="any" inputmode="decimal" placeholder="TL"></label>
      <span class="count" id="c-count" role="status"></span>
      <button class="reset" type="button" id="c-reset" hidden>Filtreleri temizle</button>
    </div>
  </div>
  <p class="cwarn" id="c-warn" role="status" hidden></p>
  <ol class="clist" id="c-list"></ol>
  <button type="button" class="cmore" id="c-more" hidden>Daha fazla göster</button>
  <details class="catalog-summary"><summary id="c-srctitle">Mağazalar ve son tarama</summary><table class="csources"><thead><tr><th>Mağaza</th><th>Taranan ürün</th><th>Son okuma</th></tr></thead><tbody id="c-src"></tbody></table>
    <p class="note">Amazon.com.tr otomatik okunmaz; ciltlerin altındaki bağlantı Amazon'da aynı kitabı arar.</p></details>
  </div>
'''

JS=r'''
(()=>{
const $=id=>document.getElementById(id);
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fold=t=>String(t??"").toLocaleLowerCase("tr").replace(/ı/g,"i").normalize("NFD").replace(/[\u0300-\u036f]/g,"").replace(/[^a-z0-9]+/g," ").trim();
const money=n=>new Intl.NumberFormat("tr-TR",{minimumFractionDigits:n%1?2:0,maximumFractionDigits:2}).format(n)+" TL";
const when=iso=>{const d=new Date(iso.length===16?iso+"Z":iso);return isNaN(d)?"bilinmiyor":new Intl.DateTimeFormat("tr-TR",{day:"numeric",month:"long",hour:"2-digit",minute:"2-digit"}).format(d)};
const STOCK=["Stokta","Ön sipariş","Tükendi","Stok bilinmiyor"],PAGE=40;
let DATA=null,shown=PAGE,rows=[],opened=new Set();
const F={q:"",stock:true,lang:"all",pub:"all",stores:new Set(),deal:"0",min:null,max:null,sort:"size"};

// Order written by comic_site.compact().
const readOffer=o=>({s:o[0],url:DATA.stores[o[0]].base+o[1],price:o[2],list:o[3],stock:o[4],qty:o[5],stale:o[6],at:o[7],label:o[8],isbn:o[9],off:o[10]});
const readBook=b=>({vol:b[0],title:b[1],sub:b[2],isbn:b[3],img:b[4],best:b[5],set:b[6],offers:b[7].map(readOffer),unit:["","Cilt","Sayı","Omnibus"][b[8]]});
function readSeries(s){
  const d={id:s[0],name:s[1],lang:s[2],authors:s[3],pub:s[4],img:s[5],inStock:s[6],total:s[7],from:s[8],books:s[9].map(readBook),unit:s[10]?"Sayı":"Cilt"};
  d.text=" "+fold([d.name,d.authors.join(" "),...d.books.flatMap(b=>[b.title,b.isbn,...b.offers.map(o=>o.isbn||"")])].join(" "));
  d.house=pubKey(d.pub);
  return d;
}
const PUBS=[["Marvel",/^marvel/],["DC",/^(dc|vertigo)/],["Image",/^(image|skybound|top cow)/],["Dark Horse",/^(dark horse|berger)/],["Boom! Studios",/^(boom|kaboom|archaia)/],["Dynamite",/^dynamite/],["IDW",/^idw/],["Titan",/^titan/],["Marmara Çizgi",/^marmara/],["Arkabahçe",/^arka ?bahce/],["JBC",/^jbc/],["Gerekli Şeyler",/^gerekli/],["Çizgi Düşler",/^cizgi dusler/],["Yapı Kredi",/^yapi kredi/],["İthaki",/^ithaki/],["Presstij",/^presstij/],["Athica",/^athica/],["Lal Kitap",/^lal/],["Büyülü Dükkan",/^buyulu/],["Hoz",/^hoz/]];
function pubKey(p){const f=fold(p);const hit=PUBS.find(([,r])=>r.test(f));return hit?hit[0]:(p||"Diğer")}
const live=o=>o.stock===0&&!o.stale&&o.price;
const atStore=b=>F.stores.size?b.offers.filter(o=>F.stores.has(o.s)):b.offers;
// Price and discount filters look only at what can be bought now at the chosen stores.
const priced=()=>F.deal!=="0"||F.min!=null||F.max!=null;
function range(){const [a,b]=[F.min??0,F.max??Infinity];return a<=b?[a,b]:[b,a]}
function fits(b,o){
  const [low,high]=range();
  return live(o)&&o.price>=low&&o.price<=high&&(F.deal==="best"?o.price<=b.best:o.off>=+F.deal);
}
const buys=b=>atStore(b).filter(o=>fits(b,o));

function load(){
  if(DATA)return;
  DATA=JSON.parse($("comics-data").textContent);
  DATA.list=DATA.series.map(readSeries);DATA.series=null;
  const books=DATA.list.reduce((n,d)=>n+d.books.length,0),stock=DATA.list.reduce((n,d)=>n+d.books.filter(b=>b.best).length,0);
  const last=Math.max(...DATA.stores.map(s=>Date.parse(s.at)||0));
  const n=v=>new Intl.NumberFormat("tr-TR").format(v);
  $("c-eyebrow").textContent=DATA.stores.map(s=>s.name).slice(0,3).join(" · ")+(DATA.stores.length>3?` ve ${DATA.stores.length-3} mağaza daha`:"");
  $("c-stats").innerHTML=[[n(DATA.list.length),"seri"],[n(books),"kitap"],[n(stock),"stokta"],[DATA.stores.length,"mağaza"],[last?when(new Date(last).toISOString()):"yok","son tarama"]].map(([b,s])=>`<span><b>${esc(b)}</b><small>${esc(s)}</small></span>`).join("");
  const count=(key)=>{const c=new Map();DATA.list.forEach(d=>c.set(d[key],(c.get(d[key])||0)+1));return c};
  const langs=count("lang");[...$("c-lang").options].forEach(o=>{if(o.value!=="all")o.textContent+=` (${n(langs.get(+o.value)||0)})`});
  $("c-pub").insertAdjacentHTML("beforeend",[...count("house")].filter(([,c])=>c>=3).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0],"tr")).map(([p,c])=>`<option value="${esc(p)}">${esc(p)} (${c})</option>`).join(""));
const held=DATA.stores.map((_,i)=>DATA.list.reduce((c,d)=>c+d.books.filter(b=>b.offers.some(o=>o.s===i&&live(o))).length,0));
  $("c-stores").innerHTML=`<button type="button" data-store="all" aria-pressed="true">Tüm mağazalar</button>`+DATA.stores.map((s,i)=>`<button type="button" data-store="${i}" aria-pressed="false" title="${n(held[i])} kitap stokta">${esc(s.name)} <small>${n(held[i])}</small></button>`).join("");
  $("c-src").innerHTML=DATA.stores.map(s=>`<tr><td>${esc(s.name)}</td><td>${n(s.products)}</td><td>${s.at?esc(when(s.at)):"henüz okunamadı"}${s.status==="ok"?"":" · bu taramada yenilenemedi"}</td></tr>`).join("");
  const days=Math.floor((Date.now()-last)/864e5);
  if(days>=3){$("c-warn").hidden=false;$("c-warn").textContent=`Bu sayfadaki fiyat ve stoklar ${days} gün önce okundu; güncel durum için mağaza sayfasını aç.`}
  const seen=new Set();
  $("c-mosaic").innerHTML=[...DATA.list].filter(d=>d.img&&!seen.has(fold(d.name))&&seen.add(fold(d.name))).sort((a,b)=>b.total-a.total).slice(0,30).map(d=>`<img src="${esc(d.img)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">`).join("");
}
// What a card is worth in the chosen order: its cheapest or dearest book, or its best discount.
const best=b=>Math.min(...buys(b).map(o=>o.price)),deal=b=>Math.max(...buys(b).map(o=>o.off));
const VALUE={cheap:best,dear:b=>-best(b),sale:b=>-deal(b)};
function filter(){
  const words=fold(F.q).split(" ").filter(Boolean),need=F.stock||priced();
  rows=DATA.list.filter(d=>(F.lang==="all"||String(d.lang)===F.lang)&&(F.pub==="all"||d.house===F.pub)&&words.every(w=>d.text.includes(" "+w)||w.length>3&&d.text.includes(w))
    &&d.books.some(b=>need?buys(b).length:atStore(b).length));
  const name=(a,b)=>a.name.localeCompare(b.name,"tr")||a.lang-b.lang;
  const q=words.join(" "),rank=d=>{const f=fold(d.name);return !q?0:f===q?0:f.startsWith(q)?1:(" "+f).includes(" "+q)?2:3};
  if(VALUE[F.sort]){
    const v=new Map(rows.map(d=>[d,Math.min(...d.books.filter(b=>buys(b).length).map(VALUE[F.sort]),Infinity)]));
    rows.sort((a,b)=>v.get(a)-v.get(b)||name(a,b));
  }else{
    const v=new Map(rows.map(d=>[d,F.stores.size||priced()?d.books.filter(b=>buys(b).length).length:d.total]));
    rows.sort((a,b)=>rank(a)-rank(b)||(F.sort==="size"?v.get(b)-v.get(a)||b.inStock-a.inStock:0)||name(a,b));
  }
}
const initials=t=>t.replace(/[^\p{L}\p{N} ]/gu," ").split(/\s+/).filter(Boolean).slice(0,2).map(w=>w[0]).join("").toLocaleUpperCase("tr");
function amazon(b){
  const q=b.isbn||b.title;
  return `<li class="camazon"><a href="https://www.amazon.com.tr/s?k=${encodeURIComponent(q)}&i=stripbooks" target="_blank" rel="noopener noreferrer">Amazon.com.tr'de ara</a></li>`;
}
function offerHTML(o,best){
  const ok=live(o),s=DATA.stores[o.s];
  const info=[o.label,o.stock===0&&o.qty&&o.qty<=5?`son ${o.qty} adet`:"",o.at?`${when(o.at)} itibarıyla`:""].filter(Boolean).join(" · ");
  return `<li><a class="coffer${ok&&o.price===best?" best":""}${ok?"":" off"}" href="${esc(o.url)}" target="_blank" rel="noopener noreferrer"><span class="cs">${esc(s.name)}<small>${esc(info)}</small></span><span class="cst s${o.stale?3:o.stock}">${o.stale?"Eski kayıt":STOCK[o.stock]}</span><span class="cp">${o.price&&o.stock!==2?`${o.off?`<em class="coff">%${o.off}</em>`:""}${o.list>o.price?`<s>${money(o.list)}</s>`:""}${money(o.price)}`:"—"}</span></a></li>`;
}
function bookHTML(d,b,i){
  const offers=atStore(b),ok=priced()?buys(b):offers.filter(live),price=ok.length?Math.min(...ok.map(o=>o.price)):null;
  const stores=new Set(ok.map(o=>o.s)).size,first=ok.find(o=>o.price===price);
  const label=b.vol!=null?`<b>${b.unit||d.unit} ${b.vol}</b>${b.sub?` <span>${esc(b.sub)}</span>`:""}`:`<b>${esc(b.title)}</b>${b.set?" <span>set</span>":""}`;
  const pre=offers.some(o=>o.stock===1&&!o.stale);
  const right=price!=null?`${first.off?`<em class="coff">%${first.off}</em>`:""}<b>${money(price)}</b><small>${esc(DATA.stores[first.s].name)}${stores>1?` · ${stores} mağaza`:""}</small>`:offers.some(live)?"Filtre dışında":pre?"Ön sipariş":offers.every(o=>o.stock===2)?"Tükendi":"Güncel stok yok";
  const key=d.id+"|"+i,open=opened.has(key);
  return `<details class="cbook${price==null?" sold":""}" data-key="${esc(key)}"${open?" open":""}><summary><span class="cname">${label}</span><span class="cbest">${right}</span></summary>${open?bodyHTML(b):""}</details>`;
}
function bodyHTML(b){
  const offers=atStore(b),price=Math.min(...offers.filter(live).map(o=>o.price));
  // A store filter hides the other stores; say so when one of them is cheaper.
  const other=b.best&&b.best<price?b.offers.find(o=>live(o)&&o.price===b.best):null;
  const hint=other?`<li class="celse">Seçmediğin mağazada ${isFinite(price)?"daha ucuz":"stokta"}: <a href="${esc(other.url)}" target="_blank" rel="noopener noreferrer">${esc(DATA.stores[other.s].name)} ${money(other.price)}</a></li>`:"";
  return `<ul class="coffers">${offers.map(o=>offerHTML(o,price)).join("")}${hint}${amazon(b)}</ul>`;
}
const LIMIT=8;
// "kraven" finds Amazing Spider-Man through one volume: that volume then comes first.
function hits(d,b){
  const words=fold(F.q).split(" ").filter(Boolean),name=fold(d.name+" "+d.authors.join(" "));
  if(!words.length||words.every(w=>name.includes(w)))return false;
  const text=fold([d.name,d.authors.join(" "),b.title,b.isbn,...b.offers.map(o=>o.isbn||"")].join(" "));
  return words.every(w=>text.includes(w));
}
function rowHTML(d){
  const books=d.books.map((b,i)=>[b,i]).filter(([b])=>atStore(b).length);
  const has=([b])=>atStore(b).some(live),fit=([b])=>buys(b).length>0,there=books.filter(fit);
  const hit=new Set(books.filter(([b])=>hits(d,b)).map(([,i])=>i)),value=VALUE[F.sort];
  if(value)books.sort((a,b)=>(fit(b)-fit(a))||(fit(a)?value(a[0])-value(b[0]):0));
  if(hit.size)books.sort((a,b)=>hit.has(b[1])-hit.has(a[1]));
  const all=opened.has(d.id),values=there.map(([b])=>best(b));
  const counted=books.filter(([b])=>!b.set),base=counted.length?counted:books,n=base.filter(has).length,pct=Math.round(n/base.length*100);
  const main=F.stock||priced()?books.filter(x=>fit(x)||hit.has(x[1])):books,list=all?books:main.slice(0,LIMIT),rest=books.length-list.length;
  const more=rest>0&&!all?`<button type="button" class="csoldbtn" data-all="${esc(d.id)}">${main.length>LIMIT||priced()?`${rest} kitabı daha göster`:`Tükenen ${rest} kitabı göster`}</button>`:"";
  const head=F.sort==="sale"&&there.length&&Math.max(...there.map(([b])=>deal(b)))?["en yüksek indirim","%"+Math.max(...there.map(([b])=>deal(b)))]
    :F.sort==="dear"&&there.length>1?["en pahalı kitap",money(Math.max(...values))]:[there.length>1?"en ucuz kitap":"en ucuz fiyat",there.length?money(Math.min(...values)):""];
  const cover=(there.find(([b])=>b.img)||[])[0]?.img||d.img;
  return `<li class="crow" data-id="${esc(d.id)}"><div class="cover"><span class="ph" aria-hidden="true">${esc(initials(d.name))}</span>${cover?`<img src="${esc(cover)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">`:""}</div>
    <div class="main"><div class="chead"><div class="name"><div class="tr">${esc(d.name)}</div>${d.authors.length?`<div class="cwho">${esc(d.authors.join(", "))}</div>`:""}<div class="meta"><span class="tag">${d.lang?"İngilizce":"Türkçe"}</span>${d.pub?`<span class="tag">${esc(d.pub)}</span>`:""}</div></div>
      ${there.length?`<div class="cprice"><small>${head[0]}</small><b>${head[1]}</b></div>`:'<div class="cprice none"><b>Stokta yok</b></div>'}</div>
      <div class="cstock cwide"><b>${n}/${base.length} stokta</b><span class="bar" role="meter" aria-label="Stoktaki kitaplar" aria-valuemin="0" aria-valuemax="${base.length}" aria-valuenow="${n}"><i class="${n===base.length?"full":""}" style="width:${pct}%"></i></span></div>
      <div class="cbooks cwide">${list.map(([b,i])=>bookHTML(d,b,i)).join("")}${more}</div></div></li>`;
}
function render(keep){
  load();filter();if(!keep)shown=PAGE;
  $("c-list").innerHTML=rows.length?rows.slice(0,shown).map(rowHTML).join(""):`<li class="empty">${priced()?"Bu fiyat ve indirim filtresine uyan, stokta çizgi roman yok.":F.stock?"Bu aramada stokta çizgi roman yok. Tükenenleri görmek için “Yalnız stoktakiler”i kapat.":"Bu aramayla eşleşen çizgi roman yok."}</li>`;
  more();
  const n=v=>new Intl.NumberFormat("tr-TR").format(v),need=F.stock||priced();
  $("c-count").innerHTML=`<b>${n(rows.length)}</b> seri · <b>${n(rows.reduce((c,d)=>c+d.books.filter(b=>need?buys(b).length:atStore(b).length).length,0))}</b> kitap`;
  const on={lang:F.lang!=="all",pub:F.pub!=="all",deal:F.deal!=="0",min:F.min!=null,max:F.max!=null};
  for(const k in on)$("c-"+k).closest(".sel").classList.toggle("active",on[k]);
  for(const b of $("c-stores").children)b.setAttribute("aria-pressed",b.dataset.store==="all"?!F.stores.size:F.stores.has(+b.dataset.store));
  $("c-reset").hidden=!(F.q||F.stores.size||Object.values(on).some(Boolean));
}
function more(){const left=rows.length-shown;$("c-more").hidden=left<=0;$("c-more").textContent=`Daha fazla göster (${Math.max(left,0)} seri)`}
function redraw(id){const li=[...$("c-list").children].find(x=>x.dataset.id===id),d=rows.find(x=>x.id===id);if(li&&d)li.outerHTML=rowHTML(d)}

function setMode(mode,push){
  const comics=mode==="comics";
  $("mode-manga").hidden=comics;$("mode-comics").hidden=!comics;
  document.querySelectorAll("[data-mode]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.mode===mode));
  document.title=comics?"Çizgi Roman Fiyatları ve Stok Durumu":TITLE;
  if(comics&&!DATA)render();
  if(push){try{history.replaceState(null,"",comics?"#cizgi-roman":"#manga")}catch{}window.scrollTo(0,0)}
}
const TITLE=document.title;
document.querySelector(".modes").addEventListener("click",e=>{const b=e.target.closest("[data-mode]");if(b)setMode(b.dataset.mode,true)});
addEventListener("hashchange",()=>{if(/^#(manga|cizgi-roman)$/.test(location.hash))setMode(location.hash==="#cizgi-roman"?"comics":"manga")});
let timer;
$("c-q").addEventListener("input",e=>{clearTimeout(timer);timer=setTimeout(()=>{F.q=e.target.value;render()},150)});
$("c-stock").addEventListener("change",e=>{F.stock=e.target.checked;render()});
for(const k of ["lang","pub","deal","sort"])$("c-"+k).addEventListener("change",e=>{F[k]=e.target.value;render()});
for(const k of ["min","max"])$("c-"+k).addEventListener("input",e=>{clearTimeout(timer);timer=setTimeout(()=>{const v=parseFloat(e.target.value);F[k]=v>=0?v:null;render()},250)});
$("c-stores").addEventListener("click",e=>{
  const b=e.target.closest("[data-store]");if(!b)return;
  const id=+b.dataset.store;
  b.dataset.store==="all"?F.stores.clear():F.stores.has(id)?F.stores.delete(id):F.stores.add(id);
  if(F.stores.size===DATA.stores.length)F.stores.clear();
  render();
});
$("c-reset").addEventListener("click",()=>{Object.assign(F,{q:"",lang:"all",pub:"all",stores:new Set(),deal:"0",min:null,max:null});for(const k of ["q","min","max"])$("c-"+k).value="";for(const k of ["lang","pub"])$("c-"+k).value="all";$("c-deal").value="0";render()});
$("c-more").addEventListener("click",()=>{const from=shown;shown+=PAGE;$("c-list").insertAdjacentHTML("beforeend",rows.slice(from,shown).map(rowHTML).join(""));more()});
$("c-list").addEventListener("click",e=>{const b=e.target.closest("[data-all]");if(b){opened.add(b.dataset.all);redraw(b.dataset.all)}});
$("c-list").addEventListener("toggle",e=>{
  const box=e.target;if(!box.dataset||!box.dataset.key)return;
  const key=box.dataset.key,cut=key.lastIndexOf("|");
  box.open?opened.add(key):opened.delete(key);
  if(box.open&&!box.querySelector(".coffers"))box.insertAdjacentHTML("beforeend",bodyHTML(DATA.list.find(d=>d.id===key.slice(0,cut)).books[+key.slice(cut+1)]));
},true);
for(const id of ["c-list","c-mosaic"])$(id).addEventListener("error",e=>{if(e.target.tagName==="IMG")e.target.remove()},true);
if(location.hash==="#cizgi-roman")setMode("comics");
})();
'''


def replace_once(source,old,new):
    if source.count(old)!=1:
        raise ValueError(f"Expected one page anchor: {old[:60]}")
    return source.replace(old,new,1)


def add_comics(page,catalog):
    """Wrap the manga page in one mode and append the comics mode, its data and its script."""
    encoded=json.dumps(compact(catalog),ensure_ascii=False,separators=(",",":")).replace("<","\\u003c").replace("\u2028","\\u2028").replace("\u2029","\\u2029")
    page=page.replace("</style>\n</head>",CSS+"</style>\n</head>",1) if "</style>\n</head>" in page else replace_once(page,"</head>","<style>"+CSS+"</style>\n</head>")
    page=replace_once(page,'<div class="wrap">\n','<div class="wrap">\n'+SWITCH+'  <div class="mode" id="mode-manga">\n')
    # The wrapper closes right before the page's first data script.
    end=page.index('<script type="application/json" id="catalog-data">')
    close=page.rindex("</div>",0,end)
    page=page[:close]+"  </div>\n"+SECTION+page[close:]
    return replace_once(page,"\n</body>",'\n<script type="application/json" id="comics-data">'+encoded+"</script>\n<script>"+JS+"</script>\n</body>")


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base",type=Path,required=True,help="Finished manga page without comics")
    parser.add_argument("--data",type=Path,default=DATA)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    catalog=json.loads((args.data/"catalog.json").read_text(encoding="utf-8"))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(add_comics(args.base.read_text(encoding="utf-8"),catalog),encoding="utf-8")
    print(json.dumps({"output":str(args.output),"bytes":args.output.stat().st_size,"series":len(catalog["series"])}))


if __name__=="__main__":
    main()

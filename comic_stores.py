"""Collect comic prices and stock from Turkish book and comic stores.

Every store is read from its public category listings. Each store has its own request
delay (the delay its robots.txt asks for, where it states one) and stores are read in
parallel, never two requests to the same store at once. No login, cart, search or
account pages are used, and a store that refuses automated access is reported, not
worked around.

    python comic_stores.py scan                     # all stores
    python comic_stores.py scan --store bkm --store dr
    python comic_stores.py scan --older-than 20     # only stores without a good scan in the last 20 hours
    python comic_stores.py stock --limit 100        # product pages, for stores whose listing hides the stock
    python comic_stores.py verify --sample 8        # compare listings with product pages
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urljoin,urlsplit

import httpx
from bs4 import BeautifulSoup


ROOT=Path(__file__).resolve().parent
DATA=ROOT/"data/comics"
USER_AGENT="Mozilla/5.0 (compatible; comic-price-research; honours robots.txt)"
TTL_HOURS=20
CLOUD_GRACE=34
# A scan that suddenly finds far fewer products than the previous one is a broken page or
# a block, not a sold-out store. The previous snapshot is kept and marked stale instead.
MIN_KEEP=0.6

# The page lists the stores in this order; at equal prices the earlier store comes first.
STORES={
    "dr":{"name":"D&R","base":"https://www.dr.com.tr","kind":"dr","delay":1.5,
        # Books in English stand in a section of their own, outside "Çizgi Roman".
        "lists":[("/kategori/kitap/cizgi-roman/grupno=00053?ShowNotForSale=false&SortOrder=1&SortType=4",None),
                 ("/kategori/kitap/foreign-languages/graphic-novel/grupno=01228?ShowNotForSale=false&SortOrder=1&SortType=4",None)]},
    # The ready-made pages of this shop can be a day old and hold only the first 20 products;
    # its own script loads the current list in the browser, so it is read in a browser.
    "edessa":{"name":"Edessa","base":"https://edessakitabevi.com","kind":"ikas","delay":1.5,
        "images":"https://cdn.myikas.com/images/6590a04d-4226-46e4-9e8b-cf4ffa9f95d9",
        "lists":[("/cizgi-roman",None)]},
    "gerekliseyler":{"name":"Gerekli Şeyler","base":"https://www.gerekliseyler.com.tr","kind":"ideasoft","delay":31,
        "lists":[("/kategori/cizgi-roman-turkce-1","tr"),("/kategori/cizgi-roman-ingilizce","en")]},
    "arkabahce":{"name":"Arkabahçe","base":"https://www.arkabahce.com.tr","kind":"arkabahce","delay":1.5,
        "lists":[("/etiket/arkabahce-yayincilik?tag_id=1&sort_type=6","tr"),
                 ("/etiket/ingilizce-cizgi-roman?tag_id=2&sort_type=6","en")]},
    "bkm":{"name":"BKM Kitap","base":"https://www.bkmkitap.com","kind":"tsoft","delay":1.0,
        "lists":[("/cizgi-roman-1212-kitaplari",None)]},
    "kitapsepeti":{"name":"Kitapsepeti","base":"https://www.kitapsepeti.com","kind":"tsoft","delay":1.5,
        "lists":[("/cizgi-roman",None)]},
    "kitapyurdu":{"name":"Kitapyurdu","base":"https://www.kitapyurdu.com","kind":"kitapyurdu","delay":1.5,
        "lists":[("/index.php?route=product/list&category_id=159&limit=100","tr"),
                 ("/index.php?route=product/list&category_id=373&limit=100","tr")]},
    "istanbulkitapcisi":{"name":"İstanbul Kitapçısı","base":"https://www.istanbulkitapcisi.com","kind":"tsoft","delay":1.5,
        "lists":[("/cizgi-roman",None)]},
    "homer":{"name":"Homer","base":"https://www.homerbooks.com","kind":"ideasoft","delay":31,
        "lists":[("/kategori/cizgi-roman-ve-manga",None)]},
}


def isbn13(value):
    """A checked ISBN-13, also from an ISBN-10; None for anything else."""
    digits=re.sub(r"[^0-9Xx]","",value)
    if re.fullmatch(r"\d{9}[\dXx]",digits):
        if sum((10-i)*(10 if c in "Xx" else int(c)) for i,c in enumerate(digits))%11:return None
        digits="978"+digits[:9]
        digits+=str(-sum(int(c)*(3 if i%2 else 1) for i,c in enumerate(digits))%10)
    if not re.fullmatch(r"97[89]\d{10}",digits):return None
    return digits if sum(int(c)*(3 if i%2 else 1) for i,c in enumerate(digits))%10==0 else None


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean(text):
    return re.sub(r"\s+"," ",text or "").strip()


def money(text):
    """Read '1.375,00 TL', '₺ 1,374.45' or '438.75' as a number; None when there is no price."""
    match=re.search(r"\d[\d.,]*",text or "")
    if not match:return None
    raw=match[0].rstrip(".,")
    last=max(raw.rfind(","),raw.rfind("."))
    if last>=0 and len(raw)-last-1 in (1,2):
        whole,part=re.sub(r"[.,]","",raw[:last]),raw[last+1:]
        value=float(f"{whole or 0}.{part}")
    else:
        value=float(re.sub(r"[.,]","",raw))
    return round(value,2) or None


def find_isbn(*texts):
    for text in texts:
        for candidate in re.findall(r"(?<!\d)97[89]\d{10}(?!\d)",text or ""):
            if isbn13(candidate):return candidate
    return None


def item(url,title,**fields):
    record={"url":url,"title":clean(title),"publisher":None,"author":None,"isbn":None,"price":None,
            "list_price":None,"discount":None,"stock":"unknown","qty":None,"image":None}
    record.update({k:v for k,v in fields.items() if v is not None})
    return record


# ---------------------------------------------------------------- store page parsers

def parse_ideasoft(html,base):
    soup=BeautifulSoup(html,"html.parser")
    items=[]
    for card in soup.select(".showcase"):
        link=card.select_one(".showcase-title a[href]")
        if not link:raise ValueError("Product card has no title link")
        if card.select_one(".no-stock-button"):stock="out"
        elif re.search(r"ön sipariş",card.get_text(" "),re.I):stock="preorder"
        elif card.select_one(".add-to-cart-button"):stock="in"
        else:stock="unknown"
        new,old=card.select_one(".showcase-price-new"),card.select_one(".showcase-price-old")
        brand,image=card.select_one(".showcase-brand a"),card.select_one(".showcase-image img[src]")
        source=urljoin(base,image["src"]) if image else None
        items.append(item(urljoin(base,link["href"].split("?")[0]),link.get_text(),stock=stock,
            publisher=clean(brand.get_text()) if brand else None,
            price=money(new.get_text()) if new else None,list_price=money(old.get_text()) if old else None,
            image=source,isbn=find_isbn(source,link["href"])))
    total=re.search(r"Toplam\s+([\d.]+)\s*ürün",soup.get_text(" "))
    pages=[int(m) for a in soup.select(".paginate a[href]") for m in re.findall(r"[?&]tp=(\d+)",a["href"])]
    return items,int(total[1].replace(".","")) if total else None,max(pages,default=1)


def js_string(raw):
    """Decode the body of a single-quoted JavaScript string literal."""
    simple={"n":"\n","t":"\t","r":"\r","b":"\b","f":"\f"}
    def one(match):
        code=match[1]
        return chr(int(code[1:],16)) if len(code)>1 else simple.get(code,code)
    return re.sub(r"\\(u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)",one,raw,flags=re.S)


def parse_tsoft(html,base):
    items=[]
    for match in re.finditer(r"PRODUCT_DATA\.push\(JSON\.parse\('((?:[^'\\]|\\.)*)'\)\)",html,re.S):
        data=json.loads(js_string(match[1]))
        qty=int(float(data.get("quantity") or 0))
        fields=dict(p.split("#",1) for p in (data.get("additional_field_7") or "").split("|") if "#" in p)
        price,base_price=money(str(data.get("total_sale_price"))),money(str(data.get("total_base_price")))
        items.append(item(urljoin(base+"/",data["url"]),data["name"],publisher=clean(data.get("brand")) or None,
            author=clean(data.get("model")) or None,isbn=isbn13(fields.get("ISBN") or data.get("code") or ""),
            price=price,list_price=base_price if base_price!=price else None,stock="in" if qty>0 else "out",
            # Unlimited stock is stored as a number near one million; only real counts are kept.
            qty=qty if 0<qty<1000 else None,image=data.get("image") or None))
    total=re.search(r"Toplam\s*(?:<[^>]+>\s*)*([\d.]+)\s*(?:<[^>]+>\s*)*ürün",html)
    total=int(total[1].replace(".","")) if total else None
    return items,total,None


def ampersands(text):
    """Undo the store's doubly escaped and truncated ampersands ('&amp;amp', '&amp,')."""
    return clean(re.sub(r"&(?:amp[;,]?)+","&",text))


def arkabahce_title(title,alt,publisher):
    """Full title and author. The image text holds 'ISBN | title | publisher | author' in
    varying order; it keeps the end of titles the heading cuts at an ampersand."""
    parts=[p for p in (ampersands(x) for x in alt.split("|")) if p and not re.fullmatch(r"\d{10,13}",p)]
    title=ampersands(title);folded_publisher=folded(ampersands(publisher))
    name=parts[0] if parts else ""
    if re.search(r"(?:&|- amp)$",title):
        title=name if len(name)>len(title) else re.sub(r"\s*(?:&|- amp)$","",title)
    others=[p for p in parts[1:] if folded(p)!=folded_publisher]
    return title,(others[0] if others and folded_publisher in map(folded,parts) else None)


def parse_arkabahce(html,base):
    soup=BeautifulSoup(html,"html.parser")
    items=[]
    for card in soup.select("div.ItemShadow"):
        link,name=card.select_one("a[href*='/urun/']"),card.select_one("h5[title]")
        if not link or not name:continue
        maker=card.select_one("a[href*='/uretici/'] span[title]")
        price,image=card.select_one("span.txt-error"),card.select_one("img[src]")
        alt=image.get("alt","") if image else ""
        title,author=arkabahce_title(name["title"],alt,clean(maker["title"]) if maker else "")
        text=folded(card.get_text(" "))
        items.append(item(urljoin(base,link["href"]),title,publisher=clean(maker["title"]) if maker else None,author=author,
            isbn=find_isbn(link["href"],alt),price=money(price.get_text()) if price else None,
            stock="preorder" if "ön sipariş" in text else ("in" if "sepete ekle" in text else "out"),
            image=image["src"] if image else None))
    pages=re.search(r"totalPage:(\d+)",html)
    return items,None,int(pages[1]) if pages else None


def folded(text):
    return clean(text).replace("İ","i").replace("I","ı").lower()


def parse_dr(html,base):
    soup=BeautifulSoup(html,"html.parser")
    items=[]
    for card in soup.select(".js-facet-product-list .js-prd-item"):
        link=card.select_one('h3 a[href*="urunno="]')
        if not link:continue
        text=folded(card.get_text(" "))
        campaign=card.select_one(".campaign-price span:not(.campaign-price-old)")
        price=card.select_one(".prd-price")
        value=money(campaign.get_text()) if campaign else (money(price.get_text()) if price else None)
        old=card.select_one(".campaign-price-old, .prd-old-price")
        image=card.select_one(".product-img img")
        publisher,author=card.select_one(".prd-publisher"),card.select_one("a.who")
        # The card states its discount rate, but the list price only on the product page.
        rate=re.search(r'"discount_rate"\s*:\s*(\d{1,2})\b',card.get("data-gtm") or "")
        if "stokta yok" in text or value is None:stock="out"
        elif "ön sipariş" in text:stock="preorder"
        else:stock="in"
        # The visible title is cut after some 47 characters; the attribute holds all of it.
        items.append(item(urljoin(base,link["href"].split("?")[0]),link.get("title") or link.get_text(),
            language={"ingilizce":"en","türkçe":"tr"}.get(folded(card.get("data-prd-lang") or "").strip()),
            publisher=clean(publisher.get_text()) if publisher else None,author=clean(author.get_text()) if author else None,
            price=value,list_price=money(old.get_text()) if old else None,discount=int(rate[1]) if rate and int(rate[1]) else None,stock=stock,
            image=(image.get("data-src") or image.get("src")) if image else None))
    total=re.search(r"([\d.]+)\s+ürün listelenmektedir",soup.get_text(" ",strip=True))
    pages=[int(n) for n in re.findall(r"[?&](?:amp;)?Page=(\d+)",html)]
    return items,int(total[1].replace(".","")) if total else None,max(pages,default=1)


def parse_kitapyurdu(html,base):
    soup=BeautifulSoup(html,"html.parser")
    items=[]
    for card in soup.select(".ky-products-container .ky-product"):
        link=card.select_one("a.ky-product-title[href]")
        if not link or "/kitap/" not in link["href"]:continue
        price,image=card.select_one(".ky-product-sell-price"),card.select_one(".ky-product-cover img")
        attrs={k.strip():v.strip() for k,_,v in (clean(x.get_text(" ")).partition(":")
               for x in card.select(".ky-product-details__attribute"))}
        text=folded(card.get_text(" "))
        publisher,author=card.select_one(".ky-product-publisher"),card.select_one(".ky-product-author")
        stock="preorder" if "ön sipariş" in text else ("in" if card.select_one('[data-action="add-to-cart"]') else "out")
        items.append(item(urljoin(base,link["href"].split("?")[0]),link.get_text(),
            publisher=clean(publisher.get_text()) if publisher else None,author=clean(author.get_text()) if author else None,
            price=money(price.get_text()) if price else None,list_price=money(attrs.get("Liste Fiyatı")),stock=stock,
            image=(image.get("data-src") or image.get("src")) if image else None))
    total=soup.select_one("[data-results-total]")
    return items,int(total["data-results-total"]) if total else None,None


def ikas_offer(product):
    """Price, list price, stock and quantity of an ikas product."""
    variant=product["variants"][0];price=(variant.get("prices") or [{}])[0]
    full=price.get("sellPrice");reduced=price.get("discountPrice")
    count=sum(s.get("stockCount") or 0 for s in variant.get("stocks") or [])
    return {"price":reduced or full,"list_price":full if reduced and full and full>reduced else None,
            "stock":"in" if count>0 or variant.get("sellIfOutOfStock") else "out","qty":int(count) if count>0 else None,
            "isbn":find_isbn(*(variant.get("barcodeList") or []),variant.get("sku") or "")}


def parse_ikas(text,base):
    data=json.loads(text);items=[]
    for product in data["results"]:
        if product.get("deleted") or not product.get("variants"):continue
        image=next((i.get("id") or i.get("imageId") for i in sorted(product["variants"][0].get("images") or [],key=lambda i:not i.get("isMain"))),None)
        items.append(item(f"{base}/{product['metaData']['slug']}",product["name"],publisher=(product.get("brand") or {}).get("name"),
            image=f"{data['images']}/{image}/image_360.webp" if image and data.get("images") else None,**ikas_offer(product)))
    return items,data["count"],-(-data["count"]//data["limit"])


PARSERS={"ikas":parse_ikas,"ideasoft":parse_ideasoft,"tsoft":parse_tsoft,"arkabahce":parse_arkabahce,"dr":parse_dr,"kitapyurdu":parse_kitapyurdu}
PAGE_PARAM={"ikas":"page","ideasoft":"tp","tsoft":"pg","arkabahce":"page","dr":"Page","kitapyurdu":"page"}


# ---------------------------------------------------------------- fetching

class Fetcher:
    """One polite, cached HTTP client per store."""
    def __init__(self,store,data=DATA,ttl_hours=TTL_HOURS):
        self.config=STORES[store];self.host=urlsplit(self.config["base"]).hostname
        self.cache=Path(data)/"cache"/store;self.cache.mkdir(parents=True,exist_ok=True)
        self.ttl=ttl_hours*3600;self.last=0.0;self.requests=0
        self.client=httpx.Client(headers={"User-Agent":USER_AGENT,"Accept-Language":"tr"},follow_redirects=True,timeout=45)

    def path(self,url):
        return self.cache/(hashlib.sha256(url.encode()).hexdigest()[:20]+".html")

    def get(self,url,fresh=False):
        """Return (html, time the page was read from the store)."""
        path=self.path(url)
        if not fresh and path.exists() and time.time()-path.stat().st_mtime<self.ttl:
            return path.read_text(encoding="utf-8"),path.stat().st_mtime
        for attempt in range(3):
            time.sleep(max(0,self.config["delay"]*(1+2*attempt)-(time.time()-self.last)))
            try:
                response=self.client.get(url);self.last=time.time();self.requests+=1
            except httpx.TransportError as error:
                self.last=time.time();failure=repr(error)[:120];continue
            if response.status_code in (401,403,429):
                raise PermissionError(f"{self.host} refused the request ({response.status_code})")
            if response.status_code>=500:
                failure=f"HTTP {response.status_code}";continue
            response.raise_for_status()
            if urlsplit(str(response.url)).hostname!=self.host:
                raise ValueError(f"Unexpected redirect: {response.url}")
            path.write_text(response.text,encoding="utf-8")
            return response.text,self.last
        raise ConnectionError(f"{url}: {failure}")

    def close(self):
        self.client.close()


class BrowserFetcher(Fetcher):
    """Reads an ikas shop as a visitor's browser shows it, one page at a time.

    Pictures and the prefetches that the shop's robots.txt excludes are not loaded. The product
    list is taken from the answer that the shop's own page receives; nothing is asked separately.
    """
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.play=self.browser=None;self.answers=[]

    def open(self):
        from playwright.sync_api import sync_playwright
        if not self.play:self.play=sync_playwright().start()
        if self.browser:self.browser.close()
        self.answers=[];self.browser=self.play.chromium.launch()
        self.page=self.browser.new_context(user_agent=USER_AGENT,locale="tr-TR").new_page()
        self.page.route("**/*",lambda r:r.abort() if r.request.resource_type in ("image","font","media") or re.search(r"/_next/data/|/0/",r.request.url) else r.continue_())
        self.page.on("response",lambda r:self.answers.append(r) if "op=searchProducts" in r.url else None)

    def listing(self,number):
        for answer in self.answers:
            data=(answer.json().get("data") or {}).get("searchProducts") if answer.ok else None
            if data and data["count"] and data["page"]==number:return data

    def get(self,url,fresh=False):
        from playwright.sync_api import Error
        path=self.path(url)
        if not fresh and path.exists() and time.time()-path.stat().st_mtime<self.ttl:
            return path.read_text(encoding="utf-8"),path.stat().st_mtime
        if not self.browser:self.open()
        listed=any(url.startswith(self.config["base"]+p) for p,_ in self.config["lists"])
        for attempt in range(3):
            time.sleep(max(0,self.config["delay"]*(1+2*attempt)-(time.time()-self.last)));self.answers.clear()
            try:
                response=self.page.goto(url,wait_until="domcontentloaded",timeout=45000);self.last=time.time();self.requests+=1
                if response.status in (401,403,429):raise PermissionError(f"{self.host} refused the request ({response.status})")
                if response.status>=400:failure=f"HTTP {response.status}";continue
                if not listed:text=self.page.content()
                else:
                    number=int((re.search(r"[?&]page=(\d+)",url) or [0,1])[1]);data=None;until=time.time()+20
                    while not data and time.time()<until:self.page.wait_for_timeout(200);data=self.listing(number)
                    if not data:failure="the product list did not load";continue
                    text=json.dumps({"count":data["count"],"limit":data["limit"],"images":self.config.get("images"),"results":data["results"]},ensure_ascii=False)
            except Error as error:
                self.last=time.time();failure=str(error)[:120];self.open();continue
            path.write_text(text,encoding="utf-8")
            return text,self.last
        raise ConnectionError(f"{url}: {failure}")

    def close(self):
        super().close()
        if self.browser:self.browser.close()
        if self.play:self.play.stop()


def fetcher(store,*args,**kwargs):
    """The client a store needs; close it in the thread that opened it."""
    return closing((BrowserFetcher if STORES[store]["kind"]=="ikas" else Fetcher)(store,*args,**kwargs))


def page_url(config,path,page):
    url=config["base"]+path
    # Without a page number an ikas shop shows its stored, older first page.
    if page==1 and config["kind"]!="ikas":return url
    return f"{url}{'&' if '?' in url else '?'}{PAGE_PARAM[config['kind']]}={page}"


def scan_list(fetch,config,path,language,max_pages=None):
    parse=PARSERS[config["kind"]]
    html,read=fetch.get(page_url(config,path,1))
    first,total,pages=parse(html,config["base"])
    if not first:raise ValueError(f"No products recognised on {path}")
    if pages is None or config["kind"] in ("tsoft","kitapyurdu"):
        pages=-(-(total or len(first))//len(first))
    pages=min(pages,max_pages or pages)
    found={}
    def add(rows,read):
        stamp=datetime.fromtimestamp(read,timezone.utc).isoformat(timespec="seconds")
        for row in rows:found.setdefault(row["url"],row|{"language":language or row.get("language"),"checked_at":stamp})
    add(first,read)
    for page in range(2,pages+1):
        html,read=fetch.get(page_url(config,path,page))
        rows,_,_=parse(html,config["base"])
        if not rows:break
        add(rows,read)
        if page%25==0:print(f"{fetch.host}{path[:32]} {page}/{pages} · {len(found)}",flush=True)
    return list(found.values()),{"path":path,"pages":pages,"expected":total,"found":len(found)}


def snapshot_path(store,data=DATA):
    return Path(data)/"stores"/f"{store}.json"


def read_snapshot(store,data=DATA):
    path=snapshot_path(store,data)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def write_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=0)+"\n",encoding="utf-8")
    temporary.replace(path)


def accept(previous,records):
    """Whether a new scan is plausible next to the previous one."""
    if not records:return False
    if not previous or not previous.get("items"):return True
    return len(records)>=MIN_KEEP*len(previous["items"])


def carry_stock(previous,records):
    """Keep the stock and ISBN read from product pages when the listing itself does not state them."""
    known={r["url"]:r for r in (previous or {}).get("items",[]) if r.get("stock_at") or r.get("isbn_at")}
    for r in records:
        old=known.get(r["url"])
        if old and old.get("stock_at") and r["stock"]=="unknown":r.update(stock=old["stock"],stock_at=old["stock_at"])
        if old and old.get("isbn_at") and not r["isbn"]:r.update(isbn=old["isbn"],isbn_at=old["isbn_at"])
    return records


def reader():
    """Who is scanning: GitHub's servers or this computer."""
    return "cloud" if os.environ.get("GITHUB_ACTIONS")=="true" else "pc"


def due(store,hours,data=DATA):
    """Whether a store still needs a scan: none yet, a refused one, or one older than this.

    The computer leaves a store that the cloud can read to the cloud, and steps in only when
    the cloud has missed its daily scan."""
    snapshot=read_snapshot(store,data)
    if not snapshot or snapshot["status"]!="ok":return True
    if snapshot.get("by")=="cloud" and reader()=="pc":hours=max(hours,CLOUD_GRACE)
    return snapshot["checked_at"]<datetime.fromtimestamp(time.time()-hours*3600,timezone.utc).isoformat(timespec="seconds")


def read_stock(store,data=DATA,limit=100):
    """Read product pages of catalogued books whose listing hides the stock, oldest reading first."""
    snapshot=read_snapshot(store,data);catalog=Path(data)/"catalog.json"
    if not snapshot or not catalog.exists():return {"store":store,"read":0}
    wanted={o["url"] for s in json.loads(catalog.read_text(encoding="utf-8"))["series"] for b in s["books"] for o in b["offers"] if o["store"]==store}
    rows=[r for r in snapshot["items"] if r["url"] in wanted and (r["stock"]=="unknown" or r.get("stock_at"))]
    recent=datetime.fromtimestamp(time.time()-TTL_HOURS*3600,timezone.utc).isoformat(timespec="seconds")
    read=0;error=None
    with fetcher(store,data) as fetch:
        for row in sorted((r for r in rows if (r.get("stock_at") or "")<recent),key=lambda r:r.get("stock_at") or "")[:limit]:
            try:html,at=fetch.get(row["url"])
            except PermissionError as refused:error=str(refused);break
            except (ConnectionError,ValueError,httpx.HTTPError) as failure:error=str(failure)[:150];continue
            page=parse_product(html,STORES[store]["kind"])
            if page["stock"]=="unknown":continue
            stamp=datetime.fromtimestamp(at,timezone.utc).isoformat(timespec="seconds")
            row.update(stock=page["stock"],price=page["price"] or row["price"],stock_at=stamp,checked_at=max(stamp,row["checked_at"]));read+=1
            write_json(snapshot_path(store,data),snapshot)
    return {"store":store,"wanted":len(rows),"read":read,"in_stock":sum(r["stock"]=="in" for r in rows),"error":error}


def without_isbn(store,catalog,snapshot):
    """Catalogued English books whose listing hides the ISBN, those in stock first.

    Shops that ask for half a minute between pages are left out; their books are matched by title."""
    if STORES[store]["delay"]>10:return []
    wanted={o["url"] for s in catalog["series"] if s["language"]=="en" for b in s["books"] for o in b["offers"] if o["store"]==store}
    return sorted((r for r in (snapshot or {"items":[]})["items"] if r["url"] in wanted and not r["isbn"] and not r.get("isbn_at")),key=lambda r:r["stock"]!="in")


def read_isbns(store,catalog,data=DATA,limit=150):
    """Read the ISBN of English books once from their product pages; it never changes afterwards."""
    snapshot=read_snapshot(store,data);rows=without_isbn(store,catalog,snapshot);read=0;error=None
    with fetcher(store,data) as fetch:
        for row in rows[:limit]:
            try:html,at=fetch.get(row["url"])
            except PermissionError as refused:error=str(refused);break
            except (ConnectionError,ValueError,httpx.HTTPError) as failure:error=str(failure)[:150];continue
            row.update(isbn=parse_product(html,STORES[store]["kind"])["isbn"],isbn_at=datetime.fromtimestamp(at,timezone.utc).isoformat(timespec="seconds"));read+=1
            if read%25==0:write_json(snapshot_path(store,data),snapshot)
    if read:write_json(snapshot_path(store,data),snapshot)
    return {"store":store,"without_isbn":len(rows),"read":read,"found":sum(bool(r["isbn"]) for r in rows),"error":error}


def scan_store(store,data=DATA,ttl_hours=TTL_HOURS,max_pages=None):
    config=STORES[store];previous=read_snapshot(store,data);started=time.time()
    requests=0
    try:
        records={};lists=[]
        with fetcher(store,data,ttl_hours) as fetch:
            for path,language in config["lists"]:
                rows,info=scan_list(fetch,config,path,language,max_pages);requests=fetch.requests
                lists.append(info)
                for row in rows:records.setdefault(row["url"],row)
        records=carry_stock(previous,list(records.values()))
        if max_pages is None and not accept(previous,records):
            raise ValueError(f"Only {len(records)} products, previous scan had {len(previous['items'])}")
        result={"store":store,"name":config["name"],"status":"ok","by":reader(),
            "checked_at":min((r["checked_at"] for r in records),default=now()),"lists":lists,"items":records}  # cached pages keep their age
    except (PermissionError,ConnectionError,ValueError,ImportError,httpx.HTTPError) as error:
        result=(previous or {"store":store,"name":config["name"],"checked_at":None,"lists":[],"items":[]})|{
            "status":"stale","error":str(error)[:200],"failed_at":now()}
    write_json(snapshot_path(store,data),result)
    stock=[r["stock"] for r in result["items"]]
    print(json.dumps({"store":store,"status":result["status"],"products":len(stock),"in_stock":stock.count("in"),
        "requests":requests,"seconds":round(time.time()-started),"error":result.get("error")},ensure_ascii=False),flush=True)
    return result


# ---------------------------------------------------------------- product pages

def parse_product(html,kind):
    """Price, stock, ISBN and author as the product page itself states them."""
    soup=BeautifulSoup(html,"html.parser")
    result={"isbn":None,"price":None,"stock":"unknown","author":None}
    if kind=="tsoft":
        rows,_,_=parse_tsoft(html,"https://x")
        if rows:result.update({k:rows[0][k] for k in ("isbn","price","stock","author")})
        result["isbn"]=result["isbn"] or find_isbn(soup.get_text(" "))
        return result
    if kind=="ikas":
        product=json.loads(soup.select_one("#__NEXT_DATA__").string)["props"]["pageProps"].get("pageSpecificData") or {}
        product=product.get("product") or product
        if product.get("variants"):result.update({k:v for k,v in ikas_offer(product).items() if k in result})
        author=re.search(r"Yazar\s*:\s*([^\n]+)",soup.get_text("\n"))
        return result|{"author":clean(author[1]) if author else None}
    if kind=="arkabahce":
        head=clean(soup.title.get_text() if soup.title else "")
        result["isbn"]=find_isbn(head,html)
        for tag in soup.select("div.ItemShadow"):tag.decompose()
        price=soup.select_one("span.txt-error");result["price"]=money(price.get_text()) if price else None
        text=folded(soup.get_text(" "))
        result["stock"]="in" if "sepete ekle" in text else ("out" if result["price"] else "unknown")
        return result
    if kind=="ideasoft":
        code=soup.select_one("meta[itemprop='gtin13'],meta[itemprop='productID']")
        result["isbn"]=find_isbn(code["content"] if code else "",(re.search(r'sku: "([^"]+)"',html) or [""," "])[1])
        block=soup.select_one(".product-detail, #product-detail, .product-area") or soup
        price=block.select_one(".product-price-new, .product-price");stated=soup.select_one("meta[itemprop='price']")
        result["price"]=money(stated["content"]) if stated and stated.get("content") else money(price.get_text()) if price else None
        quantity=re.search(r'quantity:\s*"?(-?[\d.]+)',html)
        if quantity:result["stock"]="in" if float(quantity[1])>0 else "out"
        return result
    for script in soup.select('script[type="application/ld+json"]'):
        try:data=json.loads(script.string or "",strict=False)
        except ValueError:continue
        for node in data if isinstance(data,list) else data.get("@graph",[data]):
            if not isinstance(node,dict):continue
            offer=node.get("offers") or {}
            offer=offer[0] if isinstance(offer,list) and offer else offer
            if isinstance(offer,dict) and offer.get("availability"):
                state=str(offer["availability"]).rsplit("/",1)[-1].lower()
                result["stock"]={"instock":"in","limitedavailability":"in","preorder":"preorder"}.get(state,"out")
                result["price"]=money(str(offer.get("price") or offer.get("lowPrice") or ""))
            result["isbn"]=result["isbn"] or find_isbn(str(node.get("isbn") or ""),str(node.get("gtin13") or ""),str(node.get("sku") or ""))
    # D&R's structured data also calls sold-out books "InStock"; the button tells the truth.
    if kind=="dr" and any(re.search("stoğa gelince haber ver|stokta yok",folded(b.get_text(" "))) for b in soup.select("button,a")):result["stock"]="out"
    result["isbn"]=result["isbn"] or find_isbn(soup.get_text(" "))
    return result


def verify_store(store,sample,data=DATA,seed=None,only=None):
    """Re-read random products on their own pages and compare them with the listing."""
    config=STORES[store];snapshot=read_snapshot(store,data)
    if not snapshot or not snapshot["items"]:return {"store":store,"checked":0,"rows":[]}
    pool=[r for r in snapshot["items"] if r["price"] and (only is None or r["url"] in only)]
    chosen=random.Random(seed).sample(pool,min(sample,len(pool)))
    rows=[]
    with fetcher(store,data) as fetch:
        for record in chosen:
            try:page=parse_product(fetch.get(record["url"],fresh=True)[0],config["kind"])
            except (PermissionError,ConnectionError,ValueError,httpx.HTTPError) as error:
                rows.append({"url":record["url"],"title":record["title"],"error":str(error)[:150]});continue
            rows.append({"url":record["url"],"title":record["title"],"checked_at":now(),
                "listing":{"price":record["price"],"stock":record["stock"],"isbn":record["isbn"]},"page":page,
                "price_ok":None if page["price"] is None else abs(page["price"]-record["price"])<0.02,
                "stock_ok":None if page["stock"]=="unknown" else page["stock"]==record["stock"]})
    return {"store":store,"checked":len(rows),"rows":rows}


def in_parallel(work,names):
    """One thread per store: stores never wait for each other, a store never gets two requests at once."""
    with ThreadPoolExecutor(max(1,len(names))) as pool:
        return list(pool.map(work,names))


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command",choices=["scan","stock","verify"])
    parser.add_argument("--store",action="append",choices=sorted(STORES))
    parser.add_argument("--data",type=Path,default=DATA)
    parser.add_argument("--ttl-hours",type=float,default=TTL_HOURS)
    parser.add_argument("--max-pages",type=int)
    parser.add_argument("--older-than",type=float,help="Hours; leave out stores with a newer good scan")
    parser.add_argument("--limit",type=int,default=100,help="Product pages per store for the stock command")
    parser.add_argument("--sample",type=int,default=8)
    args=parser.parse_args()
    names=args.store or list(STORES)
    if args.command=="stock":
        hidden=[s for s in names if any(r["stock"]=="unknown" or r.get("stock_at") for r in (read_snapshot(s,args.data) or {"items":[]})["items"])]
        for r in in_parallel(lambda s:read_stock(s,args.data,args.limit),hidden):print(json.dumps(r,ensure_ascii=False))
        return
    if args.command=="scan" and args.older_than is not None:
        names=[s for s in names if due(s,args.older_than,args.data)]
        if not names:print("Every store has a recent scan.");return
    if args.command=="scan":
        results=in_parallel(lambda s:scan_store(s,args.data,args.ttl_hours,args.max_pages),names)
        raise SystemExit(0 if any(r["status"]=="ok" for r in results) else 1)
    results=in_parallel(lambda s:verify_store(s,2 if STORES[s]["delay"]>10 else args.sample,args.data),names)
    write_json(args.data/"verification.json",{"checked_at":now(),"stores":results})
    for r in results:
        rows=r["rows"]
        print(json.dumps({"store":r["store"],"checked":r["checked"],"price_match":sum(x.get("price_ok") is True for x in rows),
            "price_diff":sum(x.get("price_ok") is False for x in rows),"stock_match":sum(x.get("stock_ok") is True for x in rows),
            "stock_diff":sum(x.get("stock_ok") is False for x in rows),"errors":sum("error" in x for x in rows)},ensure_ascii=False))


if __name__=="__main__":
    main()

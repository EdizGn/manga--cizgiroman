import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import comic_stores as c


def tsoft_card(**data):
    base={"name":"Batman 1. Cilt","code":"x","total_base_price":300,"total_sale_price":210.5,"quantity":4,
          "url":"batman-1","brand":"JBC Yayıncılık","model":"Scott Snyder","image":"https://a/b.jpg","additional_field_7":None}
    text=json.dumps(base|data).replace("\\","\\\\").replace("'","\\'")
    return f"<script>PRODUCT_DATA.push(JSON.parse('{text}'));</script>"


class Prices(unittest.TestCase):
    def test_turkish_and_english_number_formats(self):
        for text,value in {"1.375,00 TL":1375.0,"₺ 1,374.45":1374.45,"438.75":438.75,"2.200 TL":2200.0,
                           "168":168.0,"280,50TL":280.5,"":None,"Fiyat yok":None,"0,00 TL":None}.items():
            self.assertEqual(c.money(text),value,text)

    def test_isbn_needs_a_valid_check_digit(self):
        self.assertEqual(c.find_isbn("kapak-9781785867637_min.jpg"),"9781785867637")
        self.assertIsNone(c.find_isbn("9781785867638"))


class Parsers(unittest.TestCase):
    def test_ideasoft_product_page(self):
        html="""<div class="product-detail"></div><div class="product-price-new">605,00 TL</div><meta itemprop='price' content="605.00" />
            <script>x={sku: "9781595828750",quantity: 0,salePrice: 605}</script>"""
        self.assertEqual(c.parse_product(html,"ideasoft"),{"isbn":"9781595828750","price":605.0,"stock":"out","author":None})

    def test_ideasoft_stock_states(self):
        card='<div class="showcase"><div class="showcase-brand"><a>Dc Comics</a></div><div class="showcase-title"><a href="/urun/{0}?x=1">{0}</a></div><div class="showcase-price-new">{1}</div>{2}</div>'
        html=(card.format("a","990,00 TL",'<a class="add-to-cart-button">Sepete Ekle</a>')
              +card.format("b","1.375,00 TL",'<a class="no-stock-button">Stokta Yok</a>')+card.format("c","10,00 TL","")
              +'Toplam 3 ürün<div class="paginate"><a href="?tp=2">2</a><a href="?tp=7">7</a></div>')
        items,total,pages=c.parse_ideasoft(html,"https://s")
        self.assertEqual([i["stock"] for i in items],["in","out","unknown"])
        self.assertEqual((items[1]["price"],items[0]["url"],total,pages),(1375.0,"https://s/urun/a",3,7))

    def test_tsoft_reads_escaped_json_and_hides_unlimited_stock_counts(self):
        html=(tsoft_card(name="Ozzy's \"X\"",additional_field_7="Kapak#Ciltsiz|ISBN#9786256335424")
              +tsoft_card(url="b",quantity=999998)+tsoft_card(url="d",quantity=0)+"<b>Toplam</b> <span>1.035</span> ürün")
        items,total,_=c.parse_tsoft(html,"https://s")
        self.assertEqual(items[0]["title"],"Ozzy's \"X\"")
        self.assertEqual((items[0]["isbn"],items[0]["qty"],items[0]["price"],items[0]["list_price"]),("9786256335424",4,210.5,300.0))
        self.assertEqual([(i["stock"],i["qty"]) for i in items[1:]],[("in",None),("out",None)])
        self.assertEqual(total,1035)

    def test_arkabahce_card_without_cart_button_is_sold_out(self):
        card='<div class="ItemShadow"><a href="/urun/x-{0}"><img alt="{0}" src="https://i/x"></a><h5 title="Catwoman Vol. 2">C</h5><a href="/uretici/dc"><span title="DC Comics">DC</span></a><span class="txt-error">₺ 934.45</span>{1}</div>'
        items,_,pages=c.parse_arkabahce(card.format("9781779520289","<b>Sepete Ekle</b>")+card.format("9781785867637","")+"totalPage:95","https://s")
        self.assertEqual([(i["stock"],i["isbn"],i["price"]) for i in items],[("in","9781779520289",934.45),("out","9781785867637",934.45)])
        self.assertEqual(pages,95)

    def test_arkabahce_title_and_author_come_from_the_image_text(self):
        read=c.arkabahce_title
        self.assertEqual(read("Batman &amp, Robin: Eternal, Volume 2"," 9781401262488 | Batman &amp Robin Eternal Volume 2 | DC Comics | Snyder Scott Tynion James Various  ","DC Comics"),
                         ("Batman & Robin: Eternal, Volume 2","Snyder Scott Tynion James Various"))
        self.assertEqual(read("Locke &amp;amp"," Locke &amp Key Vol 1 | IDW Publishing | 9781600102370 | ","IDW Publishing"),("Locke & Key Vol 1",None))
        self.assertEqual(read("Vampirella Strikes"," 9781606904312 | Vampirella Strikes | Dynamite Comics  ","Dynamite Comics"),("Vampirella Strikes",None))

    def test_dr_uses_the_basket_price_and_detects_sold_out(self):
        card='<div class="js-prd-item" data-gtm=\'{{"item_name": "T","discount_rate":32,"price": "1"}}\'><h3><a href="/kitap/a/urunno={0}">T</a></h3>{1}</div>'
        html='<div class="js-facet-product-list">'+card.format(1,'<div class="campaign-price"><span class="campaign-price-old">410,00 TL</span><span>257,89 TL</span></div>')+card.format(2,"Stokta Yok")+"</div>"
        items,_,_=c.parse_dr(html,"https://s")
        self.assertEqual([(i["price"],i["list_price"],i["stock"]) for i in items],[(257.89,410.0,"in"),(None,None,"out")])
        self.assertEqual(items[0]["discount"],32);self.assertEqual(list(c.STORES)[:2],["dr","edessa"])


    def test_ikas_states_exact_stock_and_the_reduced_price(self):
        def product(slug,stock,reduced,barcode="9786259099842"):
            return {"name":slug,"brand":{"name":"Arkabahçe"},"metaData":{"slug":slug},"variants":[{"barcodeList":[barcode],"sku":"",
                "images":[{"id":"i0","fileName":None,"isMain":False},{"id":"i1","fileName":None,"isMain":True}],"prices":[{"sellPrice":480,"discountPrice":reduced}],"stocks":[{"stockCount":stock}],"sellIfOutOfStock":False}]}
        text=json.dumps({"count":41,"limit":20,"images":"https://i","results":[product("a",3,336),product("b",0,None,"9786259099842-H")]})
        items,total,pages=c.parse_ikas(text,"https://s")
        self.assertEqual((total,pages),(41,3))
        self.assertEqual([(i["url"],i["price"],i["list_price"],i["stock"],i["qty"],i["isbn"]) for i in items],
            [("https://s/a",336,480,"in",3,"9786259099842"),("https://s/b",480,None,"out",None,"9786259099842")])
        self.assertEqual(items[0]["image"],"https://i/i1/image_360.webp")
        self.assertEqual(c.page_url({"base":"https://s","kind":"ikas"},"/c",1),"https://s/c?page=1")


class Scanning(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup);self.data=Path(folder.name)
        config={"name":"T","base":"https://t.example","kind":"tsoft","delay":0,"lists":[("/c",None)]}
        patcher=mock.patch.dict(c.STORES,{"t":config});patcher.start();self.addCleanup(patcher.stop)

    def scan(self,pages):
        def get(_,url,fresh=False):
            page=pages[url]
            if isinstance(page,Exception):raise page
            return page,time.time()
        with mock.patch.object(c.Fetcher,"get",get),mock.patch("builtins.print"):
            return c.scan_store("t",self.data)

    def test_reads_every_page_once(self):
        result=self.scan({"https://t.example/c":tsoft_card(url="a")+"Toplam 2 ürün","https://t.example/c?pg=2":tsoft_card(url="b")})
        self.assertEqual((result["status"],[i["url"] for i in result["items"]]),("ok",["https://t.example/a","https://t.example/b"]))
        self.assertTrue(all(i["checked_at"] for i in result["items"]))

    def test_pages_from_the_cache_keep_their_age(self):
        times={"https://t.example/c":1_790_000_000,"https://t.example/c?pg=2":1_790_050_000}
        pages={"https://t.example/c":tsoft_card(url="a")+"Toplam 2 ürün","https://t.example/c?pg=2":tsoft_card(url="b")}
        with mock.patch.object(c.Fetcher,"get",lambda _,url,fresh=False:(pages[url],times[url])),mock.patch("builtins.print"):
            result=c.scan_store("t",self.data)
        self.assertEqual(c.datetime.fromisoformat(result["checked_at"]).timestamp(),1_790_000_000)

    def test_refusal_or_sudden_drop_keeps_the_last_good_snapshot(self):
        good="".join(tsoft_card(url=f"p{n}") for n in range(10))+"Toplam 10 ürün"
        self.scan({"https://t.example/c":good})
        for broken in (PermissionError("403"),tsoft_card(url="p1")+"Toplam 1 ürün","<html>Bakım</html>"):
            result=self.scan({"https://t.example/c":broken})
            self.assertEqual((result["status"],len(result["items"])),("stale",10))
            self.assertTrue(result["error"])


if __name__=="__main__":
    unittest.main()

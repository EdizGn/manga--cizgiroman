import json
import re
import unittest

import comic_site as s


def catalog(**offer):
    base={"store":"bkm","url":"https://www.bkmkitap.com/saga-1","title":"Saga 1","publisher":"Image","isbn":"9781607066019","price":100.0,
          "list_price":150.0,"stock":"in","qty":2,"checked_at":"2026-12-25T20:00:00+00:00","stale":False,"labels":[]}|offer
    book={"kind":"volume","volume":1,"title":"Saga </script> 1","subtitle":"","isbn":"9781607066019","image":'https://x.example/a"onerror=1.jpg',
          "in_stock":True,"best":100.0,"offers":[base]}
    entry={"id":"en-saga","name":"Saga","language":"en","authors":["Brian K. Vaughan"],"unit":"volume","publisher":"Image","total":1,
           "in_stock":1,"from_price":100.0,"image":"https://x.example/a.jpg","books":[book]}
    return {"generated_at":"2026-12-25T20:00:00+00:00","stores":{"bkm":{"name":"BKM Kitap","status":"ok","checked_at":"2026-12-25T20:00:00+00:00","products":1}},"series":[entry]}


PAGE='<html><head><style>a{}</style>\n</head>\n<body><div class="wrap">\n  <p>manga</p>\n</div>\n<script type="application/json" id="catalog-data">{}</script>\n</body>\n</html>\n'


class Page(unittest.TestCase):
    def test_embedded_data_is_safe_and_readable(self):
        page=s.add_comics(PAGE,catalog())
        raw=re.search(r'id="comics-data">(.*?)</script>',page,re.S)[1]
        data=json.loads(raw);book=data["series"][0][9][0]
        self.assertEqual((book[1],book[4],book[7][0][:3]),("Saga </script> 1",None,[0,"/saga-1",100.0]))
        self.assertEqual(data["stores"][0]["base"]+book[7][0][1],"https://www.bkmkitap.com/saga-1")

    def test_manga_stays_first_and_each_mode_is_separate(self):
        page=s.add_comics(PAGE,catalog())
        self.assertLess(page.index('id="mode-manga"'),page.index("<p>manga</p>"))
        self.assertLess(page.index("<p>manga</p>"),page.index('id="mode-comics" hidden'))
        self.assertEqual((page.count("<div"),page.count('class="modes"')),(page.count("</div>"),1))

    def test_links_to_other_sites_are_refused(self):
        for url in ("http://www.bkmkitap.com/x","https://evil.example/x","javascript:alert(1)"):
            with self.assertRaises(ValueError):s.compact(catalog(url=url))


if __name__=="__main__":
    unittest.main()

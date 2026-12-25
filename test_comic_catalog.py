import json
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path

import comic_catalog as k
from comic_authors import isbn10,match_answers
from comic_stores import item,write_json

NOW=datetime(2026,12,25,20,tzinfo=timezone.utc)


class Titles(unittest.TestCase):
    def check(self,title,series,volume,subtitle=None):
        parsed=k.parse_title(title)
        self.assertEqual((k.series_key(parsed["series"]),parsed["volume"]),(k.series_key(series),volume),title)
        if subtitle is not None:self.assertEqual(k.norm(parsed["subtitle"]),k.norm(subtitle),title)

    def test_volume_numbers_as_stores_write_them(self):
        for row in [("Invincible Cilt 8 - En Sevdiğim Marslı","Invincible",8,"En Sevdiğim Marslı"),
                    ("Invincible 1 / Aile Meseleleri","Invincible",1,"Aile Meseleleri"),
                    ("Ultimate X-men - 2 Atom'un Çocukları Dükkan Özel Kapak","Ultimate X-Men",2,"Atom'un Çocukları"),
                    ("A Game of Thrones - Taht Oyunları 1. Cilt","A Game of Thrones - Taht Oyunları",1,""),
                    ("Rick and Morty 27","Rick and Morty",27,""),("Saga Cilt:4","Saga",4,""),
                    ("Absolute Batman Vol. 2: Abomination [HC]","Absolute Batman",2,"Abomination"),
                    ("X-Men by Jed MacKay Vol. 4: Age of Revelation","X-Men",4,"Age of Revelation"),
                    ("Swamp Thing, Volume 6: The Sureen","Swamp Thing",6,"The Sureen"),
                    ("Batman by Tom King Book Two","Batman",2,""),("Marvel Action Avengers-2","Marvel Action Avengers",2,""),
                    ("Star Wars-Darth Maul 003","Star Wars-Darth Maul",3,""),
                    ("Amazing Spider-Man Vol. 5 Cilt 7 - 2099","Amazing Spider-Man Vol. 5",7,"2099")]:
            self.check(*row)

    def test_numbers_that_are_not_volumes(self):
        for title in ("Spider-Man 2099","100 Bullets","X-Men '97","Batman '66","Quicksilver: No Surrender (Quicksilver: No Surrender (2018))"):
            self.assertIsNone(k.parse_title(title)["volume"],title)

    def test_flags(self):
        self.assertIn("variant",k.parse_title("Absolute Flash 1 İki Dünyadan B Kapak")["flags"])
        self.assertIn("set",k.parse_title("Dövüş Kulübü 2 Toplu Set")["flags"])
        self.assertIn("hard",k.parse_title("Batman Vol. 1: Daylight HC")["flags"])


def rec(title,authors=(),store="bkm",isbn=None,publisher="JBC Yayıncılık",language="tr",**fields):
    return item(f"https://{store}/{title}",title,publisher=publisher,isbn=isbn,**({"stock":"in","price":100.0}|fields))|{
        "store":store,"language":language,"authors":list(authors),"parsed":k.parse_title(title),"checked_at":NOW.isoformat()}


STORES={"bkm":{"status":"ok"},"dr":{"status":"ok"},"arkabahce":{"status":"stale"}}


class Joining(unittest.TestCase):
    def names(self,groups):
        return sorted(sorted(r["title"] for r in g) for g in groups)

    def test_same_name_and_number_by_different_writers_are_different_series(self):
        snyder=[rec(f"Batman Vol. {n}: S{n}x",["Scott Snyder","Greg Capullo"]) for n in (1,2,3)]
        king=[rec(f"Batman Vol. {n}: K{n}x",["Tom King"]) for n in (1,2)]
        self.assertEqual(self.names(k.cluster(snyder+king)),self.names([snyder,king]))

    def test_another_writer_continuing_the_numbering_stays_in_the_series(self):
        first=[rec(f"Rick and Morty {n}",["Zac Gorman"]) for n in range(1,8)]
        second=[rec(f"Rick and Morty {n}",["Kyle Starks"]) for n in range(8,12)]
        self.assertEqual(len(k.cluster(first+second)),1)

    def test_unknown_one_shot_stands_alone_but_numbered_volume_joins_the_only_run(self):
        run=[rec(f"Daredevil Cilt {n}",["Frank Miller"]) for n in (1,2)]
        groups=k.cluster(run+[rec("Daredevil Cilt 3"),rec("Daredevil: Sarı")])
        self.assertEqual(sorted(len(g) for g in groups),[1,3])

    def test_one_volume_with_two_different_books_is_not_priced_together(self):
        books=k.join_books([rec("Batman Vol. 1: Daylight"),rec("Batman Vol. 1: I Am Gotham"),rec("Batman Vol. 1",store="dr"),rec("Batman 1: Daylight B Kapak",store="dr")])
        self.assertEqual(sorted(len(v) for v in books.values()),[1,3])

    def test_counts_only_listed_volumes_and_prices_only_fresh_stock(self):
        old=(NOW-timedelta(days=30)).isoformat()
        records=[rec("Saga Cilt 1",price=90.0,stock="out"),rec("Saga Cilt 1",store="dr",price=120.0),rec("Saga Cilt 2",stock="out"),
                 rec("Saga Cilt 3",store="arkabahce",price=10.0)|{"checked_at":old},rec("Saga Cilt 4",price=80.0)|{"checked_at":old},rec("Saga Kutulu Set",price=5.0)]
        entry=k.series_entry("tr",records,(NOW-timedelta(days=7)).isoformat(),STORES)
        self.assertEqual((entry["in_stock"],entry["total"]),(1,4))
        first=entry["books"][0]
        self.assertEqual((first["best"],first["offers"][0]["store"],first["offers"][-1]["stock"]),(120.0,"dr","out"))
        self.assertTrue(next(b for b in entry["books"] if b["volume"]==3)["offers"][0]["stale"])

    def test_one_book_credited_to_writer_and_artist_stays_one_book(self):
        rows=[rec("Catwoman & Ruh Hırsızı",["Louise Simonson"],publisher="Epsilon Yayınevi"),rec("DC Catwoman - Ruh Hırsızı",["Samantha Dodge"],store="dr",publisher="Epsilon")]
        k.same_series_name(rows);self.assertEqual(len({k.series_key(r["parsed"]["series"]) for r in rows}),1)
        self.assertEqual((len(k.cluster(rows)),len(k.join_books(rows))),(1,1))
        self.assertEqual(k.series_key("Thor and Loki: Çifte Bela"),k.series_key("Thor ve Loki: Çifte Bela"))

    def test_subtitles_of_one_volume(self):
        for a,b,same in [("American Son","Kraven'in Son Avı",False),("Get Back Up","Back to Basics",False),("Black Widow","Black Widov",True),
                         ("Köle Tacirl","Köle Tacirleri",True),("Gezegene Hoş Geldin","Gezegene Hoşgeldin",True),("","Deli Cesareti",True),
                         ("Hayalet Çemberi","Dostlar ve Düşmanlar ya da Hasat - Hayalet Çemberleri",True)]:
            self.assertEqual(k.same_subtitle(a,b),same,(a,b))

    def test_one_isbn_is_one_book_however_the_series_is_spelled(self):
        slott=[rec(f"Fantastic Four Cilt {n} - T{n}xx",["Dan Slott"],isbn=f"97860500000{n}6") for n in (1,3,4)]
        other=[rec("Fantastik Dörtlü Cilt 1 / T1xx",["Dan Slott"],store="dr",isbn="9786050000016"),rec("Fantastik Four 2",["Dan Slott"],store="dr",isbn="9786050000099")]
        bundle=[rec("Fantastic Four 1-3-4 Cilt Set",store="x",isbn="9786050000016")]
        groups=k.gather_isbns([slott,other,bundle])
        self.assertEqual([len(g) for g in groups],[5,1])
        self.assertEqual(sorted(r["parsed"]["volume"] for r in groups[0]),[1,1,2,3,4])
        self.assertEqual({r["parsed"]["series"] for r in groups[0]},{"Fantastic Four"});self.assertIsNone(bundle[0]["isbn"])

    def test_writers_with_different_isbns_are_not_joined(self):
        hickman=[rec(f"Fantastik Dörtlü Cilt {n}",["Jonathan Hickman"],isbn=f"97860500000{n}6") for n in range(1,7)]+[rec("Fantastik Dörtlü 2",["Jonathan Hickman"],store="dr")]
        grimm=[rec("Fantastik Dörtlü Cilt 2 - Bay ve Bayan Grimm",["Dan Slott"],isbn="9786050000099")]
        self.assertEqual(len(k.cluster(hickman+grimm)),2)
        layman=[rec(f"Chew Cilt {n} - T{n}xx",["John Layman"]) for n in (2,3,4,5)]
        self.assertEqual(len(k.cluster(layman+[rec("Chew Cilt 1 - Lezzetçiler",["Rob Guillory"])])),1)

    def test_issue_volume_and_omnibus_with_one_number_are_three_books(self):
        rows=[rec("All-Star Batman Cilt 1: Can Düşmanım",price=500.0),rec("All-Star Batman Sayı 1",price=125.0),rec("All-Star Batman Sayı 1",store="dr",price=110.0),
              rec("All-Star Batman Sayı: 1",store="kitapyurdu",price=None),rec("All-Star Batman Omnibus Cilt 1",store="edessa",price=520.0)]
        books=k.join_books(rows).values();self.assertEqual(sorted(len(b) for b in books),[1,1,3])
        # The same cover price: one store simply calls the volume an issue.
        self.assertEqual(len(k.join_books([rec("Saga Cilt 2",price=300.0),rec("Saga Sayı 2",store="dr",price=280.0)])),1)
        self.assertEqual(len(k.join_books([rec("Monstress Volume 1",price=549.0),rec("Monstress Book One",store="dr",price=2749.0)])),2)

    def test_a_run_that_changes_writer_every_volume_stays_one_series(self):
        first=[rec(f"Avenging Spider-Man Cilt {n}",["Zeb Wells"]) for n in (1,2,3,4)]
        rest=[rec("Avenging Spider-Man Cilt 7",["Rob Williams"]),rec("Avenging Spider-Man Cilt 6",["Cullen Bunn"]),rec("Avenging Spider-Man Cilt 5",["Kelly Sue DeConnick"])]
        nameless=[rec(f"Avenging Spider-Man Cilt 0{n} - T{n}xx",store="gerekliseyler") for n in (2,6)]
        groups=k.cluster(first+rest+nameless)
        self.assertEqual(len(groups),1);self.assertEqual(len(k.join_books(groups[0])),7)
        # A new writer who starts again at 1 is a new series.
        self.assertEqual(len(k.cluster(first+[rec(f"Avenging Spider-Man Cilt {n} - Y{n}xx",["Dan Slott"]) for n in (1,2)])),2)
        self.assertEqual(k.parse_title("Star Wars: Direniş Çağı - Rey (Kapak değişebilir)")["title"],"Star Wars: Direniş Çağı - Rey")

    def test_writer_and_artist_credits_do_not_split_a_short_run(self):
        air=[rec("Air 1",["G. Willow Wilson"]),rec("Air 2",["M. K. Perker"])]
        self.assertEqual(len(k.cluster(air)),1)
        self.assertEqual(len(k.cluster(air+[rec("Air 2 - Y2xx",["Kurt Busiek"])])),3)
        self.assertEqual(len(k.cluster([rec("Air 1",["G. Willow Wilson"]),rec("Air 9",["M. K. Perker"])])),2)
        self.assertEqual(len(k.cluster([rec("Thor Vol. 1",["Jason Aaron"],language="en"),rec("Thor Vol. 2",["Donny Cates"],language="en")])),2)

    def test_isbn_follows_the_volume_title(self):
        rows=[rec("Captain America 2: Maria Hill'in Mahkemesi",isbn="9786050000016"),rec("Captain America Steve Rogers Cilt 2 - Maria Hill’in Mahkemesi",store="dr"),
              rec("Captain America 3: Maria Hill'in Mahkemesi",store="dr"),rec("Thor 2: Maria Hill'in Mahkemesi",store="dr"),
              rec("Injustice Beşinci Yıl Cilt 2 Tanrılar Aramızda",isbn="9786050000023"),rec("Injustice Dördüncü Yıl Cilt 2 Tanrılar Aramızda",store="dr")]
        k.share_volume_isbns(rows);self.assertEqual([bool(r["isbn"]) for r in rows],[True,True,False,False,True,False])

    def test_a_writer_is_not_a_volume_title(self):
        rows=k.drop_writer_subtitles([rec("Fantastik Dörtlü 2 - Jonathan Hıckman",["Jonathan Hickman"]),rec("Saga 2 - Kaçış",["Brian K. Vaughan"])])
        self.assertEqual([r["parsed"]["subtitle"] for r in rows],["","Kaçış"])

    def test_short_spellings_of_a_writer_are_dropped(self):
        self.assertEqual(k.distinct_people(["James Tynion iv","James Tynion"]),["James Tynion iv"])
        self.assertEqual(k.distinct_people(["Ellis","Warren Ellis","Tom King"]),["Warren Ellis","Tom King"])

    def test_single_issues_are_not_called_volumes(self):
        self.assertEqual(k.unit([rec("Rick and Morty Sayı 1"),rec("Rick and Morty #2"),rec("Rick and Morty 3")]),"issue")
        self.assertEqual(k.unit([rec("Saga Cilt 1"),rec("Saga 2")]),"volume")

    def test_publisher_is_borrowed_from_the_same_isbn_or_its_prefix(self):
        marvel=[rec(f"M{n}",isbn=f"978130290000{n}",publisher="Marvel Comics") for n in range(5)]
        rows=[rec("A",isbn="9781302900003",publisher=None),rec("B",isbn="9781302955557",publisher=None),rec("C",isbn="9780000000002",publisher=None)]
        k.borrow_publishers(marvel+rows);self.assertEqual([r["publisher"] for r in rows],["Marvel Comics","Marvel Comics",None])

    def test_store_placeholder_pictures_are_not_covers(self):
        rows=[rec(f"K{n}",image="https://bkm/yok.jpg") for n in range(5)]+[rec("Saga 1",image="https://bkm/saga.jpg")]
        k.drop_placeholders(rows);self.assertEqual([r["image"] for r in rows],[None]*5+["https://bkm/saga.jpg"])
        gone=[{"store":"arkabahce","image":"https://www.arkabahce.com.tr/image/data/afar.jpg"}]
        k.drop_placeholders(gone);self.assertIsNone(gone[0]["image"])

    def test_stock_read_long_ago_from_a_product_page_is_unknown_again(self):
        fresh=(NOW-timedelta(days=3)).isoformat();old=(NOW-timedelta(days=5)).isoformat()
        self.assertEqual([k.offer(rec("Saga 1",stock_at=at),fresh,STORES)["stock"] for at in (NOW.isoformat(),old)],["in","unknown"])

    def test_isbn_is_shared_only_when_unambiguous(self):
        rows=k.share_isbns([rec("Saga Cilt 1",["Brian K. Vaughan"],isbn="9786050000016"),rec("Saga Cilt 1",store="dr"),
                            rec("Joker",isbn="9786050000023"),rec("Joker",isbn="9786050000030",store="x"),rec("Joker",store="dr")])
        self.assertEqual((rows[1]["isbn"],rows[1]["authors"],rows[4]["isbn"]),("9786050000016",["Brian K. Vaughan"],None))
        chew=k.share_isbns([rec("Chew 2",[a],store=s,isbn="9786050000016") for a,s in (("John Layman","bkm"),("Rob Guillory","dr"),("John Layman","edessa"))])
        self.assertEqual({tuple(r["authors"]) for r in chew},{("John Layman",)})


class Selection(unittest.TestCase):
    def setUp(self):
        self.rules=k.Rules(manga=None);self.rules.manga={"iblis keser".replace(" ","")};self.rules.writers={"jeff lemire"}

    def decide(self,*args,**kwargs):
        return self.rules.decide(rec(*args,**kwargs))

    def test_american_comics_only(self):
        self.assertEqual(self.decide("Batman: Lanet"),(True,"franchise"))
        self.assertEqual(self.decide("Sualtı Kaynakçısı",["Jeff Lemire"]),(True,"american_writer"))
        self.assertEqual(self.decide("Saga Vol. 1",publisher="Image Comics",language="en"),(True,"american_publisher"))
        for title,fields in [("Tex Willer Sayı 42",{}),("İblis Keser 13. Cilt",{}),("Hababam Sınıfı",{}),
                             ("Batman Boyama Kitabı",{}),("Batman ve Dostları",{"publisher":"Parıltı Yayınları"}),
                             ("Berserk Volume 1",{"publisher":"Dark Horse Manga","language":"en"}),
                             ("Lucky Luke 1",{"publisher":"Cinebook, Ltd","language":"en"}),("Berserk Deluxe Volume 10",{"publisher":"Dark Horse Comics,U.S.","language":"en"})]:
            self.assertFalse(self.decide(title,**fields)[0],title)

    def test_a_distributor_name_needs_an_american_title(self):
        for title,publisher,wanted in [("Thor: Son of Asgard","Benjamin R. Miller",True),("Absolute Sandman: Volume 1","Random House",True),
                ("Blue Period 6","Random House",False),("The Invincible Kingdom","Random House",False),("Marvel The Avengers The Ultimate Character Guide","Dorling Kindersley Publisher",False),
                ("Secret Invasion","Panini - Marvel",True),("Deadpool: Samurai Vol. 1","Viz Media, Subs. of Shogakukan Inc",False)]:
            self.assertEqual(self.decide(title,publisher=publisher,language="en")[0],wanted,title)

    def test_turkish_editions_among_the_english_books_of_a_store(self):
        with tempfile.TemporaryDirectory() as folder:
            def language(store,**row):
                k.write_json(Path(folder)/f"stores/{store}.json",{"status":"ok","items":[{"url":"u","title":"Wolverine Cilt - 2","publisher":"Presstij Kitap","author":None,"isbn":None,"language":"en"}|row]})
                return next(r for r in k.load_records(Path(folder),self.rules)[0] if r["store"]==store)["language"]
            self.assertEqual([language("dr"),language("arkabahce",isbn="9786259000001"),language("dr",publisher="Marvell"),language("arkabahce",isbn="9781302900003")],["tr","tr","en","en"])

    def test_short_publisher_names_are_the_same_house(self):
        self.assertEqual({k.imprint(x) for x in ("Arkabahçe","ARKA BAHÇE YAYINCILIK","Arka Bahçe Yayıncılık")},{"arkabahce"})
        self.assertEqual(self.decide("Batman: Lanet",publisher="Epsilon"),self.decide("Batman: Lanet",publisher="Epsilon Yayınevi"))

    def test_surname_first_names_are_turned_around(self):
        self.assertEqual(k.natural_order("Snyder Scott Capullo Greg",["Scott Snyder","Greg Capullo"]),["Scott Snyder","Greg Capullo"])
        self.assertEqual(k.natural_order("Soule Charles Saiz Jesus",[]),["Charles Soule","Jesus Saiz"])


class Catalogue(unittest.TestCase):
    def test_build_from_snapshots_marks_failed_stores(self):
        with tempfile.TemporaryDirectory() as folder:
            row=lambda url,title,**f:item(url,title,publisher="Marmara Çizgi",author="Robert Kirkman",stock="in",**f)|{"language":None,"checked_at":NOW.isoformat()}
            write_json(Path(folder)/"stores/bkm.json",{"status":"ok","checked_at":NOW.isoformat(),"items":[row("https://b/1","Yürüyen Ölüler Cilt 1",price=200.0,isbn="9786050000016")]})
            write_json(Path(folder)/"stores/dr.json",{"status":"stale","error":"403","checked_at":None,"items":[row("https://d/1","Yürüyen Ölüler 1",price=150.0)|{"checked_at":(NOW-timedelta(days=4)).isoformat()}]})
            catalog=k.build(Path(folder),k.Rules(manga=None),today=NOW)
            self.assertEqual(len(catalog["series"]),1)
            book=catalog["series"][0]["books"][0]
            self.assertEqual((book["best"],[o["stale"] for o in book["offers"]]),(200.0,[False,True]))
            self.assertIn("Yürüyen",json.dumps(catalog,ensure_ascii=False));self.assertIn("D&R",k.report(catalog))


class OpenLibrary(unittest.TestCase):
    def test_answers_are_matched_by_either_isbn_form(self):
        isbn="9781401207526"
        self.assertEqual(match_answers([isbn,"9781785867637"],[{"isbn":[isbn10(isbn)],"author_name":["Alan  Moore"]}]),{isbn:["Alan Moore"],"9781785867637":[]})


if __name__=="__main__":
    unittest.main()

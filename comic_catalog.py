"""Turn store snapshots into comic series with per-volume offers.

    python comic_catalog.py            # writes data/comics/catalog.json and report.md

Selection follows comic_rules.json: American comics only (Marvel, DC, Image and similar).
Books are joined into a series when their series names match and their writers do not
contradict each other. A series only counts books that a store lists; it never claims how
many volumes the original run has.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import unicodedata
from collections import Counter,defaultdict
from datetime import datetime,timedelta,timezone
from difflib import SequenceMatcher
from os.path import commonprefix
from pathlib import Path

from comic_authors import load as load_authors
from comic_stores import DATA,ROOT,STORES,now,read_snapshot,write_json

RULES=ROOT/"comic_rules.json"
MANGA=ROOT/"data/exports/series_updates.json"
MAX_AGE_DAYS=3
TURKISH_ISBN=("978605","978975","978625","978994")
# Names under which single stores list a well-known house.
SPELLINGS={"marvell":"Marvel Comics","dark horse comics u s":"Dark Horse Comics","idea and design works":"IDW Publishing","boom studio":"BOOM! Studios"}
FOLD=str.maketrans({"ı":"i","İ":"i","ş":"s","Ş":"s","ğ":"g","Ğ":"g","ç":"c","Ç":"c","ö":"o","Ö":"o","ü":"u","Ü":"u"})


def norm(text):
    text=unicodedata.normalize("NFKD",(text or "").translate(FOLD).casefold())
    text="".join(ch for ch in text if not unicodedata.combining(ch)).replace("&"," and ")
    return re.sub(r"[^a-z0-9]+"," ",re.sub(r"[’'`]","'",text)).strip()


def has_phrase(text,phrase):
    return f" {phrase.strip()} " in f" {text} "


# ---------------------------------------------------------------- titles

NUMBER=r"(\d{1,3})(?!\d)"
WORD=r"(?:cilt|sayı|sayi|kitap|bölüm|bolum|volume|vol|book|part|tp|issue)"
AFTER=re.compile(rf"[\s,:;/(\-–#]*\b{WORD}\b\s*[.:#]?\s*{NUMBER}",re.I)
BEFORE=re.compile(rf"[\s,:;/(\-–#]+{NUMBER}\s*[.)]?\s*{WORD}\b\.?",re.I)
ROMAN=re.compile(rf"[\s,:;/(\-–]*\b(?:cilt|volume|vol|book)\b\s*[.:]?\s*(one|two|three|four|five|six|seven|eight|nine|ten|viii|vii|vi|iv|ix|iii|ii|i|v|x)\b",re.I)
WORDS={"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"ten":10,
       "i":1,"ii":2,"iii":3,"iv":4,"v":5,"vi":6,"vii":7,"viii":8,"ix":9,"x":10}
# "Rick and Morty 27", "Ultimate X-Men - 2 Atom'un Çocukları", "Invincible 1 / Aile Meseleleri".
BARE=re.compile(r"^(?P<name>.*?[^\W\d].*?)(?:\s*[-–#:/]?\s+#?|\s*[-–#]\s*)(?P<number>\d{1,2}|0\d\d)(?=\s*$|\s*[-–:/(.]|\s+[A-ZÇĞİÖŞÜ])")
# "Quicksilver: No Surrender (Quicksilver: No Surrender (2018))" repeats the series with its year.
REPEAT=re.compile(r"\s*\((?:[^()]*\((?:19|20)\d\d\)?\)?|(?:19|20)\d\d)\)?\s*$")
NOT_VOLUMES=re.compile(r"(?i)\b(?:x-?men|spider-?man|batman)\s*['’]?\s*(?:66|89|92|94|97)\b|\bnew 52\b|\bearth\s*\d+|\bdünya\s*\d+|\barea 51\b|\bdistrict \d+|\bagent 47\b|\b[a-z]+ of \d+\b|\b\d+\s*(?:years|yıl|days|gün|nights|gece)\b")
EDITION=re.compile(r"(?i)\(\s*(?:çizgi roman|kapak değişebilir|kuşe|ana kapak|graphic novel|new|yeni|deluxe|special|ciltli|sert kapak|[a-z] kapak|varyant|variant|özel)[^)]*\)|\[[^\]]*\]|\b(?:new printing|(?:dm )?variant(?: cover)?|varyant(?: kapak)?|dükkan özel(?: kapak)?|özel kapak|[a-d] kapak|alternatif kapak|sert kapak|karton kapak|ana kapak|kuşe(?: kağıt)?|ciltli|şömizli|hardcover|paperback|softcover|hc|tpb|tp|sc)\b")
HARD=re.compile(r"(?i)\b(?:hc|hardcover|ciltli|sert kapak|deluxe|omnibus)\b")
SPECIAL_COVER=re.compile(r"(?i)varyant|variant|özel kapak|dükkan özel|\b[b-d] kapak|alternatif kapak")
SETS=re.compile(r"(?i)\b(?:set(?:i|li)?|box set|boxed set|takım|kutulu|slipcase)\b|\b\d+\s*(?:kitap|cilt)\s*(?:set|takım|bir arada)|\b\d+\s*[-–]\s*\d+\.?\s*(?:cilt|sayı|kitap)|\bcilt(?:ler)?\s*\d+\s*[-–]\s*\d+")
# Lines that collect many writers under one name.
COLLECTIONS=re.compile(r"\b(?:epic collection|modern era|dc finest|marvel masterworks|omnibus|the complete collection|complete collection|dc compact|premier collection|library edition|library collection|legacy edition|classic$)\b")
BY_WRITER=re.compile(r"(?i)\s+by\s+(?=[A-Z])[^:,(]*$")


def tidy(text):
    return re.sub(r"\s+"," ",text.replace("\\'","'")).strip(" \t-–:;,./|#(")


def parse_title(raw):
    """Split a store title into series name, volume number and subtitle."""
    title=tidy(re.sub(r"&\s*amp\b;?","&",html.unescape(html.unescape(raw))))
    flags=[]
    if SETS.search(title):flags.append("set")
    if SPECIAL_COVER.search(title):flags.append("variant")
    if HARD.search(title):flags.append("hard")
    plain=tidy(EDITION.sub(" ",REPEAT.sub("",title))) or title
    # Stores sometimes print the whole title twice.
    half=len(plain)//2
    if half>8 and plain[:half].strip()==plain[half:].strip():plain=plain[:half].strip()
    volume=None;name=plain;rest=""
    masked=NOT_VOLUMES.sub(lambda m:re.sub(r"\d","§",m[0]),plain)
    for pattern in (AFTER,BEFORE,ROMAN):
        # "Amazing Spider-Man Vol. 5 Cilt 7": the run is Vol. 5, the book is number 7.
        found=list(pattern.finditer(masked));match=found[0] if found else None
        if len(found)>1 and re.search(r"(?i)\bvol",found[0][0]) and re.search(r"(?i)cilt|say[ıi]|book",found[1][0]) and not tidy(plain[found[0].end():found[1].start()]):
            match=found[1]
        if match:
            value=match[1].lower()
            volume=WORDS.get(value) if value in WORDS else int(value)
            name,rest=plain[:match.start()],plain[match.end():]
            if not tidy(name):name,rest=rest,""
            break
    else:
        match=BARE.match(masked)
        if match and int(match["number"])>0:
            volume=int(match["number"]);name=plain[:match.end("name")];rest=plain[match.end("number"):]
    name,rest=tidy(name),tidy(rest)
    if volume is None:
        head,separator,tail=plain.partition(":")
        if separator and len(norm(head))>=3:name,rest=tidy(head),tidy(tail)
        else:
            parts=re.split(r"\s[-–/]\s",plain,maxsplit=1)
            if len(parts)==2 and len(norm(parts[0]))>=3:name,rest=tidy(parts[0]),tidy(parts[1])
    return {"title":plain,"series":BY_WRITER.sub("",name).rstrip(" &") or name,"volume":volume,"subtitle":rest,"flags":flags}


def series_key(name):
    words=norm(name).split()
    if len(words)>1 and words[0] in ("the","a"):words=words[1:]
    # "Thor and Loki", "Thor ve Loki", "Thor & Loki".
    words=[w for w in words if w not in ("and","ve")] or words
    if len(words)>1 and words[-1] in ("cilt","sayi","kitap","vol","volume","comics","serisi"):words=words[:-1]
    # Spelling variants of the same hero: "Spiderman", "Spider Man"; "X Men", "Xmen".
    return "".join(words)


# ---------------------------------------------------------------- writers

NOBODY={"","kolektif","komisyon","various","various artists","anonim","derleme","marvel","marvel comics","dc comics","yazar yok","belirtilmemis","none","titan titan comics","diger"}


def people(names):
    """Comparable last names; order and accents differ between sources ('Snyder Scott')."""
    found=set()
    for name in names or []:
        value=norm(name)
        if value in NOBODY or re.search(r"\d|comics|publishing|various",value):continue
        found|={w for w in value.split() if len(w)>2}
    return found-{"various","and","jr","van","von","der","del","the","john","james","david","mark","brian","scott","tom","jeff","greg","michael","chris","peter","robert","paul","kevin","jason","matt","steve","dan","joe","alan","grant","frank","warren","garth","jim","bill","neil","charles","stan","kelly","kieron","jonathan","ryan","rick","gail","marv","mike","sean","josh","andy","tony","ben","adam","eric","george","marc","ed","al","gene","roy","len","gerry"}


def natural_order(name,known):
    """'Soule Charles Castiello Marco' lists surnames first; return the people it names."""
    words=name.split()
    if len(words)<4:return [name]
    present=set(norm(name).split())
    hits=[k for k in known if set(norm(k).split())<=present]
    if hits:return sorted(hits,key=lambda k:norm(name).find(norm(k).split()[-1]))
    return [f"{b} {a}" for a,b in zip(words[::2],words[1::2]) if norm(a) not in NOBODY] if len(words)%2==0 else []


def split_authors(text):
    if not text:return []
    return [p for p in (x.strip() for x in re.split(r"\s*[,;/|&]\s*|\s+ve\s+",text)) if p]


# ---------------------------------------------------------------- selection

def imprint(publisher):
    """Publisher without its generic words: 'MARMARA ÇİZGİ YAYINLARI' and 'Marmara Çizgi' are one."""
    words=norm(publisher).replace("arka bahce","arkabahce").split()
    return " ".join(w for w in words if not re.fullmatch(r"yayin\w*|kitap|kitabevi|kitaplari?|books?|basim|comics|publishing",w)) or " ".join(words)


class Rules:
    def __init__(self,path=RULES,manga=MANGA):
        raw=json.loads(Path(path).read_text(encoding="utf-8"))
        self.publishers={norm(x) for x in raw["publishers_en"]}
        self.turkish={imprint(x) for x in raw["turkish_comic_publishers"]}
        self.distributors={norm(x) for x in raw["distributors_en"]}
        self.deny_publishers={norm(x) for x in raw["deny_publishers"]}
        self.deny_titles=[norm(x) for x in raw["deny_titles"]]
        self.exact={norm(x) for x in raw["franchise_exact_only"]}
        self.franchises=[x for x in map(norm,raw["franchises"]) if x and x not in self.exact]
        self.include=[norm(x) for x in raw["force_include"]];self.exclude=[norm(x) for x in raw["force_exclude"]]
        self.deny_authors=set(raw["deny_authors"])
        self.manga=set();self.mangaka=set()
        if manga and Path(manga).exists():
            data=json.loads(Path(manga).read_text(encoding="utf-8"))
            for title,row in data.get("rows",{}).items():
                self.manga|={series_key(title),series_key(row[1] or "")}
            self.manga-={""}
        self.writers=set()

    def english(self,publisher):
        value=norm(publisher)
        return value in self.publishers or value.startswith(("marvel","dc comics","dark horse comics","image comics","idw","boom "))

    def is_manga(self,record):
        parts=[record["parsed"]["series"],*re.split(r"\s*[/–]\s*|\s-\s",record["parsed"]["title"])]
        return any(series_key(p) in self.manga or series_key(parse_title(p)["series"]) in self.manga for p in parts if p)

    def decide(self,record):
        """Return (accepted, reason) for one store record."""
        title,publisher=norm(record["title"]),norm(record["publisher"])
        if any(has_phrase(title,x) for x in self.include):return True,"listed"
        if any(has_phrase(title,x) for x in self.exclude):return False,"listed"
        if publisher in self.deny_publishers or "manga" in publisher.split():return False,"manga_publisher"
        if any(has_phrase(title,x) for x in self.deny_titles):return False,"not_a_comic_book"
        if self.is_manga(record):return False,"manga_series"
        if self.english(record["publisher"]):return True,"american_publisher"
        named=any(has_phrase(title,x) for x in self.franchises) or norm(record["parsed"]["series"]) in self.exact
        if record["language"]=="en":
            # Some stores print a distributor or a shelf name; then the title has to name an American comic.
            return (True,"franchise") if named and publisher in self.distributors else (False,"other_foreign_publisher")
        if imprint(record["publisher"]) not in self.turkish:return False,"other_publisher"
        if named:return True,"franchise"
        names=[norm(a) for a in record["authors"]]
        if any(n in self.writers for n in names[:2]):return True,"american_writer"
        return False,"not_american"


# ---------------------------------------------------------------- joining

def load_records(data=DATA,rules=None):
    """All plausible store records with parsed titles, writers and a language."""
    rules=rules or Rules();known=load_authors(data);records=[];stores={}
    credits=Counter(a for v in known.values() for a in v["authors"][:3])
    writers=[a for a,n in credits.items() if n>=2 and 2<=len(norm(a).split())<=4]
    for store,config in STORES.items():
        snapshot=read_snapshot(store,data)
        if not snapshot:continue
        stores[store]={"name":config["name"],"url":config["base"],"status":snapshot["status"],
            "checked_at":snapshot.get("checked_at"),"error":snapshot.get("error"),"products":len(snapshot["items"])}
        for row in snapshot["items"]:
            record=row|{"store":store,"parsed":parse_title(row["title"])}
            if norm(row["publisher"] or "")=="diger markalar":record["publisher"]=None  # "Other brands" shelf
            record["publisher"]=SPELLINGS.get(norm(record["publisher"] or ""),record["publisher"])
            isbn=row["isbn"] or ""
            language=row.get("language")
            if language is None:
                language="tr" if isbn.startswith(TURKISH_ISBN) else (
                    "en" if isbn.startswith(("9780","9781","9798")) or rules.english(row["publisher"]) else "tr")
            # Some Turkish editions stand among the English books of a store.
            if language=="en" and imprint(record["publisher"]) in rules.turkish and (isbn.startswith(TURKISH_ISBN) or store=="dr"):language="tr"
            record["language"]=language
            looked_up=(known.get(isbn) or {}).get("authors") or []
            record["authors"]=[a for a in looked_up if norm(a) not in rules.deny_authors] or [a for p in split_authors(row["author"]) for a in (
                natural_order(p,writers) if store=="arkabahce" and language=="en" else [p]) if norm(a) not in rules.deny_authors]
            records.append(record)
    borrow_publishers(records)
    # Writers of the American catalogue recognise Turkish editions whose titles were translated.
    counts=Counter(norm(a) for r in records if rules.english(r["publisher"]) and r["language"]=="en" for a in set(r["authors"][:2]))
    mangaka={norm(a) for r in records if r["language"]=="tr" and rules.is_manga(r) for a in r["authors"]}
    rules.writers={name for name,n in counts.items() if n>=2 and len(name.split())>=2 and name not in NOBODY|mangaka}
    return records,stores


def share_isbns(records):
    """Give a listing without an ISBN the one other stores state for the same book, and all
    listings of one ISBN the writers that most stores credit."""
    index=defaultdict(set);details=defaultdict(Counter)
    def key(r):return (r["language"],series_key(r["title"]),imprint(r["publisher"]) if r["publisher"] else "")
    for r in records:
        if r["isbn"]:
            index[key(r)].add(r["isbn"])
    for r in records:
        if not r["isbn"] and len(index.get(key(r),()))==1:
            r["isbn"]=next(iter(index[key(r)]));r["isbn_from"]="title_and_publisher"
        if r["isbn"] and r["authors"]:details[r["isbn"]][tuple(r["authors"])]+=1
    for r in records:
        if r["isbn"] in details:
            first=Counter()
            for names,n in details[r["isbn"]].items():first[norm(names[0])]+=n
            r["authors"]=list(max(details[r["isbn"]],key=lambda names:(first[norm(names[0])],details[r["isbn"]][names],names)))
    return records


def drop_writer_subtitles(records):
    """'Fantastik Dörtlü 2 - Jonathan Hickman', 'All-Star Batman 2 (DC Rebirth)': neither the
    writer nor the publishing line is the title of the volume."""
    for r in records:
        words=set(norm(r["parsed"]["subtitle"]).split())
        if words and (words<={"dc","universe","rebirth","new","52","yeni"} or words<=set(norm(" ".join(r["authors"])).split())):r["parsed"]["subtitle"]=""
    return records


def story_year(title):
    """'Injustice Dördüncü Yıl Cilt 2' and 'Injustice Beşinci Yıl Cilt 2' are different books."""
    match=re.search(r"\b(\w+) yil\b|\byil (\w+)",norm(title))
    return (match[1] or match[2]) if match else ""


def share_volume_isbns(records):
    """The same volume number and volume title at one publisher is one book, however the store
    spells the series ('Captain America 2: X', 'Captain America Steve Rogers 2 - X')."""
    index=defaultdict(list)
    for r in records:
        title=series_key(r["parsed"]["subtitle"])
        if r["parsed"]["volume"] is not None and len(title)>=6 and "rebirth" not in title and r["publisher"]:
            index[(r["language"],imprint(r["publisher"]),r["parsed"]["volume"],title)].append(r)
    for rows in index.values():
        known={r["isbn"] for r in rows if r["isbn"]}
        if len(known)!=1:continue
        names=set().union(*(tokens(r["parsed"]["series"]) for r in rows if r["isbn"]))
        years={story_year(r["title"]) for r in rows if r["isbn"]}
        for r in rows:
            if not r["isbn"] and tokens(r["parsed"]["series"])&names and story_year(r["title"]) in years:r["isbn"]=next(iter(known));r["isbn_from"]="volume_title"
    return records


def gather_isbns(groups):
    """Bring listings of one ISBN together when stores name the series differently.

    A listing moves to the largest series that has its ISBN and takes over the volume number
    used there. When most of a small series moves, the rest of it follows, unless its numbers
    clash. A set keeps its own entry even if the store gave it the barcode of one volume.
    """
    single={r["isbn"] for g in groups for r in g if r["isbn"] and "set" not in r["parsed"]["flags"]}
    for g in groups:
        for r in g:
            if r["isbn"] in single and "set" in r["parsed"]["flags"]:r["isbn"]=None
    size={id(g):(len({book_key(r) for r in g}),len(g)) for g in groups}
    homes={}
    for g in sorted(groups,key=lambda g:size[id(g)],reverse=True):
        for r in g:
            if r["isbn"]:homes.setdefault((r["language"],r["isbn"]),g)
    def adopt(r,target):
        twins=[x for x in target if x["isbn"]==r["isbn"]] if r["isbn"] else []
        if twins:
            best=max(twins,key=lambda x:(x["parsed"]["volume"] is not None,bool(x["parsed"]["subtitle"])))["parsed"]
            r["parsed"].update(series=best["series"],volume=best["volume"],subtitle=best["subtitle"])
        else:r["parsed"]["series"]=target[0]["parsed"]["series"]
        target.append(r)
    for g in sorted(groups,key=lambda g:size[id(g)]):
        leaving=defaultdict(list)
        for r in g:
            home=homes.get((r["language"],r["isbn"])) if r["isbn"] else None
            if home is not None and home is not g and any(tokens(r["title"])&tokens(x["title"]) for x in home if x["isbn"]==r["isbn"]):leaving[id(home)].append((r,home))
        for moved in leaving.values():
            home=moved[0][1];gone={id(r) for r,_ in moved};rest=[r for r in g if id(r) not in gone]
            for r,_ in moved:adopt(r,home)
            if rest and len(moved)>=len(rest) and house(rest)==house(home) and not conflict(home,rest):
                for r in rest:adopt(r,home)
                rest=[]
            g[:]=rest
    return [g for g in groups if g]


def borrow_publishers(records):
    """A store that lists no publisher gets the one other stores state for the same ISBN, or the
    one that owns the ISBN's publisher prefix (9781302 is always Marvel)."""
    exact={};prefixes=defaultdict(Counter);names={}
    for r in records:
        if r["isbn"] and r["publisher"]:
            word=imprint(r["publisher"])
            exact.setdefault(r["isbn"],r["publisher"]);names.setdefault(word,r["publisher"])
            for size in (7,8,9):prefixes[r["isbn"][:size]][word]+=1
    for r in records:
        if r["publisher"] or not r["isbn"]:continue
        r["publisher"]=exact.get(r["isbn"])
        for size in (9,8,7):
            if r["publisher"]:break
            counts=prefixes.get(r["isbn"][:size])
            if counts and sum(counts.values())>=5:
                word,n=counts.most_common(1)[0]
                if n>=0.95*sum(counts.values()):r["publisher"]=names[word]
    return records


def tokens(text):
    return {w for w in norm(text).split() if len(w)>2 and w not in ("the","and","cilt","sayi","kitap","vol")}


def same_subtitle(a,b):
    """Whether two listings of one volume number can be the same book. A missing subtitle fits any.

    Endings and small typos may differ ("Tacirl", "Tacirleri"; "Widov", "Widow"), but one shared
    everyday word is not enough ("American Son", "Kraven'in Son Avı").
    """
    x,y=tokens(a),tokens(b)
    if not x or not y:return True
    if len(x)>len(y):x,y=y,x
    alike=lambda v,w:v==w or len(commonprefix((v,w)))>=max(4,0.6*min(len(v),len(w)))
    if sum(any(alike(v,w) for w in y) for v in x)*2>len(x):return True
    return SequenceMatcher(None,norm(a).replace(" ",""),norm(b).replace(" ",""),autojunk=False).ratio()>=0.7


def conflict(first,second,strict=False):
    """Two runs both have some volume number, but as different books. Strictly, a volume title
    on one side only, or two ISBNs without volume titles, already mean different books."""
    def same(x,r):
        both=x["isbn"] and r["isbn"]
        if both and x["isbn"]==r["isbn"]:return True
        titled=[bool(tokens(y["parsed"]["subtitle"])) for y in (x,r)]
        if strict and (titled[0]!=titled[1] or both and not titled[0]):return False
        return same_subtitle(x["parsed"]["subtitle"],r["parsed"]["subtitle"])
    numbers=defaultdict(list)
    for r in first:
        if r["parsed"]["volume"] is not None:numbers[r["parsed"]["volume"]].append(r)
    for r in second:
        twins=numbers.get(r["parsed"]["volume"]) if r["parsed"]["volume"] is not None else None
        if twins and not any(same(x,r) for x in twins):
            return True
    return False


def numbers(group):
    return {r["parsed"]["volume"] for r in group if "set" not in r["parsed"]["flags"]}-{None}


def house(group):
    """Publisher of most records, by its first word ('MARMARA ÇİZGİ YAYINLARI', 'Marmara Çizgi')."""
    counts=Counter(imprint(r["publisher"]) for r in group if r["publisher"])
    return counts.most_common(1)[0][0] if counts else ""


def continues(run,group):
    """Whether another writer's books carry on the numbering of a run instead of being a new one."""
    own,other=numbers(run),numbers(group)
    if not own or not other or house(run)!=house(group):return False
    # One missing number in the middle: "Fantastic Four" 1, 3, 4 and a separate 2.
    if len(own)==3:return not own&other and all(min(own)<n<max(own) for n in other)
    if len(own)<3:return False
    if own&other and conflict(run,group,strict=True):return False
    if own&other and len(own&other)*2>len(other):return True
    inside=all(min(own)<n<max(own) for n in other) or max(other)==min(own)-1
    # "Avenging Spider-Man" 1-4 by one writer, 5 by the next.
    inside=inside or other==set(range(max(own)+1,max(own)+1+len(other)))
    return not own&other and (inside or (len(other)>=3 and min(other)>min(own) and min(other)<=max(own)+2))


def join_split_numbering(groups):
    """Turkish listings credit the writer of one volume and the artist of the next. When one
    publisher's runs of one name never share a number and together fill a sequence, they are one
    series: 'Air' 1 and 2, or 'Conan' 1-50. American series restart too often for this."""
    houses=defaultdict(list)
    for g in groups:
        if numbers(g) and house(g) and all(r["language"]=="tr" for r in g):houses[house(g)].append(g)
    for runs in houses.values():
        union=set().union(*(numbers(g) for g in runs))
        if len(runs)<2 or len(union)<sum(len(numbers(g)) for g in runs) or len(union)<0.6*(max(union)-min(union)+1):continue
        home=max(runs,key=len)
        for g in runs:
            if g is not home:home.extend(g);groups=[x for x in groups if x is not g]
    return groups


def same_series_name(records):
    """'Catwoman - Ruh Hırsızı' and 'Catwoman & Ruh Hırsızı' split into a series name and a
    subtitle differently; listings of one unnumbered book take the shortest series name."""
    same=defaultdict(list)
    for r in records:
        if r["parsed"]["volume"] is None and r["publisher"]:
            r["parsed"]["title"]=re.sub(r"^DC\s+(?=[A-ZÇĞİÖŞÜ])","",r["parsed"]["title"])
            same[(r["language"],imprint(r["publisher"]),series_key(r["parsed"]["title"]))].append(r)
    for rows in same.values():
        first=min((r["parsed"] for r in rows),key=lambda p:(len(series_key(p["series"])),p["series"]))
        for r in rows:r["parsed"].update(series=first["series"],subtitle=first["subtitle"])


def join_one_shots(groups):
    """One store credits the writer, another the artist: the same full title at the same
    publisher is still one book when it carries no volume number."""
    result=[];home={}
    for group in groups:
        keys={(imprint(r["publisher"]),series_key(r["parsed"]["title"])) for r in group
              if r["publisher"] and r["parsed"]["volume"] is None and "set" not in r["parsed"]["flags"]}
        target=next((home[k] for k in sorted(keys) if k in home),None) if not numbers(group) else None
        if target is None:result.append(group);target=group
        else:target.extend(group)
        for k in keys:home.setdefault(k,target)
    return result


def distinct_people(names):
    """Drop a shorter spelling of a person who is also listed in full ('Ellis', 'Warren Ellis')."""
    words=[set(norm(n).split()) for n in names]
    return [n for i,n in enumerate(names) if not any(words[i]<w or (words[i]==w and j<i) for j,w in enumerate(words) if j!=i)]


# Single issues are numbered "Sayı 3" or "#3", collected volumes "Cilt 3" or "Vol. 3".
ISSUE=re.compile(r"(?i)\b(?:say[ıi]|issue)\b|#\s*\d")
VOLUME=re.compile(r"(?i)\b(?:cilt|vol|volume|tp|tpb|book|kitap)\b")


def unit(records):
    titles=[r["title"] for r in records if r["parsed"]["volume"] is not None]
    issues=sum(bool(ISSUE.search(t)) for t in titles)
    return "issue" if issues>sum(bool(VOLUME.search(t)) and not ISSUE.search(t) for t in titles) else "volume"


def cluster(records):
    """Split records that share a series name into series, one per writer.

    A book with several credited people goes to the one credited most often under this
    name. Another writer's books join a run only when they fill or continue its numbering
    at the same publisher. A book without a known writer joins only when its ISBN, title
    or volume clearly belongs to a run; otherwise it stands alone.
    """
    credit=Counter(p for r in records for p in people(r["authors"][:3]))
    runs=defaultdict(list);unknown=[]
    for r in records:
        names=people(r["authors"][:3])
        if names:runs[max(names,key=lambda n:(credit[n],n))].append(r)
        else:unknown.append(r)
    merged=[]
    for group in sorted(runs.values(),key=len,reverse=True):
        home=next((m for m in merged if continues(m,group)),None)
        if home is None:merged.append(list(group))
        else:home.extend(group)
    # A joined volume can open the way for the next one: 1-4, then 5, then 6.
    changed=True
    while changed:
        changed=False
        for group in sorted((m for m in merged if numbers(m)),key=lambda m:min(numbers(m))):
            home=next((m for m in merged if m is not group and len(numbers(m))>len(numbers(group)) and continues(m,group)),None)
            if home is not None:
                home.extend(group);merged=[m for m in merged if m is not group];changed=True;break
    merged=join_one_shots(join_split_numbering(merged))
    numbered=[m for m in merged if numbers(m)];loose=[]
    for r in sorted(unknown,key=lambda r:r["parsed"]["volume"] is None):
        volume,title=r["parsed"]["volume"],series_key(r["parsed"]["title"])
        home=next((m for m in merged if any((r["isbn"] and x["isbn"]==r["isbn"]) or series_key(x["parsed"]["title"])==title for x in m)),None)
        if home is None and volume is not None:
            home=next((m for m in numbered if any(x["parsed"]["volume"]==volume and tokens(x["parsed"]["subtitle"])&tokens(r["parsed"]["subtitle"]) for x in m)),None)
            if home is None and len(numbered)==1 and not conflict(numbered[0],[r]):home=numbered[0]
            if home is None:home=next((m for m in numbered if continues(m,[r])),None)
        if home is None:loose.append(r)
        else:home.append(r)
    alone=defaultdict(list)
    for r in loose:alone["numbered" if r["parsed"]["volume"] is not None else series_key(r["parsed"]["title"])].append(r)
    return merged+list(alone.values())


def book_key(record):
    parsed=record["parsed"]
    if "set" in parsed["flags"]:return ("set",series_key(parsed["title"]))
    if parsed["volume"] is not None:return ("volume",parsed["volume"])
    return ("title",series_key(parsed["subtitle"] or parsed["title"]))


def form(title):
    """What a store calls the book: a single issue, a volume, a "Book One" or an omnibus."""
    if re.search(r"(?i)\bomnibus\b",title):return "omnibus"
    if re.search(rf"(?i)\bbook (?:\d|{'|'.join(w for w in WORDS if len(w)>2)})\b",title):return "book"
    return "issue" if ISSUE.search(title) and not VOLUME.search(title) else "volume" if VOLUME.search(title) else ""


def other_edition(a,b):
    """An omnibus is never the plain book. Otherwise two forms are two books only when the cover
    prices agree: stores also mix up 'Sayı' and 'Cilt' for one and the same book."""
    first,second=form(a["title"]),form(b["title"])
    if first==second:return False
    if "omnibus" in (first,second):return True
    prices=[r.get("list_price") or r.get("price") for r in (a,b)]
    return bool(first and second and all(prices) and max(prices)>1.5*min(prices))


def join_books(records):
    """Books of one series: the same ISBN, number or title means the same book, unless two
    listings of one number clearly carry different subtitles or are different editions."""
    books={};by_isbn={}
    for r in sorted(records,key=lambda r:(r["parsed"]["volume"] is None,not r["parsed"]["subtitle"],r["isbn"] is None)):
        key=by_isbn.get(r["isbn"]) if r["isbn"] else None
        if key is None:
            key=base=book_key(r)
            if base in books and base[0]=="volume":
                taken=[k for k in books if k[:2]==base]
                fits=[k for k in taken if any(same_subtitle(x["parsed"]["subtitle"],r["parsed"]["subtitle"]) for x in books[k]) and not any(other_edition(x,r) for x in books[k])]
                key=next((k for k in fits if any(form(x["title"])==form(r["title"]) for x in books[k])),fits[0] if fits else (*base,len(taken)+1))
        books.setdefault(key,[]).append(r)
        if r["isbn"]:by_isbn.setdefault(r["isbn"],key)
    return books


def best_title(values):
    """The most common spelling, never all capitals when avoidable; a title some store cut short loses."""
    counts=Counter(v for v in values if v)
    whole={v:n for v,n in counts.items() if not any(o!=v and o.startswith(v) and len(v)>=20 for o in counts)}
    return min(whole,key=lambda v:(v.isupper(),-whole[v],len(v),v)) if whole else ""


STOCK_ORDER={"in":0,"preorder":1,"out":2,"unknown":3}


def offer(record,fresh_after,stores):
    stale=(record.get("checked_at") or "")<fresh_after
    stock=record["stock"] if record.get("stock_at",fresh_after)>=fresh_after else "unknown"
    labels=[n for f,n in (("hard","Ciltli/özel baskı"),("variant","Farklı kapak")) if f in record["parsed"]["flags"]]
    price,full=record["price"],record["list_price"]
    discount=int(100*(1-price/full)+0.5) if price and full and full>price else record.get("discount") or 0
    return {"store":record["store"],"url":record["url"],"title":record["title"],"publisher":record["publisher"],"isbn":record["isbn"],
            "price":price,"list_price":full,"discount":discount,"stock":stock,"qty":record["qty"],
            "checked_at":record.get("checked_at"),"stale":stale,"labels":labels}


def build(data=DATA,rules=None,today=None):
    rules=rules or Rules();today=today or datetime.now(timezone.utc)
    fresh_after=(today-timedelta(days=MAX_AGE_DAYS)).isoformat(timespec="seconds")
    records,stores=load_records(data,rules);share_isbns(records);drop_placeholders(records)
    reasons=Counter();chosen=[]
    for r in records:
        accepted,reason=rules.decide(r);reasons[(accepted,reason)]+=1
        if accepted:chosen.append(r)
    drop_writer_subtitles(chosen);share_volume_isbns(chosen);same_series_name(chosen);families=defaultdict(list)
    for r in chosen:families[(r["language"],series_key(r["parsed"]["series"]))].append(r)
    groups=[]
    for members in families.values():
        name=norm(best_title(r["parsed"]["series"] for r in members))
        groups+=[members] if COLLECTIONS.search(name) else cluster(members)
    series=[series_entry(group[0]["language"],group,fresh_after,stores) for group in gather_isbns(groups)]
    for entry in series:entry["id"]=entry.pop("key")
    used=Counter()
    for entry in sorted(series,key=lambda s:(s["id"],-s["total"])):
        used[entry["id"]]+=1
        if used[entry["id"]]>1:entry["id"]+=f"-{used[entry['id']]}"
    series.sort(key=lambda s:(s["name"].casefold(),s["language"]))
    return {"generated_at":now(),"stores":stores,"series":series,
            "selection":[{"accepted":a,"reason":r,"records":n} for (a,r),n in reasons.most_common()]}


def title_case(text):
    """Turkish-aware capitals for names some stores write entirely in capitals."""
    if not text.isupper() or len(text)<=4:return text
    lower=text.replace("İ","i").replace("I","ı").lower()
    return " ".join(w[:1].replace("i","İ").replace("ı","I").upper()+w[1:] for w in lower.split())


def series_entry(language,records,fresh_after,stores):
    books=[]
    for (kind,value,*_),rows in join_books(records).items():
        offers=sorted((offer(r,fresh_after,stores) for r in rows),
            key=lambda o:(STOCK_ORDER[o["stock"]],o["stale"],o["price"] is None,o["price"] or 0,list(STORES).index(o["store"])))
        live=[o for o in offers if o["stock"]=="in" and o["price"] and not o["stale"]]
        subtitle=best_title(r["parsed"]["subtitle"] for r in rows)
        title=best_title(r["parsed"]["title"] for r in rows)
        books.append({"kind":kind,"volume":value if kind=="volume" else None,"title":title,"subtitle":subtitle,
            "unit":"omnibus" if all(form(r["title"])=="omnibus" for r in rows) else unit(rows) if any(form(r["title"]) in ("issue","volume") for r in rows) else None,
            "isbn":next((o["isbn"] for o in offers if o["isbn"]),None),"image":pick_image(rows),
            "in_stock":bool(live),"best":min((o["price"] for o in live),default=None),"offers":offers})
    books.sort(key=lambda b:({"volume":0,"title":1,"set":2}[b["kind"]],b["volume"] or 0,b["title"]))
    counted=[b for b in books if b["kind"]!="set"] or books
    name=best_title(r["parsed"]["series"] for r in records)
    if len(books)==1 and books[0]["volume"] is None:name=books[0]["title"]
    authors=Counter(a for r in records for a in dict.fromkeys(r["authors"][:2]) if people([a]) or (a and not re.search(r"\d|[Vv]arious|[Cc]omics",a) and norm(a) not in NOBODY))
    credited=sum(bool(r["authors"]) for r in records)
    credits=[a for i,(a,n) in enumerate(authors.most_common(2)) if i==0 or n*4>=credited]
    prices=[b["best"] for b in books if b["best"]]
    return {"key":f"{language}-{re.sub(r'[^a-z0-9]+','-',norm(name))[:60].strip('-')}","name":name,"language":language,
        "authors":distinct_people(credits),"unit":unit(records),"publisher":title_case(best_title(r["publisher"] for r in records)) or None,
        "total":len(counted),"in_stock":sum(b["in_stock"] for b in counted),"from_price":min(prices,default=None),
        "image":next((b["image"] for b in books if b["image"]),None),"books":books}


# Small covers first: some stores serve full-size scans.
IMAGE_ORDER=["bkm","dr","edessa","kitapsepeti","istanbulkitapcisi","arkabahce","kitapyurdu","gerekliseyler","homer"]


def drop_placeholders(records):
    """An image shown for many different products is the store's 'no cover' picture. The pictures
    Arkabahçe still lists under its old /image/ folder are gone from its server (404)."""
    uses=Counter((r["store"],r["image"]) for r in records if r["image"])
    for r in records:
        if r["image"] and (uses[(r["store"],r["image"])]>3 or "www.arkabahce.com.tr/image/" in r["image"]):r["image"]=None


def pick_image(rows):
    images={r["store"]:r["image"] for r in reversed(rows) if r["image"] and r["image"].startswith("https://")}
    return next((images[s] for s in IMAGE_ORDER if s in images),None)


def report(catalog):
    series=catalog["series"];books=[b for s in series for b in s["books"]]
    lines=["# Çizgi roman kataloğu","",f"Oluşturma: {catalog['generated_at']}","",
        f"- Seri: {len(series)} (Türkçe {sum(s['language']=='tr' for s in series)}, İngilizce {sum(s['language']=='en' for s in series)})",
        f"- Kitap: {len(books)}, stokta: {sum(b['in_stock'] for b in books)}",
        f"- Birden çok mağazada bulunan kitap: {sum(len({o['store'] for o in b['offers']})>1 for b in books)}","",
        "| Mağaza | Durum | Ürün | Son okuma |","|---|---|---|---|"]
    lines+=[f"| {s['name']} | {s['status']} | {s['products']} | {s['checked_at']} |" for s in catalog["stores"].values()]
    lines+=["","| Karar | Neden | Kayıt |","|---|---|---|"]
    lines+=[f"| {'alındı' if x['accepted'] else 'alınmadı'} | {x['reason']} | {x['records']} |" for x in catalog["selection"]]
    return "\n".join(lines)+"\n"


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data",type=Path,default=DATA)
    args=parser.parse_args()
    catalog=build(args.data)
    write_json(args.data/"catalog.json",catalog)
    (args.data/"report.md").write_text(report(catalog),encoding="utf-8")
    print(report(catalog))


if __name__=="__main__":
    main()

"""Writers of English editions, looked up by ISBN in Open Library (openlibrary.org).

Stores list English comics without their writers. The writer decides which books belong to
the same series, so each ISBN is asked once and the answer is kept in data/comics/authors.json
(an empty list means Open Library does not know the book; it is asked again after 60 days).
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import date,timedelta
from pathlib import Path

import httpx

from comic_stores import DATA,STORES,USER_AGENT,isbn13,read_snapshot,write_json

API="https://openlibrary.org/search.json"
BATCH=40


def load(data=DATA):
    path=Path(data)/"authors.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def isbn10(value):
    if not value.startswith("978"):return None
    body=value[3:12];rest=-sum((10-i)*int(ch) for i,ch in enumerate(body))%11
    return body+("X" if rest==10 else str(rest))


def pending(data,today):
    """English ISBNs that are unknown, or whose empty answer is old."""
    known=load(data);stale=(today-timedelta(days=60)).isoformat()
    wanted=[]
    for store in STORES:
        for row in (read_snapshot(store,data) or {"items":[]})["items"]:
            isbn=row["isbn"]
            if not isbn or not isbn.startswith(("9780","9781","9798")):continue
            entry=known.get(isbn)
            if entry is None or (not entry["authors"] and entry["checked"]<stale):wanted.append(isbn)
    return list(dict.fromkeys(wanted))


def match_answers(isbns,docs):
    """Assign each returned work to the requested ISBNs that it lists."""
    answers={i:[] for i in isbns}
    for doc in docs:
        listed={isbn13(x) for x in doc.get("isbn") or []}
        for isbn in isbns:
            if isbn in listed and not answers[isbn]:
                answers[isbn]=[re.sub(r"\s+"," ",a).strip() for a in doc.get("author_name") or []][:6]
    return answers


def update(data=DATA,limit=None,seconds=None):
    today=date.today();known=load(data);wanted=pending(data,today)[:limit];started=time.time();done=0
    with httpx.Client(headers={"User-Agent":USER_AGENT},timeout=40,follow_redirects=True) as client:
        for start in range(0,len(wanted),BATCH):
            if seconds and time.time()-started>seconds:break
            group=wanted[start:start+BATCH]
            forms=[f for i in group for f in (i,isbn10(i)) if f]
            for attempt in range(3):
                try:
                    response=client.get(API,params={"q":"isbn:("+" OR ".join(forms)+")","fields":"isbn,author_name","limit":BATCH*2})
                    response.raise_for_status();break
                except httpx.HTTPError as error:
                    failure=error;time.sleep(4*(attempt+1))
            else:
                print(f"Open Library: {failure!r}"[:160],flush=True);break
            for isbn,authors in match_answers(group,response.json().get("docs",[])).items():
                known[isbn]={"authors":authors,"checked":today.isoformat()}
            done+=len(group);write_json(Path(data)/"authors.json",known);time.sleep(1)
    found=sum(bool(known[i]["authors"]) for i in wanted[:done] if i in known)
    print(json.dumps({"asked":done,"found":found,"remaining":len(wanted)-done,"known":len(known)}),flush=True)
    return known


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data",type=Path,default=DATA)
    parser.add_argument("--limit",type=int)
    parser.add_argument("--seconds",type=int)
    args=parser.parse_args()
    update(args.data,args.limit,args.seconds)

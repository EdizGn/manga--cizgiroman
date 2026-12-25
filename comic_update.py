"""One command for the comics side: read the stores that are due, rebuild the catalogue and the page.

    python comic_update.py                                  # this computer only
    python comic_update.py --repo yayin                     # share snapshots with the published site
    python comic_update.py --repo . --base web/manga-base.html --output public/index.html   # in the cloud

With --repo the snapshots are exchanged through the `data` branch of that Git repository. The
cloud and the computer run the same command: each takes the newest snapshot of every store,
reads only the stores that still lack a good scan, and shares the result. A store that refuses
the cloud is therefore read by the computer the next time it runs. The branch holds a single
commit, so daily price files do not pile up in the history.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

import comic_authors
import comic_catalog
from comic_site import add_comics
from comic_stores import DATA,ROOT,STORES,carry_stock,due,in_parallel,read_isbns,read_snapshot,read_stock,scan_store,snapshot_path,without_isbn,write_json

BRANCH="data"
# Commits on the data branch never carry the name or address of the person running this.
IDENTITY={f"GIT_{role}_{field}":value for role in ("AUTHOR","COMMITTER") for field,value in (("NAME","comic-prices"),("EMAIL","comic-prices@users.noreply.github.com"))}


def git(repo,*args,env=None,data=None,check=True):
    done=subprocess.run(["git","-C",str(repo),*args],input=data,capture_output=True,env={**os.environ,**(env or {})})
    if check and done.returncode:
        raise RuntimeError(f"git {args[0]}: {done.stderr.decode('utf-8','replace').strip()[-300:]}")
    return done.stdout if done.returncode==0 else None


def newest(first,second):
    """The better of two snapshots of one store, keeping stock read from product pages by either."""
    if not first or not second:return first or second
    rank=lambda s:(s.get("checked_at") or "",s["status"]=="ok",max((r.get("stock_at") or "" for r in s["items"]),default=""))
    best,other=(first,second) if rank(first)>=rank(second) else (second,first)
    carry_stock(other,best["items"])
    return best


def merge_authors(first,second):
    merged=dict(first)
    for isbn,entry in second.items():
        old=merged.get(isbn)
        if old is None or (bool(entry["authors"]),entry["checked"])>(bool(old["authors"]),old["checked"]):merged[isbn]=entry
    return merged


def pull(repo,data):
    """Merge the shared snapshots into the local ones; return the commit they came from."""
    listed=git(repo,"ls-remote","origin",f"refs/heads/{BRANCH}").decode().split()
    if not listed:return ""
    commit=listed[0]
    git(repo,"fetch","--depth","1","origin",commit)
    names=git(repo,"ls-tree","-r","--name-only",commit).decode().split()
    read=lambda name:json.loads(git(repo,"show",f"{commit}:{name}").decode("utf-8"))
    for store in STORES:
        if f"stores/{store}.json" in names:
            local=read_snapshot(store,data);best=newest(local,read(f"stores/{store}.json"))
            write_json(snapshot_path(store,data),best)
    if "authors.json" in names:
        write_json(Path(data)/"authors.json",merge_authors(comic_authors.load(data),read("authors.json")))
    return commit


def push(repo,data):
    """Publish the merged snapshots as the only commit of the data branch."""
    for attempt in range(3):
        base=pull(repo,data)
        with tempfile.TemporaryDirectory() as folder:
            env={**IDENTITY,"GIT_INDEX_FILE":str(Path(folder)/"index")}
            for name in [*(f"stores/{s}.json" for s in STORES),"authors.json"]:
                path=Path(data)/name
                if not path.exists():continue
                blob=git(repo,"hash-object","-w","--stdin",data=path.read_bytes()).decode().strip()
                git(repo,"update-index","--add","--cacheinfo",f"100644,{blob},{name}",env=env)
            tree=git(repo,"write-tree",env=env).decode().strip()
            commit=git(repo,"commit-tree",tree,"-m","Mağaza verileri",env=env).decode().strip()
        if base and git(repo,"rev-parse",f"{base}^{{tree}}").decode().strip()==tree:return base
        # Refused when the other side pushed in between; its snapshots are then merged first.
        if git(repo,"push","origin",f"+{commit}:refs/heads/{BRANCH}",f"--force-with-lease=refs/heads/{BRANCH}:{base}",check=attempt==2) is not None:
            return commit


def refresh(data=DATA,hours=20,stock_pages=100,author_seconds=300,isbn_pages=40):
    """Read the stores that are due, then writers and hidden stock states; write the catalogue."""
    names=[s for s in STORES if due(s,hours,data)]
    print("Okunacak mağazalar: "+(", ".join(names) or "yok, hepsi güncel"),flush=True)
    if names:in_parallel(lambda s:scan_store(s,data,ttl_hours=hours),names)
    if isbn_pages:
        catalog=comic_catalog.build(data)
        bare=[s for s in STORES if without_isbn(s,catalog,read_snapshot(s,data))]
        for result in in_parallel(lambda s:read_isbns(s,catalog,data,isbn_pages),bare):print(json.dumps(result,ensure_ascii=False),flush=True)
    comic_authors.update(data,seconds=author_seconds)
    catalog=comic_catalog.build(data);write_json(Path(data)/"catalog.json",catalog)
    hidden=[s for s in STORES if any(o["store"]==s and o["stock"]=="unknown" for e in catalog["series"] for b in e["books"] for o in b["offers"])]
    if hidden and stock_pages:
        for result in in_parallel(lambda s:read_stock(s,data,stock_pages),hidden):print(json.dumps(result,ensure_ascii=False),flush=True)
        catalog=comic_catalog.build(data);write_json(Path(data)/"catalog.json",catalog)
    summary=comic_catalog.report(catalog)
    (Path(data)/"report.md").write_text(summary,encoding="utf-8");print(summary)
    return catalog


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data",type=Path,default=DATA)
    parser.add_argument("--repo",type=Path,help="Git repository whose origin holds the shared data branch")
    parser.add_argument("--hours",type=float,default=20,help="Read a store again when its last good scan is older than this")
    parser.add_argument("--stock-pages",type=int,default=100)
    parser.add_argument("--base",type=Path,help="Finished manga page without comics; default: build the local page")
    parser.add_argument("--output",type=Path,default=ROOT/"public/index.html")
    args=parser.parse_args()
    if args.repo:pull(args.repo,args.data)
    catalog=refresh(args.data,args.hours,args.stock_pages)
    if args.repo:push(args.repo,args.data)
    if args.base:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(add_comics(args.base.read_text(encoding="utf-8"),catalog),encoding="utf-8")
    else:
        from build_site import build
        build()


if __name__=="__main__":
    main()

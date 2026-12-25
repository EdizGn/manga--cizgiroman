import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import comic_update as u
from comic_stores import read_snapshot,write_json


def snapshot(at,status="ok",**item):
    return {"store":"bkm","name":"BKM","status":status,"checked_at":at,"lists":[],"items":[{"url":"https://b/1","stock":"in","price":10.0}|item]}


class Merging(unittest.TestCase):
    def test_newest_reading_wins_and_keeps_known_stock(self):
        old=snapshot("2026-12-24",stock="out",stock_at="2026-12-24T10");new=snapshot("2026-12-25",stock="unknown")
        best=u.newest(old,new)
        self.assertEqual((best["checked_at"],best["items"][0]["stock"],best["items"][0]["stock_at"]),("2026-12-25","out","2026-12-24T10"))
        self.assertEqual(u.newest(None,old),old)
        # A refused scan keeps the time of its last good reading.
        self.assertEqual(u.newest(snapshot("2026-12-24","stale"),snapshot("2026-12-24"))["status"],"ok")

    def test_a_known_writer_is_not_replaced_by_an_empty_answer(self):
        known={"authors":["A"],"checked":"2026-01-01"};empty={"authors":[],"checked":"2026-12-01"}
        self.assertEqual(u.merge_authors({"1":known,"2":empty},{"1":empty,"2":known,"3":empty}),{"1":known,"2":known,"3":empty})


class Sharing(unittest.TestCase):
    def test_two_computers_exchange_snapshots_through_one_commit(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root=Path(folder);run=lambda *a:subprocess.run(["git",*map(str,a)],check=True,capture_output=True)
            run("init","--bare",root/"origin.git")
            for name in ("cloud","home"):
                run("init",root/name);run("-C",root/name,"remote","add","origin",(root/"origin.git").as_uri())
            write_json(root/"c/stores/bkm.json",snapshot("2026-12-25","stale"));u.push(root/"cloud",root/"c")
            write_json(root/"h/stores/bkm.json",snapshot("2026-12-26",price=12.0))
            write_json(root/"h/authors.json",{"9":{"authors":["Türkçe Ad"],"checked":"2026-12-26"}})
            last=u.push(root/"home",root/"h");self.assertEqual(u.push(root/"home",root/"h"),last)
            self.assertEqual(u.pull(root/"cloud",root/"c"),last)
            got=read_snapshot("bkm",root/"c");self.assertEqual((got["status"],got["items"][0]["price"]),("ok",12.0))
            self.assertEqual(json.loads((root/"c/authors.json").read_text(encoding="utf-8"))["9"]["authors"],["Türkçe Ad"])
            log=u.git(root/"origin.git","log","--format=%an %ae",u.BRANCH).decode().split("\n")
            self.assertEqual([x for x in log if x],["comic-prices comic-prices@users.noreply.github.com"])


if __name__=="__main__":
    unittest.main()

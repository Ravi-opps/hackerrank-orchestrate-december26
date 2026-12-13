from collections import defaultdict
from pathlib import Path
import csv
import re
import sqlite3

DATA = Path(__file__).resolve().parents[1] / "dataset"


def requests(sample=False):
    name = ("sample_" if sample else "") + "marketing_requests.csv"
    with (DATA / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def latest(rows, cutoff):
    return max((r for r in rows if r["reported_on"] <= cutoff
                and (r.get("effective_on") or "") <= cutoff),
               key=lambda r: (r.get("effective_on") or "", r["reported_on"]), default={})


class Store:
    def __init__(self):
        self.briefs = {}
        for f in (DATA / "campaign_briefs").glob("*.md"):
            body = f.read_text(encoding="utf8")
            self.briefs[re.search(r"campaign_\d+", body)[0]] = body
        self.tables = {}
        for name, key in dict(ads="ad_id", case_scopes="case_id", delivery_report="scope_id",
                              ad_limits="scope_id", outcome_reports="delivery_id",
                              secondary_reports="delivery_id", ab_tests="delivery_id",
                              video_segment_metrics="delivery_id").items():
            db = sqlite3.connect((DATA / (name + ".sqlite")).as_uri() + "?mode=ro", uri=True)
            db.row_factory = sqlite3.Row
            index = defaultdict(list)
            for row in db.execute(f"SELECT * FROM {name}"):
                index[row[key]].append(dict(row))
            self.tables[name] = index
            db.close()

    def peers(self, req):
        return [dict(ad_id=a["ad_id"], brand=a["brand"], ad_copy=a["ad_copy"], cta=a["cta"])
                for group in self.tables["ads"].values() for a in group
                if a["campaign_id"] == req["campaign_id"] and a["ad_source"]=="peer"]

    def reference(self,req):
        ids=set(re.findall(r"\bdelivery_\d+\b",req["question"]))
        if not ids:
            return []
        refs=[]
        t=self.tables
        for scope in t["case_scopes"][req["case_id"]]+t["case_scopes"].get(None,[]):
            for d in t["delivery_report"][scope["scope_id"]]:
                did=d["delivery_id"]
                if did not in ids or d["delivery_date"]>req["as_of"]:
                    continue
                ad=t["ads"][d["ad_id"]][0]
                if ad["campaign_id"]!=req["campaign_id"] or (scope["case_id"] is None and ad["ad_source"]!="peer"):
                    continue
                refs.append(dict(scope=scope,delivery=d,ad={k:v for k,v in ad.items() if k!="media_path"},
                    reports=[v for table in ("outcome_reports","secondary_reports")
                             for v in t[table][did] if v["reported_on"]<=req["as_of"]]))
        return refs

    def retrieve(self, req):
        t = self.tables
        cutoff = req["as_of"]
        for scope in t["case_scopes"][req["case_id"]]:
            sid = scope["scope_id"]
            for d in t["delivery_report"][sid]:
                if d["delivery_date"] > cutoff:
                    continue
                aid, did = d["ad_id"], d["delivery_id"]
                ad = t["ads"][aid][0]
                limit = latest([r for r in t["ad_limits"][sid] if r["ad_id"] == aid], cutoff)
                outcome = latest([r for r in t["outcome_reports"][did]
                                  if r["stage"] == "outcome" and r["event"] == req["success_event"]], cutoff)
                secondary = latest([r for r in t["secondary_reports"][did]
                                    if r["metric"] == req["secondary_metric"]], cutoff)
                yield dict(scope=scope, delivery=d, ad=ad, limit=limit, outcome=outcome,
                           secondary=secondary, **{table: [r for r in t[table][did]
                           if r["reported_on"] <= cutoff] for table in ("ab_tests", "video_segment_metrics")})

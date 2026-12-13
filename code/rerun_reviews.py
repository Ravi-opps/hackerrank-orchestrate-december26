"""Refresh only the published REVIEW cohort in an isolated run directory."""
import argparse
import json
import re
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import scored
from evidence import Store, requests
from media_tool import save


def refresh(folder, workers):
    root = scored.ROOT / "sample_benchmark" / folder
    root.mkdir(parents=True,exist_ok=True)
    manifest = root / "reviews.json"
    if not manifest.exists():
        report = (scored.EVAL / "evaluation.md").read_text(encoding="utf8")
        ids = re.findall(r"^- (case_\d+) — REVIEW —",report,re.M)
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("Unexpected review list")
        for req in requests():
            cid = req["case_id"]
            path = scored.EVAL/"traces"/(cid+".json")
            t = json.loads(path.read_text(encoding="utf8"))
            if req!=t["request"] or (cid in ids)!=t["verdict"].startswith("REVIEW"):
                raise ValueError(cid)
            if cid not in ids:
                shutil.copyfile(path,root/path.name)
        save(manifest,ids)
    ids = json.loads(manifest.read_text())
    scored.WORK = root
    scored.db = Store()
    batch = [r for r in requests() if r["case_id"] in ids]
    print("Selected",len(batch),flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(partial(scored.run,reuse=False),batch))
    print("Completed",sum((root/(cid+".json")).exists() for cid in ids),flush=True)


def compare(folder):
    root = scored.ROOT / "sample_benchmark" / folder
    ids = json.loads((root/"reviews.json").read_text())
    states, calls, changes, fallback, usage = Counter(),0,[],[],[]
    rows = []
    def amounts(t):
        return sorted((a["scope"]["scope_id"],a["ad_variant_id"],a["allocation_usd"])
                      for a in t["decision"]["allocations_json"])
    for req in requests():
        cid = req["case_id"]
        name = cid+".json"
        before = json.loads((scored.EVAL/"traces"/name).read_text(encoding="utf8"))
        if not (root/name).exists():
            print("Missing",cid)
            continue
        after = json.loads((root/name).read_text(encoding="utf8"))
        if cid not in ids:
            if before!=after:
                raise ValueError("Unselected trace changed: "+cid)
            continue
        verdict = scored.evaluate(after)
        states[verdict.split()[0]]+=1
        usage.extend(after["usage"])
        if after.get("fallback"):
            fallback.append(cid)
        if amounts(before)!=amounts(after):
            changes.append(cid)
        rows.append(f"| {cid} | {verdict.split()[0]} | {len(after['usage'])} | {amounts(before)} | {amounts(after)} |")
    print(states,"changed",changes,"fallback",fallback)
    if sum(states.values())!=len(ids):
        return False
    report = ["# Review rerun", "",f"{len(ids)} selected. {dict(states)}.",
              f"Changed allocations: {', '.join(changes) or 'none'}.",
              f"Local fallback: {', '.join(fallback) or 'none'}.","",scored.usage_report(usage,len(ids)),
              "| Case | Verdict | Calls | Previous (scope, ad, USD) | New (scope, ad, USD) |","|---|---|---:|---|---|",*rows]
    (root/"comparison.md").write_text("\n".join(report),encoding="utf8")
    return not states["FAIL"]


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=lambda s: s if re.fullmatch(r"review_[a-z0-9_]+",s) else p.error("Use review_NAME"))
    p.add_argument("--workers",type=int,default=5)
    p.add_argument("--compare",action="store_true")
    p.add_argument("--publish",action="store_true")
    opts=p.parse_args()
    if not opts.compare and not opts.publish:
        refresh(opts.folder,opts.workers)
    if not compare(opts.folder):
        raise SystemExit(1)
    if opts.publish:
        scored.WORK = scored.ROOT / "sample_benchmark" / opts.folder
        from publish import publish
        raise SystemExit(0 if publish() else 1)

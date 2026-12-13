import csv, json, time, sys
from collections import Counter
from statistics import median
from concurrent.futures import ThreadPoolExecutor
from main import DATA, normalized, requests, store
from model_agent import Responses, run_model, usage_report

folder = DATA.parent / "sample_benchmark"
folder.mkdir(exist_ok=True)
cases = requests(True)
db = store()
client = Responses()


def run(req):
    cid = req["case_id"]
    path = folder / (cid + ".json")
    if path.exists():
        return
    start = time.monotonic()
    def call(history, available):
        for delay in [5, 15, 45, None]:
            try:
                response = client(history, available)
            except RuntimeError as exc:
                if delay is None or not str(exc).endswith(("429","500","502","503","504")):
                    raise
                time.sleep(delay)
                continue
            with path.with_suffix(".usage").open("a") as f:
                u = response.get("usage") or {}
                print(json.dumps(dict(model=response.get("model",client.model),
                      input_tokens=u.get("input_tokens"), output_tokens=u.get("output_tokens"))),file=f)
            return response
    call.model = client.model
    try:
        result, trace = run_model(req, db, call)
        saved = {k:trace[k] for k in ("tools","decision","verdict","usage")}
        saved["seconds"] = round(time.monotonic()-start,1)
        path.write_text(json.dumps(saved, indent=2), encoding="utf8")
        print(cid, saved["seconds"], trace["verdict"].split()[0], flush=True)
    except Exception as exc:
        print(cid, type(exc).__name__, str(exc) if isinstance(exc,RuntimeError) else "",flush=True)


def report():
    with (DATA/"sample_output.csv").open(encoding="utf-8-sig") as f:
        gold = {r["case_id"]:r for r in csv.DictReader(f)}
    rows, usage = [], []
    gaps, coverage = [], Counter()
    for req in cases:
        cid = req["case_id"]
        p = folder / (cid + ".json")
        if p.with_suffix(".usage").exists():
            usage.extend(json.loads(line) for line in p.with_suffix(".usage").read_text().splitlines())
        if not p.exists():
            continue
        t = json.loads(p.read_text(encoding="utf8"))
        a, g = t["decision"], gold[cid]
        match = normalized(a["allocations_json"]) == normalized(json.loads(g["allocations_json"])) and abs(float(g["unallocated_budget_usd"])-a["unallocated_budget_usd"]) < 1e-6
        rows.append((cid,match,t["verdict"].split()[0],len(t["usage"]),t["seconds"]))
        if not match:
            gaps.append(f"- {cid} — expected {normalized(json.loads(g['allocations_json']))}, "
                        f"received {normalized(a['allocations_json'])}")
        for kind in ("analyzed", "proposed"):
            if any(c["status"] == kind for c in json.loads(g["comparisons_json"])):
                coverage[kind] += 1
                coverage[kind + "_found"] += any(c["status"] == kind for c in a["comparisons_json"])
    if rows:
        body = [f"# Live samples — {sum(r[1] for r in rows)}/{len(rows)} allocation matches", "",
                "Checks compare ad, scope, dollars and remaining balance only.", "",
                usage_report(usage,len(rows)), "| Case | Match | Local check | Calls | Seconds |","|---|---|---|---|---|"]
        body.extend("|"+"|".join(map(str,r))+"|" for r in rows)
        body.extend(["", "## Diagnostics", "",
                     f"Median completed case time {median(r[-1] for r in rows):.1f}s with up to four concurrent cases.",
                     f"Local verdicts {dict(Counter(r[2] for r in rows))}. REVIEW includes unresolved model notes.",
                     "Comparison coverage is a presence check only. Prose in the rationale is excluded.", ""])
        for kind in ("analyzed", "proposed"):
            body.append(f"- {kind} entries present for {coverage[kind+'_found']}/{coverage[kind]} expected cases")
        if gaps:
            body.extend(["","## Allocation differences","",*gaps])
        (folder/"report.md").write_text("\n".join(body),encoding="utf8")
        print(body[0], body[4], [r[0] for r in rows if not r[1]])


if __name__ == "__main__":
    if "first" in sys.argv:
        run(cases[0])
    elif "all" in sys.argv:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(run,cases))
    report()

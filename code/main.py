"""Python API, optional HTTP interface and CSV driver."""
import argparse
import csv
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

from agent import plan
from evidence import Store, DATA, requests
from evaluation.main import evaluate


@lru_cache
def store():
    return Store()


def run_case(request, *, model=False, media=False):
    if model:
        from model_agent import run_model
        return run_model(request, store(), media=media)
    row, trace = plan(request, store())
    trace["verdict"] = evaluate(trace)
    return row, trace


def create_app():
    from fastapi import FastAPI, HTTPException
    app = FastAPI()
    cases = {r["case_id"]: r for sample in (True, False) for r in requests(sample)}

    @app.get("/plan/{case_id}")
    def get_plan(case_id: str):
        if case_id not in cases:
            raise HTTPException(404, "Unknown case")
        return run_case(cases[case_id])[0]

    @app.post("/agent/{case_id}")
    def model_plan(case_id: str, media: bool=False):
        if case_id not in cases:
            raise HTTPException(404, "Unknown case")
        row, trace = run_case(cases[case_id], model=True,media="auto" if media else False)
        return dict(plan=row, verdict=trace["verdict"], usage=trace["usage"])
    return app


def normalized(items):
    return sorted((a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]) for a in items)


def run(sample=False, model=False, case=None, media=False):
    if media and not model:
        raise SystemExit("--media requires --model")
    with (DATA / "output.csv").open(encoding="utf-8-sig") as f:
        fields = next(csv.reader(f))
    gold = {}
    if sample:
        with (DATA / "sample_output.csv").open(encoding="utf-8-sig") as f:
            gold = {r["case_id"]: normalized(json.loads(r["allocations_json"])) for r in csv.DictReader(f)}
    cases = requests(sample)
    if case:
        request = next((r for r in cases if r["case_id"] == case), None)
        if not request:
            raise SystemExit("Unknown case in selected dataset")
        row, trace = run_case(request, model=model, media=media)
        print(json.dumps(dict(plan=row, verdict=trace["verdict"], usage=trace.get("usage", [])), indent=2))
        return
    usage = []
    verdicts, rows, mismatches = {}, [], []
    folder = Path(__file__).resolve().parent / "evaluation"
    if not sample:
        (folder / "traces").mkdir(exist_ok=True)
    for req in cases:
        result, trace = run_case(req, model=model,media="auto" if media else False)
        usage.extend(trace.get("usage", []))
        cid = req["case_id"]
        if cid in verdicts or result["case_id"] != cid or set(result) != set(fields):
            raise ValueError(cid)
        verdicts[cid] = trace["verdict"]
        if sample:
            if normalized(result["allocations_json"]) != gold[cid]:
                mismatches.append(cid)
        else:
            (folder / "traces" / (cid + ".json")).write_text(json.dumps(trace, allow_nan=False), encoding="utf8")
        rows.append({k: json.dumps(v, allow_nan=False) if k.endswith("_json") else v for k,v in result.items()})
    print(len(rows), Counter(v.split(" ")[0] for v in verdicts.values()))
    if sample:
        print("Allocation mismatches:", mismatches)
        return
    (folder / "evaluation.md").write_text("# Allocation checks\n\n" + "".join(
        f"- {cid} — {v}\n" for cid,v in verdicts.items()), encoding="utf8")
    report = (
        f"# Scored run\n\n{len(rows)} cases. Deterministic Python and SciPy only. No model providers or models.\n"
        "0 calls, 0 input tokens, 0 output tokens, 0 total tokens, 0 tokens/request. "
        "Estimated inference cost USD 0 total and USD 0/request.\n")
    if model:
        from model_agent import usage_report
        report = usage_report(usage, len(rows))
    (folder / "usage_report.md").write_text(report, encoding="utf8")
    output = DATA.parent / "output.csv"
    with output.with_suffix(".csv.tmp").open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    output.with_suffix(".csv.tmp").replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true")
    parser.add_argument("--model", action="store_true", help="Call the configured Responses deployment")
    parser.add_argument("--media", action="store_true", help="Enable media for a single case or auto-route a model batch")
    parser.add_argument("--case", help="Print a single plan without overwriting scored artifacts")
    run(**vars(parser.parse_args()))

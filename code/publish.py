"""Verify and publish all decisions directly from the scored API checkpoints."""
import csv
import json
import shutil
from collections import Counter
from datetime import datetime
from scored import WORK, ROOT, EVAL
from evidence import DATA, requests
from evaluation.main import evaluate
from model_agent import usage_report


def publish():
    cases = requests()
    with (DATA/"output.csv").open(encoding="utf-8-sig") as f:
        fields = next(csv.reader(f))
    stage = WORK / "verified"
    traces = stage / "evaluation" / "traces"
    traces.mkdir(parents=True,exist_ok=True)
    ids, usage, verdicts, errors, lines = set(), [], Counter(), [], []
    decisions = []
    fallbacks, visual, distribution = [],0,Counter()
    for req in cases:
        cid = req["case_id"]
        path = WORK/(cid+".json")
        if not path.exists():
            errors.append((cid,"missing"))
            continue
        t = json.loads(path.read_text(encoding="utf8"))
        row = t["decision"]
        if cid in ids or t["request"]!=req or row["case_id"]!=cid or set(row)!=set(fields):
            raise ValueError(cid)
        ids.add(cid)
        for k,v in row.items():
            if k.endswith("_json") and (not isinstance(v,list) or any(not isinstance(i,dict) for i in v)):
                raise ValueError((cid,k))
        t["verdict"] = evaluate(t)
        state = t["verdict"].split()[0]
        verdicts[state] += 1
        if state=="FAIL":
            errors.append((cid,t["verdict"][:130]))
        steps = ", ".join(a["name"] for a in t.get("tools",[])) or "local evidence, optimizer, checks"
        lines.append(f"- {cid} — {t['verdict']} ({steps})")
        usage.extend(t["usage"])
        distribution[len(t["usage"])]+=1
        visual += bool(t.get("media"))
        if t.get("fallback"):
            fallbacks.append(cid)
        decisions.append(row)
        (traces/path.name).write_text(json.dumps(t,ensure_ascii=False,allow_nan=False),encoding="utf8")
    print(len(ids),verdicts,len(usage), "calls",len(errors),"incomplete or failed")
    if errors:
        print(ascii(errors[:30]))
        return False
    if len(ids)!=len(cases) or len(cases)!=500:
        raise ValueError("Bad case count")
    out = stage/"output.csv"
    with out.open("w",newline="",encoding="utf8") as f:
        w=csv.DictWriter(f,fieldnames=fields,lineterminator="\n")
        w.writeheader()
        for row in decisions:
            w.writerow({k:json.dumps(v,separators=(",",":"),ensure_ascii=False,allow_nan=False)
                        if k.endswith("_json") else v for k,v in row.items()})
    if b"\r" in out.read_bytes():
        raise ValueError("Expected LF")
    with out.open(encoding="utf8",newline="") as f:
        reader=csv.DictReader(f)
        saved=list(reader)
        if reader.fieldnames!=fields or len(saved)!=len(cases):
            raise ValueError("CSV header or length")
        for row,original in zip(saved,decisions):
            decoded={k:json.loads(v) if k.endswith("_json") else float(v) if k=="unallocated_budget_usd"
                     else v for k,v in row.items()}
            if decoded!=original:
                raise ValueError("CSV roundtrip mismatch")
    report = usage_report(usage,len(ids))
    report += (f"\nCases by number of returned model calls: {dict(sorted(distribution.items()))}. "
               f"Cases with visual evidence: {visual}. Local fallback cases: {len(fallbacks)}. "
               "Usage includes returned calls from retries, excluding HTTP errors with no usage.\n")
    (stage/"evaluation"/"usage_report.md").write_text(report,encoding="utf8")
    (stage/"evaluation"/"evaluation.md").write_text(
        f"# Scored agent evaluation\n\n{len(ids)} cases. {verdicts['PASS']} PASS, {verdicts['REVIEW']} REVIEW, "
        f"{verdicts['FAIL']} FAIL.\n\nLocal fallback: {', '.join(fallbacks) or 'none'}.\n\n"
        "Automated checks cover record dates, eligibility, citations, "
        "rates, costs, arms and available visual evidence. REVIEW indicates unresolved evidence or "
        "interpretation, not a verified correct decision.\n\n" + "\n".join(lines)+"\n", encoding="utf8")
    backup = WORK / datetime.now().strftime("prior-%Y%m%d-%H%M%S")
    backup.mkdir()
    for name in ("evaluation.md","usage_report.md","traces"):
        if (EVAL/name).exists():
            (EVAL/name).rename(backup/name)
        (stage/"evaluation"/name).rename(EVAL/name)
    if (ROOT/"output.csv").exists():
        shutil.copyfile(ROOT/"output.csv",backup/"output.csv")
    out.replace(ROOT/"output.csv")
    print(report)
    return True


if __name__=="__main__":
    raise SystemExit(0 if publish() else 1)

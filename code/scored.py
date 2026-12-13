"""Resumable adaptive model run. Publish only a complete validated set."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import time
from pathlib import Path
from evidence import DATA, Store, requests
from evaluation.main import evaluate
from experiments import feasibility
from media_tool import needs_media, save
from model_agent import Responses, usage_report
from tools import CaseTools, TOOLS, VISUAL_FINISH, FINISH

ROOT = DATA.parent
WORK = ROOT / "sample_benchmark" / "scored_v2"
EVAL = Path(__file__).resolve().parent / "evaluation"


def adaptive(req, db, client, usage):
    agent = CaseTools(req,db,client.media)
    context = {t["name"]:agent.call(t["name"],{}) for t in TOOLS[:3]}
    images = agent.call("inspect_media",{}) if client.media else []
    if isinstance(images,str):
        context["media"] = images
        images = []
    args = dict(blocked=[],exclusive=False,min_count=0,justification="Baseline")
    finish = VISUAL_FINISH if client.media else FINISH
    for attempt in range(5):
        if args is not None:
            out = agent.call("optimize",args)
            if "error" in out:
                context["correction"] = out
            else:
                plan = out["plan"]
                context["draft"] = {k:plan[k] for k in ("allocations_json","unallocated_budget_usd","decision_metrics_json","rationale")}
                context["allowed_sources"] = sorted({a["source_id"] for a in plan["evidence_refs_json"]})
                context["test_terms"] = feasibility(req,agent.rows,plan["unallocated_budget_usd"])
                context["restrictions"] = args
        parts = [dict(type="input_text",text=json.dumps(context,ensure_ascii=False,separators=(",",":"))),*images]
        for delay in [4,12,30,60,None]:
            try:
                response = client([dict(role="user",content=parts)], [finish] if attempt>=3 else [TOOLS[3],finish])
                break
            except RuntimeError as exc:
                if delay is None or "HTTP 40" in str(exc):
                    raise
                time.sleep(max(delay,getattr(exc,"retry_after",0)))
        counts = response.get("usage") or {}
        usage.append(dict(model=response.get("model",client.model),input_tokens=counts.get("input_tokens"),
                          output_tokens=counts.get("output_tokens")))
        save(WORK/(req["case_id"]+".usage"),usage)
        calls = [i for i in response["output"] if i["type"]=="function_call"]
        args = None
        if not calls:
            context["correction"]="No tool call returned. Use a concise finish."
            continue
        item = calls[0]
        fields = json.loads(item["arguments"])
        if item["name"]=="optimize":
            args = fields
            continue
        if item["name"]!="finish":
            raise ValueError("Unexpected tool")
        out = agent.call("finish",fields)
        if agent.done:
            agent.trace["usage"] = usage
            return agent.trace
        context["correction"] = out
    raise RuntimeError("Missing grounded finish")


def local_review(req,db,usage,reason):
    from agent import plan
    row,trace = plan(req,db)
    warning = "Local solver only. " + reason + " Visual clearance and creative interpretation unverified."
    trace.update(usage=usage,review=[warning],fallback=reason)
    row["rationale"] += " " + warning
    trace["verdict"] = evaluate(trace)
    return trace


def run(req, *, reuse=True):
    cid = req["case_id"]
    path = WORK/(cid+".json")
    if path.exists():
        previous=json.loads(path.read_text(encoding="utf8"))
        if not evaluate(previous).startswith("FAIL"):
            return
        save(WORK/"rejected"/path.name,previous)
    log = path.with_suffix(".usage")
    usage = json.loads(log.read_text()) if log.exists() else []
    try:
        if reuse and restore_unchanged(req,path):
            return
        client = Responses(needs_media(req,list(db.retrieve(req))))
        client.adaptive = True
        try:
            trace = adaptive(req,db,client,usage)
        except RuntimeError as exc:
            if "content_policy_violation" not in str(exc):
                raise
            trace = local_review(req,db,usage,"Provider declined inference.")
        save(path,trace)
        print(cid,len(usage),trace["verdict"].split()[0],flush=True)
    except Exception as exc:
        print(cid,"ERROR",type(exc).__name__,str(exc)[:70] if type(exc)==RuntimeError else "",flush=True)


def restore_unchanged(req,path):
    """Reuse a prior API response only if rerunning its solver gives the same decision."""
    old = ROOT/"sample_benchmark"/"scored"/path.name
    if not old.exists():
        return False
    trace=json.loads(old.read_text(encoding="utf8"))
    if trace["request"]!=req:
        return False
    if trace.get("fallback"):
        save(path,local_review(req,db,trace["usage"],trace["fallback"]))
        return True
    import re
    q=req["question"]
    if (re.search(r"delivery_\d+|bundle overlaps|worst-case|contribution terms published|top 76%",q)
        or "Resolve delivery cohort" in trace["verdict"]
        or any("top 76%" in (r["limit"].get("reason") or "") for r in trace["evidence"])):
        return False
    from agent import plan
    last=next(t["arguments"] for t in reversed(trace["tools"]) if t["name"]=="optimize")
    draft,_=plan(req,db,text_only=True,**{k:last[k] for k in ("blocked","exclusive","min_count")})
    if any(draft[k]!=trace["decision"][k] for k in ("allocations_json","unallocated_budget_usd")):
        return False
    trace["verdict"]=evaluate(trace)
    if trace["verdict"].startswith("FAIL"):
        return False
    save(path,trace)
    return True


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--workers",type=int,default=4)
    p.add_argument("--limit",type=int,default=500)
    p.add_argument("--publish", action="store_true",help="Validate all checkpoints and replace scored outputs")
    opts=p.parse_args()
    WORK.mkdir(parents=True,exist_ok=True)
    db=Store()
    with ThreadPoolExecutor(max_workers=opts.workers) as pool:
        list(pool.map(run,requests()[:opts.limit]))
    print(len(list(WORK.glob("case_*.json"))),"saved")
    if opts.publish:
        from publish import publish
        raise SystemExit(0 if publish() else 1)

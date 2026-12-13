"""Cross-check claims against retrieved case records, independent of model conclusions."""
from collections import defaultdict
from datetime import date, timedelta
from math import ceil, isclose
import re
from experiments import requested, feasibility
from evaluation.decisions import check_signed,conflicts
from terms import cohorts,routing


def audit(trace, errors, review):
    req, result, rows = trace["request"], trace["decision"], trace["evidence"]
    refs = {v["source_id"] for v in result["evidence_refs_json"]}
    known, trials, segments, deliveries = set(), defaultdict(set), {}, {}
    known.update(p["ad_id"] for p in trace.get("peer_copy",[]))
    check_signed(trace,errors,review)
    for ref in trace.get("references",[]):
        known.add(ref["delivery"]["delivery_id"])
        if ref["delivery"]["delivery_date"]>req["as_of"] or ref["ad"]["campaign_id"]!=req["campaign_id"]:
            errors.append("Invalid reference delivery")
        for report in ref["reports"]:
            known.add(report["report_id"])
            if report["reported_on"]>req["as_of"]:
                errors.append("Future benchmark evidence")
    funded = {(a["scope"]["scope_id"],a["ad_variant_id"]) for a in result["allocations_json"]}
    if len(funded)!=len(result["allocations_json"]):
        errors.append("Duplicate placement")
    for r in rows:
        d, s, a = r["delivery"], r["scope"], r["ad"]
        did = d["delivery_id"]
        deliveries[did] = r
        known.update([did,s["scope_id"],a["ad_id"],r["limit"].get("limit_id"),
                      r["outcome"].get("report_id"),r["secondary"].get("report_id")])
        for seg in r["video_segment_metrics"]:
            segments[seg["segment_report_id"]] = seg
            known.add(seg["segment_report_id"])
        if a["ad_source"]=="campaign":
            for test in r["ab_tests"]:
                trials[test["comparison_id"]].add(test["arm_id"])
                known.add(test["comparison_id"])
        if (s["scope_id"],a["ad_id"]) in funded:
            if did in trace.get("incompatible",[]):
                errors.append("Funded visually incompatible delivery")
            required = {did,s["scope_id"],r["outcome"].get("report_id"),
                        r["secondary"].get("report_id"),r["limit"].get("limit_id")} - {None}
            if not required <= refs:
                errors.append("Missing funded evidence")
            if r["limit"].get("remaining_capacity")==0:
                errors.append("Capacity exhausted")
    if refs-known or None in refs:
        errors.append("Unknown source ID")
    for m in result["decision_metrics_json"]:
        candidates = [r for r in cohorts(rows) if r["scope"]["scope_id"]==m["scope"]["scope_id"]
                      and r["ad"]["ad_id"]==m["ad_variant_id"]]
        if len(candidates)!=1:
            review.append("Resolve delivery cohort")
            continue
        r = candidates[0]
        primary=m["primary"]
        if primary["status"] in ("projected","confirmed") and req["objective"]!="cost_per_outcome":
            from decimal import Decimal
            n=r["outcome"].get("count")
            if n is None:
                errors.append("Projection missing qualifying count")
                continue
            cost=Decimal(str(r["delivery"]["spend_usd"]))
            if primary["status"]=="projected":
                price=Decimal(str(r["limit"].get("max_spend_usd") if r["limit"].get("max_spend_usd") is not None else req["budget_usd"]))
                n=int(n*price/cost)
                cost=price
                if primary.get("projected_outcomes")!=n:
                    errors.append("Incorrect projected volume")
            if req["objective"]=="max_confirmed_outcomes" and primary["value"]!=n:
                errors.append("Incorrect qualifying count")
            if req["objective"]=="net_value" and "contribution terms published" not in req["question"]:
                signed=re.search(r"Contribution is \$([0-9.]+)",r["limit"].get("reason") or "",re.I)
                unit=signed[1] if signed else req["outcome_value_usd"]
                if not unit:
                    review.append("Contribution requires source verification")
                elif not isclose(primary["value"],float(n*(Decimal(unit)-Decimal(req["incentive_cost_usd"] or 0))-cost)):
                    errors.append("Incorrect net value")
        sec, value = r["secondary"],m["secondary"]
        if value["status"]=="confirmed":
            if not sec.get("denominator") or sec.get("numerator") is None:
                errors.append("Unsupported secondary")
                continue
            pct = 100*sec["numerator"]/sec["denominator"]
            limit = float(req["secondary_limit_pct"])
            ok = pct<=limit if req["secondary_operator"]=="<=" else pct>=limit
            if value["value"] is None or not isclose(value["value"],pct) or value["meets_limit"]!=ok:
                errors.append("Secondary arithmetic")
        elif value.get("bounds"):
            b=routing(req,r)
            if b!=value["bounds"] or value["meets_limit"]!=(b["worst_pct"]<=float(req["secondary_limit_pct"])):
                errors.append("Invalid bounded decision")
        elif value["meets_limit"] is not None:
            errors.append("Unsettled secondary treated as settled")
    text = result["rationale"]
    for claimed in re.findall(r"\b(?:delivery|scope|ad|ab-test|outcome-report|secondary-report|ad-limit|video-segment)_\d+\b",text):
        if claimed not in known:
            errors.append("Invented record in explanation")
    if conflicts(text,result["allocations_json"]):
        errors.append("Allocation contradicts explanation")
    if re.search(r"peer|benchmark|competitor",req["question"],re.I):
        peers = [r for r in rows if r["ad"]["ad_source"]=="peer"]
        asked=set(re.findall(r"delivery_\d+",req["question"]))
        found={r["delivery"]["delivery_id"] for r in trace.get("references",[])}
        if asked-found:
            review.append("Missing reference extract")
        if asked:
            answer = next((c["arguments"] for c in reversed(trace.get("tools",[]))
                           if c["name"]=="finish"),{})
            finding = answer.get("finding","").strip()
            if finding and finding not in text:
                errors.append("Benchmark finding lost during output generation")
            if not asked <= refs or not asked <= set(re.findall(r"delivery_\d+",text.lower())):
                review.append("Benchmark rationale lacks named citation")
        if asked and not re.search("benchmark|comparab|reference|matched|peer",text,re.I):
            review.append("Benchmark use unexplained")
        for p in peers:
            comparable = any(r["ad"]["ad_source"]=="campaign" and
                r["scope"]["audience"]==p["scope"]["audience"] and
                p["outcome"].get("event")==req["success_event"] and
                p["secondary"].get("window_days") is not None and
                p["secondary"].get("window_days")==r["secondary"].get("window_days") and
                p["outcome"].get("measurement_definition") and
                p["outcome"]["measurement_definition"]==r["outcome"].get("measurement_definition")
                for r in rows)
            if not comparable:
                review.append("Peer benchmark lacks matched goal, audience or measurement evidence")
    assets = trace.get("media",[])
    samples = {(a["delivery_id"],a.get("timestamp_ms")) for a in assets}
    for a in assets:
        if a.get("segment_id"):
            seg = segments.get(a["segment_id"])
            if not seg or seg["delivery_id"]!=a["delivery_id"] or not (
                    seg["segment_start_ms"]<=a["timestamp_ms"]<seg["segment_end_ms"]):
                errors.append("Frame outside served window")
        elif a["kind"]=="frame" and re.search(r"actual clip|actually played|served window|played portion",req["question"],re.I):
            review.append("Source preview only, served interval unknown")
    observed = set()
    for obs in trace.get("observations",[]):
        if (obs["delivery_id"],obs["timestamp_ms"]) not in samples or not obs["detail"].strip():
            errors.append("Unverified visual observation")
        observed.add(obs["delivery_id"])
    if {did for did,_ in samples}-observed:
        review.append("Missing visual description")
    if any(r["limit"].get("reason","") and "handoff" in r["limit"]["reason"].lower() for r in rows) and not assets:
        review.append("Visual handoff requires inspection")
    tests = result["comparisons_json"]
    completed = {c["comparison_id"]:c for c in tests if c["status"]=="analyzed"}
    for tid,arms in trials.items():
        if len(arms)<2:
            continue
        c = completed.get(tid)
        if not c or tid not in refs or set(c["arms"])!=arms:
            errors.append("Missing comparison arm or citation")
            continue
        if not c.get("finding") or not c.get("held_fixed") or not c.get("varied"):
            errors.append("Incomplete comparison")
        if {a["arm_id"] for a in c.get("arm_records",[])}!=arms:
            errors.append("Incomplete arm records")
        for arm in c.get("arm_records",[]):
            r = deliveries.get(arm["delivery_id"])
            if not r or arm["outcomes"]!=r["outcome"].get("count") or arm["spend_usd"]!=r["delivery"]["spend_usd"]:
                errors.append("Incorrect arm result")
        if any(re.search(r"not random|overlap|imbalance|after assignment",s,re.I) for s in c.get("assignment",[])):
            review.append("Check causal attribution against assignment audit")
    proposed = [c for c in tests if c["status"]=="proposed"]
    left = result["unallocated_budget_usd"]
    expected = feasibility(req,rows,left)
    if (requested(req["question"]) or expected) and not proposed:
        errors.append("Missing test proposal")
    for t in proposed:
        if len(set(t["arms"]))!=2 or len(t["varied"])!=1 or not t["held_fixed"]:
            errors.append("Invalid test design")
        if any(k not in t["decision_rule"] for k in (req["objective"],req["secondary_metric"])):
            errors.append("Switch rule omits metric")
        if any(t.get(k)!=v for k,v in expected.items()):
            errors.append("Test terms disagree with quote")
        if "estimated_cost_usd" in t:
            cost = t["estimated_cost_usd"]
            if t["fits_budget"]!=(cost<=left) or t["available_for_test_usd"]!=left:
                errors.append("Test budget")
            if "media_per_arm_usd" in t and not isclose(cost,2*t["media_per_arm_usd"]+t["setup_fee_usd"]):
                errors.append("Test fee arithmetic")
        for slot in t.get("slot_options",[t]):
            if "deadline" in slot:
                days = ceil(slot["sample_per_arm"]/slot["daily_per_arm"])+slot["report_days"]
                ready = date.fromisoformat(slot["start_date"])+timedelta(days=days)
                if str(ready)!=slot["result_date"] or (str(ready)<=slot["deadline"])!=slot["fits_deadline"]:
                    errors.append("Test deadline")
                if slot["fits_inventory"]!=(slot["sample_per_arm"]<=slot["available_per_arm"]):
                    errors.append("Test sample capacity")
    if trace.get("fallback"):
        review.append("Local fallback, verify creative and comparison evidence")
    for note in trace.get("review",[]):
        if re.search(r"cannot (?:verify|determine|confirm)|unresolved|contradiction|insufficient evidence|"
                     r"approval pending|could reverse|missing (?:report|evidence|data)|inconsistent|"
                     r"unable to|requires manual|not supplied|unverified|not established",note,re.I):
            review.append(note)

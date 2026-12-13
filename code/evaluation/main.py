"""Independent checks against the evidence returned by the agent."""
from collections import Counter
from math import isclose
from evaluation.checks import audit
from terms import cohorts,routing


def evaluate(trace, *, allocation_only=False):
    req, result = trace["request"], trace["decision"]
    errors, review = [], []
    spend = Counter()
    evidence = {}
    for row in trace["evidence"]:
        d, s = row["delivery"], row["scope"]
        evidence[s["scope_id"], d["ad_id"]] = row
        if s["case_id"] != req["case_id"] or d["delivery_date"] > req["as_of"]:
            errors.append("Scope or delivery cutoff")
        for record in [row["outcome"], row["secondary"], row["limit"],
                       *row["ab_tests"], *row["video_segment_metrics"]]:
            if any((record.get(k) or "") > req["as_of"] for k in ("reported_on", "effective_on")):
                errors.append("Future report")
    for row in cohorts(trace["evidence"]):
        evidence[row["scope"]["scope_id"],row["ad"]["ad_id"]]=row
    bundle = "bundle overlaps" in req["question"]
    for a in result["allocations_json"]:
        sid, aid, amount = a["scope"]["scope_id"], a["ad_variant_id"], a["allocation_usd"]
        if (sid,aid) not in evidence:
            errors.append("Unknown placement")
            continue
        row = evidence[sid, aid]
        s, ad, lim = row["scope"], row["ad"], row["limit"]
        spend[sid] += amount
        if not s["eligible"] or ad["campaign_id"] != req["campaign_id"] or ad["ad_source"] != "campaign":
            errors.append("Ineligible placement")
        if amount <= 0 or (lim.get("max_spend_usd") is not None and amount > lim["max_spend_usd"]):
            errors.append("Ad cap")
        if s["max_spend_usd"] is not None and spend[sid] > s["max_spend_usd"] + 1e-7:
            errors.append("Scope cap")
        if bundle:
            continue
        sec, outcome = row["secondary"], row["outcome"]
        bound=routing(req,row)
        if not outcome.get("count") or outcome["event"] != req["success_event"] or (
                (outcome.get("settles_on") or "") > req["as_of"] or
                ((sec.get("settles_on") or "") > req["as_of"] and not bound)):
            errors.append("Missing or immature outcome")
        if bound and bound["worst_pct"]<=float(req["secondary_limit_pct"]):
            pass
        elif not sec.get("denominator") or sec.get("numerator") is None or sec["metric"] != req["secondary_metric"]:
            errors.append("Secondary missing")
        else:
            delta = 100 * sec["numerator"] - float(req["secondary_limit_pct"]) * sec["denominator"]
            if (delta if req["secondary_operator"] == "<=" else -delta) > 1e-7:
                errors.append("Secondary failed")
        if req["objective"] == "cost_per_outcome" and outcome.get("count"):
            m = next((m for m in result["decision_metrics_json"] if m["ad_variant_id"] == aid
                     and m["scope"]["scope_id"] == sid),None)
            if not m or m["primary"]["value"] is None or not isclose(m["primary"]["value"], row["delivery"]["spend_usd"] / outcome["count"]):
                errors.append("Cost per outcome")
    left = result["unallocated_budget_usd"]
    if left < 0 or not isclose(sum(spend.values()) + left, float(req["budget_usd"]), abs_tol=1e-7):
        errors.append("Budget")
    if req["campaign_id"] not in trace["brief"]:
        errors.append("Wrong brief")
    if not spend and any(o["gain"]>0 for o in trace.get("offers",[])):
        review.append("Positive candidate withheld, verify constraints")
    if not allocation_only:
        audit(trace,errors,review)
    verdict = "FAIL" if errors else "REVIEW" if review else "PASS (automated checks)"
    return verdict + " — " + ", ".join(dict.fromkeys(errors + review or ["cutoff, eligibility, "+req["objective"]+", rate and budget checked"]))

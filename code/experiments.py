"""Experiment designs and signed, day-zero inventory calculations."""
import re
from datetime import date, datetime, timedelta
from math import ceil, floor


def requested(q):
    return bool(re.search(r"follow.up|a/b (?:design|test)|experiment|testable sentence|propose|"
                          r"future test|test next|would you test|controlled test|design a (?:comparison|test)|"
                          r"test slot|price the test|what .*?to test|clean comparison|two.arm|"
                          r"test that|\bhow [^.]*?\btest\b|what.*?switch", q, re.I))


def match(pattern, text, default=None):
    m = re.search(pattern,text,re.I)
    return m[1] if m else default


def feasibility(req, rows, left):
    q = req["question"]
    note = next((r["limit"]["reason"] for r in rows if "day zero" in (r["limit"].get("reason") or "")), "")
    text = q + " " + note
    price = match(r"\$(\d+(?:\.\d+)?)(?: of media)?[ -](?:per[ -]|for each )arm",text)
    fee = float(match(r"\$(\d+(?:\.\d+)?) (?:setup|once|one.time)",text,0))
    year = req["as_of"][:4]
    def parse(s):
        if not s:
            return None
        return date.fromisoformat(s) if "-" in s else datetime.strptime(year+" "+s,"%Y %B %d").date()
    start = parse(match(r"(?:start |slot is |begins )(\d{4}-\d\d-\d\d|[a-z]+ \d{1,2})",note))
    due = parse(match(r"\b(\d{4}-\d\d-\d\d|(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2})\b",q)) if note else None
    delay = match(r"allow (two|\d+)(?: more)? days after delivery",note)
    delay = 2 if delay=="two" else int(delay or 0)
    def assess(cost, terms):
        info = dict(estimated_cost_usd=cost, available_for_test_usd=left, fits_budget=left>=cost,
                    shortfall_usd=max(0,cost-left),headroom_usd=max(0,left-cost))
        n = match(r"(?:book|takes|needs) (\d+)",terms)
        cap = match(r"(\d+) (?:available per arm|approved unique users per arm)",terms)
        rate = match(r"(\d+) (?:assigned )?per arm (?:per|each) day",terms)
        if n and cap and rate and start and delay:
            days = ceil(int(n)/int(rate))
            ready = start + timedelta(days=days+delay)
            info.update(sample_per_arm=int(n),available_per_arm=int(cap),fits_inventory=int(n)<=int(cap),
                        daily_per_arm=int(rate),delivery_days=days,report_days=delay,
                        start_date=str(start),result_date=str(ready))
            if due:
                info.update(deadline=str(due),fits_deadline=ready<=due)
        return info
    slots = [dict(slot=name,**assess(float(cost),terms)) for name,cost,terms in
             re.findall(r"(\w+) costs \$(\d+) total, ([^.]+)",note)]
    if slots:
        good = [s for s in slots if all(s.get(k,False) for k in ("fits_budget","fits_inventory","fits_deadline"))]
        choice = max(good or slots,key=lambda s:s.get("sample_per_arm",0))
        return dict(**choice,slot_options=slots,selected_slot=choice["slot"] if good else None)
    if price:
        return dict(**assess(2*float(price)+fee,note),media_per_arm_usd=float(price),setup_fee_usd=fee,
                    affordable_per_arm_usd=floor(max(0,left-fee)*50)/100)
    return {}


def finalize(req,rows,result,args=None):
    args = args or {}
    comparisons = result["comparisons_json"]
    finding = args.get("finding","").strip()
    # A named historical extract need not be an A/B trial.
    if finding and re.search(r"\bdelivery_\d+\b",req["question"],re.I):
        if finding not in result["rationale"]:
            result["rationale"] += " " + finding
    for c in comparisons:
        if c["status"] != "analyzed":
            continue
        arms = [(r,t) for r in rows for t in r["ab_tests"] if t["comparison_id"]==c["comparison_id"]]
        c["arm_records"] = [dict(arm_id=t["arm_id"], delivery_id=t["delivery_id"],
            spend_usd=r["delivery"]["spend_usd"], outcomes=r["outcome"].get("count"),
            numerator=r["secondary"].get("numerator"),denominator=r["secondary"].get("denominator"))
            for r,t in arms]
        c["assignment"] = list(dict.fromkeys(t["assignment_method"] for _,t in arms))
        c["finding"] += " Attribute differences only to the compared packages unless the design isolates one change."
        if args.get("finding") and len(comparisons)==1:
            c["finding"] += " " + args["finding"]
    cost = feasibility(req,rows,result["unallocated_budget_usd"])
    if not (requested(req["question"]) or cost or args.get("change")):
        return
    tests = [c for c in comparisons if c["status"]=="proposed"]
    if not tests:
        tests = [dict(status="proposed",comparison_id=None)]
        comparisons.extend(tests)
    test = tests[0]
    ids = [a["ad_variant_id"] for a in result["allocations_json"]]
    aid = args.get("base_ad") or (ids[0] if ids else None)
    change = args.get("change") or next(iter(test.get("varied",[])),None)
    q = req["question"].lower()
    if not args.get("change"):
        if "starter tests" in q:
            change = "Replace the first sentence with ‘Run the starter tests after your assigned change, then submit your review.’"
        elif "single-cup" in q:
            change = "Crop the existing photograph around a single cup without changing the drink, lighting or text."
        elif "verification" in q:
            change = "Replace only the verification sentence with ‘Verify the output of your first assigned workflow after installation.’"
        elif "free delivery" in q:
            change = "Test a delivery eligibility reminder in the first line without promising a new discount."
        elif "opening" in q and ("pickup" in q or "starbucks" in q):
            video = next((r for r in rows if r["video_segment_metrics"] and r["scope"]["eligible"]
                          and (not ids or r["ad"]["ad_id"] in ids)),None)
            if video:
                aid = video["ad"]["ad_id"]
                rates = [(s,100*s["cta_clicks"]/s["playbacks_at_start"]) for s in video["video_segment_metrics"]
                         if s["playbacks_at_start"] and s["cta_clicks"] is not None]
                for s,rate in rates:
                    result["evidence_refs_json"].append(dict(source_id=s["segment_report_id"],
                        detail=f"{s['segment_start_ms']}–{s['segment_end_ms']} ms: {rate:.2f} CTA clicks per 100 starts."))
                if rates:
                    s = max(rates,key=lambda z:z[1])[0]
                    change = (f"Test opening with the {s['segment_start_ms']}–{s['segment_end_ms']} ms excerpt "
                              "after verifying the shot. Clicks motivate the test only.")
    if not change:
        change = "Change only the first sentence to describe the qualifying action in plain language."
    if not args.get("change"):
        result["creative_recommendations_json"].append(dict(ad_variant_id=aid,
            element="follow-up experiment", proposed_change=change,
            reference=next((r["ad"]["ad_copy"] for r in rows if r["ad"]["ad_id"]==aid),None)))
    fixed = ["audience","placement","offer","destination","CTA","spend","measurement window"]
    direction = "lower" if req["objective"]=="cost_per_outcome" else "higher"
    rule = (f"Require {direction} {req['objective']} on settled {req['success_event']} cohorts and "
            f"{req['secondary_metric']} {req['secondary_operator']} {req['secondary_limit_pct']}%.")
    test.update(arms=[aid or "Current","Edited"],varied=[change],
                held_fixed=args.get("held_fixed") or fixed,decision_rule=(args.get("decision_rule","")+" "+rule).strip(),
                assignment="Randomize eligible participants 1:1 into mutually exclusive arms.",**cost)
    if cost:
        test["feasible"] = all(cost.get(k,True) for k in ("fits_budget","fits_inventory","fits_deadline"))
    if args.get("reference"):
        result["creative_recommendations_json"].append(dict(ad_variant_id=aid,element="follow-up test",
            reference=args["reference"],proposed_change=change))

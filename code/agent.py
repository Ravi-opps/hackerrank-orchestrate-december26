from creative import enrich
import re
from collections import defaultdict, Counter
from optimizer import Offer, passes, project, score, solve
from terms import contribution, routing, cohorts


def status(row, cutoff, field):
    if (row.get("settles_on") or "") > cutoff:
        return "pending"
    return "confirmed" if row.get(field) is not None else "unavailable"


def bundle_options(question, keys):
    cap = re.search(r"([\d.]+)% uninstall cap in every funded market",question)
    def allowed(u,d):
        return not cap or 100*int(u)<=float(cap[1])*int(d)
    singles = re.findall(r"spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders "
                         r"from (\d+) installs with (\d+) expected uninstall", question)
    options = [Offer({keys[city,a]: int(p)}, int(n), True, int(u), int(d))
               for p,a,city,n,d,u in singles if (city,a) in keys and allowed(u,d)]
    parts = re.findall(r"\$(\d+) on (\w+) (ad_\d+) for (\d+)", question)
    counts = re.findall(r"(\d+)(?: uninstalls?)? from (\d+) \w+ installs", question)
    if len(parts)==len(counts)==2 and all((c,a) in keys for _,c,a,_ in parts) and all(allowed(*pair) for pair in counts):
        options.append(Offer({keys[c,a]: int(p) for p,c,a,_ in parts},
                             sum(int(n) for _,_,_,n in parts), True,
                             sum(int(u) for u, _ in counts), sum(int(d) for _, d in counts)))
    return options


def plan(req, store, *, blocked=(), exclusive=False, min_count=0, text_only=False):
    cid, cutoff, q = req["case_id"], req["as_of"], req["question"]
    budget, obj = float(req["budget_usd"]), req["objective"]
    op, threshold = req["secondary_operator"], float(req["secondary_limit_pct"])
    brief = store.briefs[req["campaign_id"]]
    records = list(store.retrieve(req))
    metrics, offers, refs, notes = [], [], [], []
    caps, scopes, tests, creative = {}, {}, defaultdict(list), {}
    bundle = "bundle overlaps" in q
    minimum = re.search(r"at least (\d+) confirmed", q, re.I)
    pooled=list(cohorts(records))
    pairs = Counter((r["scope"]["scope_id"], r["ad"]["ad_id"]) for r in pooled)
    for row in pooled:
        s, ad, d, lim, outcome, sec = (row[k] for k in
            ("scope", "ad", "delivery", "limit", "outcome", "secondary"))
        if ad["ad_source"] != "campaign" or ad["campaign_id"] != req["campaign_id"]:
            continue
        sid, aid, did = s["scope_id"], ad["ad_id"], d["delivery_id"]
        key = sid, aid
        spend, n = d["spend_usd"], outcome.get("count")
        ps, ss = status(outcome, cutoff, "count"), status(sec, cutoff, "numerator")
        if ss == "confirmed" and not sec.get("denominator"):
            ss = "unavailable"
        pct = 100 * sec["numerator"] / sec["denominator"] if ss == "confirmed" else None
        ok = passes(pct, op, threshold)
        bounds = routing(req,row) if ss=="pending" else None
        if bounds:
            ok = bounds["worst_pct"]<=threshold
            notes.append(f"{aid}: pending, authorized range {bounds['best_pct']}–{bounds['worst_pct']}%, "
                         f"tolerates {bounds['additional_tolerated']} additional misroutes.")
        if ps != "confirmed" or not spend:
            n = None
        reason = lim.get("reason") or ""
        fixed = bool(re.search(r"indivisible|full \$[\d.]+ booking|no partial|fixed reservation", reason, re.I)
                     or re.search(r"one more \$\d+ block|full-budget alternatives|one .*? booking\b", q, re.I)
                     and obj != "cost_per_outcome")
        price = lim.get("max_spend_usd")
        if price is None:
            price = budget
        signed = re.search(r"contribution (?:is )?\$([\d.]+)", reason, re.I)
        term = signed[1].rstrip(".") if signed else req["outcome_value_usd"]
        unit = contribution(q,aid,cutoff)
        if unit is None:
            unit = float(term) if term else None
        incentive = float(req["incentive_cost_usd"] or 0)
        count = project(n, spend, price) if fixed and n is not None else n
        value = score(obj, count, price if fixed else spend, unit, incentive) if count is not None else None
        primary = dict(name=obj, value=value, unit="outcomes" if obj == "max_confirmed_outcomes" else "USD",
                       status="pending" if ps == "pending" else "unavailable" if value is None
                       else "projected" if fixed else "confirmed", historical_spend_usd=spend,
                       qualifying_outcomes=n)
        if fixed:
            primary.update(booking_usd=price, projected_outcomes=count)
        secondary = dict(name=req["secondary_metric"], value=pct, unit="percent",
                         status=ss, operator=op, limit=threshold, meets_limit=ok)
        if bounds:
            secondary["bounds"]=bounds
        if obj=="net_value":
            primary.update(contribution_usd=unit,incentive_usd=incentive)
        members=row.get("members",[row])
        primary["deliveries"]=[m["delivery"]["delivery_id"] for m in members]
        if len(members)>1:
            for m in members:
                for table,field in (("delivery","delivery_id"),("outcome","report_id"),("secondary","report_id")):
                    if m[table].get(field):
                        refs.append(dict(source_id=m[table][field],detail=f"{aid} arm member: {m['delivery']['spend_usd']} USD, {m['outcome'].get('count')} outcomes, secondary {m['secondary'].get('numerator')}/{m['secondary'].get('denominator')}"))
            did=", ".join(primary["deliveries"])
        metrics.append(dict(ad_variant_id=aid, scope=dict(scope_id=sid), primary=primary, secondary=secondary))
        for source, detail in [(sid, f"{s['region']} {s['channel']} eligible={s['eligible']}, ceiling {s['max_spend_usd']}"),
                               (did, f"{aid} spent USD {spend} in {sid}"),
                               (outcome.get("report_id"), f"{req['success_event']}: {n} ({ps})"),
                               (sec.get("report_id"), f"{req['secondary_metric']}: {sec.get('numerator')}/{sec.get('denominator')} ({ss})"),
                               (lim.get("limit_id"), reason)]:
            if source and (len(members)==1 or source in (sid,lim.get("limit_id"))):
                refs.append(dict(source_id=source, detail=detail))
        for test in row["ab_tests"]:
            tests[test["comparison_id"]].append((test, f"{test['arm_id']} {did} {aid}: USD {spend}, "
                f"{n} qualifying, {obj}={value}, secondary={pct}%, pass={ok}"))
        if not s["eligible"] or lim.get("remaining_capacity") == 0 or price <= 0 or set(primary["deliveries"]).intersection(blocked):
            continue
        scopes[sid] = s["max_spend_usd"] if s["max_spend_usd"] is not None else budget
        caps[key] = price
        creative[key] = ad
        if bundle:
            continue
        if pairs[key] > 1:
            notes.append(f"{aid} needs cohort review in {sid}.")
            continue
        if ok is not True or value is None or not n or n < min_count or (minimum and n < int(minimum[1])):
            continue
        if fixed:
            gain = count if obj != "net_value" else value
            if gain > 0:
                offers.append(Offer({key: price}, gain, True))
        else:
            gain = value / spend if obj == "net_value" else n / spend
            if gain > 0:
                offers.append(Offer({key: 1}, gain))

    groups = [([k for k in caps if k[0] == sid], cap) for sid, cap in scopes.items()]
    shared = re.findall(r"shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)", q, re.I)
    active = [(date, float(amount)) for date, amount in shared if date <= cutoff]
    if active:
        groups.append(([k for k in caps if k[1] in re.findall(r"ad_\d+", q)], max(active)[1]))
    exclusions = []
    if bundle:
        offers = bundle_options(q,{(r["scope"]["region"],r["ad"]["ad_id"]):(r["scope"]["scope_id"],r["ad"]["ad_id"])
                                  for r in records if (r["scope"]["scope_id"],r["ad"]["ad_id"]) in caps})
        exclusions = [[i, j] for i, a in enumerate(offers) for j, b in enumerate(offers)
                      if i < j and a.costs.keys() & b.costs.keys()]
    elif exclusive and offers:
        # For a single-choice LP the best positive linear gain is at its feasible cap.
        for o in offers:
            if not o.fixed:
                key = next(iter(o.costs))
                price = min([budget, caps[key]] + [v for keys,v in groups if key in keys])
                o.costs[key] = price
                o.gain *= price
                o.fixed = True
        exclusions = [range(len(offers))]
    elif any(o.fixed for o in offers):
        exclusions = [[i for i, o in enumerate(offers) if o.fixed]]
    allocation, x = solve(offers, budget, caps, groups, exclusions, (op, threshold) if bundle else None)
    if bundle:
        for o, v in zip(offers, x):
            if v:
                notes.append(f"Signed forecast: {o.gain} orders, {o.numerator}/{o.denominator} uninstalls.")
        notes.append(f"Combined uninstalls/installs: {sum(o.numerator*v for o,v in zip(offers,x))}/"
                     f"{sum(o.denominator*v for o,v in zip(offers,x))}.")
    comparisons = []
    for tid, arms in tests.items():
        ids = sorted(set(t["arm_id"] for t, _ in arms))
        if len(ids) < 2:
            continue
        comparisons.append(dict(status="analyzed", comparison_id=tid, arms=ids,
            varied=list(dict.fromkeys(t["changed_element"] for t, _ in arms)),
            held_fixed=list(dict.fromkeys(t["held_fixed"] for t, _ in arms)),
            finding=" | ".join(f for _, f in arms)))
        refs.append(dict(source_id=tid, detail="Recorded design and arm assignments"))
    allocations, recommendations = [], []
    for (sid, aid), amount in allocation.items():
        allocations.append(dict(ad_variant_id=aid, scope=dict(scope_id=sid), allocation_usd=amount))
        ad = creative[sid, aid]
        line = ad["cta"] or ad["ad_copy"]
        if line:
            recommendations.append(dict(ad_variant_id=aid, element="CTA" if ad["cta"] else "copy",
                proposed_change="Retain the measured version for rollout.", reference=line))
            refs.append(dict(source_id=aid, detail=line))
    remaining = round(budget - sum(allocation.values()), 2)
    basis = {"cost_per_outcome": "Prioritize lower historical cost per qualifying outcome within caps",
             "max_confirmed_outcomes": "Maximize qualifying volume within caps",
             "net_value": "Maximize positive contribution after incentives and media"}[obj]
    notes.insert(0, f"{basis}. Require {req['secondary_metric']} {op} {threshold}%. "
                 f"Allocate USD {budget-remaining:.2f} of {budget:.2f}.")
    result = dict(case_id=cid, allocations_json=allocations, unallocated_budget_usd=remaining,
                  decision_metrics_json=metrics, creative_recommendations_json=recommendations,
                  comparisons_json=comparisons, evidence_refs_json=refs, rationale=" ".join(dict.fromkeys(notes)))
    if not text_only:
        enrich(req, records, result)
        from experiments import finalize
        finalize(req, records, result)
    trace = dict(request=req, brief=brief, evidence=records, variables=x,
                 offers=[dict(costs=list(o.costs.items()), gain=o.gain, fixed=o.fixed) for o in offers],
                 decision=result)
    if hasattr(store,"peers") and (re.search(r"peer|benchmark|competitor",q,re.I)
            or any(a["brand"].lower() in q.lower() for a in store.peers(req))):
        trace["peer_copy"] = store.peers(req)
        for peer in trace["peer_copy"]:
            refs.append(dict(source_id=peer["ad_id"],detail=f"{peer['brand']} copy only: {peer['ad_copy']}"))
        for r in records:
            if r["ad"]["ad_source"]=="peer":
                refs.append(dict(source_id=r["delivery"]["delivery_id"],
                                 detail="Peer delivery. Require matching audience, qualifying event and measurement period before benchmarking."))
    if hasattr(store,"reference"):
        trace["references"]=store.reference(req)
        for record in trace["references"]:
            d=record["delivery"]
            refs.append(dict(source_id=d["delivery_id"],detail=f"Reference only: {record['ad']['brand']}, "
                f"{record['scope']['audience']}, {d['clicks']} clicks from {d['impressions']} impressions."))
            for report in record["reports"]:
                refs.append(dict(source_id=report["report_id"],detail=report.get("measurement_definition")
                    or f"Reference {report.get('event') or report.get('metric')} on {report['reported_on']}"))
    return result, trace

"""Parse signed overrides without inferring terms from unrelated offers."""
import re
from collections import defaultdict


def contribution(q, aid, cutoff):
    clauses = re.findall(r"contribution terms published and effective on ([\d-]+) are ([^.]+(?:\.\d+[^.]*)*)",q,re.I)
    for date, clause in sorted(clauses,reverse=True):
        if date <= cutoff:
            terms = {a:float(p) for p,a in re.findall(
                r"\$(\d+(?:\.\d+)?)\s+(?:per qualifying \w+\s+)?for (ad_\d+)\b",clause)}
            if aid in terms:
                return terms[aid]


def routing(req,row):
    q,sec=req["question"],row["secondary"]
    if (req["secondary_metric"]!="live_mode_misrouting_rate" or req["secondary_operator"]!="<="
        or "worst-case" not in q or "at most one misroute" not in q or sec.get("numerator") is not None
        or not sec.get("report_id") or sec["reported_on"]>req["as_of"]
        or not re.search(r"\b(prueba|enlace|pago)\b",row["ad"]["ad_copy"],re.I)):
        return None
    m=re.search(r"fixed (\d+)-checkout cohort: (\d+) have been adjudicated.*?records (\d+) misroutes among the (\d+) adjudicated",q)
    if not m:
        return None
    total,done,n,confirmed=map(int,m.groups())
    if not (total==sec["denominator"] and done==confirmed and 0<=n<=done<total):
        return None
    return dict(best_pct=100*n/total,worst_pct=100*(n+total-done)/total,
                additional_tolerated=int(float(req["secondary_limit_pct"])*total/100)-n,
                unresolved=total-done,adjudicated=done,known_misroutes=n)


def cohorts(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[r["scope"]["scope_id"],r["ad"]["ad_id"]].append(r)
    for group in groups.values():
        if len(group)==1:
            yield group[0]
            continue
        arms=[{(t["comparison_id"],t["arm_id"]) for t in r["ab_tests"]} for r in group]
        signed=" ".join(t["assignment_method"] for r in group for t in r["ab_tests"])
        compatible=all(len({r["secondary"].get(k) for r in group})==1 for k in ("metric","window_days"))
        if not (set.intersection(*arms) and compatible and
                re.search("disjoint subjects|passed deduplication|randomized share",signed,re.I)
                and not re.search("overlap|replacement subjects|duplicate subjects",signed,re.I)):
            yield from group
            continue
        pooled=dict(group[0],members=group)
        for table,fields in (("delivery",["spend_usd"]),("outcome",["count"]),("secondary",["numerator","denominator"])):
            obj=pooled[table]=group[0][table].copy()
            for f in fields:
                values=[r[table].get(f) for r in group]
                obj[f]=sum(values) if None not in values else None
            if table!="delivery":
                obj["settles_on"]=max(r[table].get("settles_on") or "" for r in group)
        yield pooled

"""Validate signed alternatives from raw request text independently of solver output."""
import re
from decimal import Decimal
from math import isclose


def check_signed(trace,errors,review):
    req=trace["request"]
    q=req["question"]
    result=trace["decision"]
    allocated={(a["scope"]["scope_id"],a["ad_variant_id"]):a["allocation_usd"] for a in result["allocations_json"]}
    rows=[r for r in trace["evidence"] if r["scope"]["eligible"] and r["ad"]["ad_source"]=="campaign"]
    metrics={(m["scope"]["scope_id"],m["ad_variant_id"]):m for m in result["decision_metrics_json"]}
    if "contribution terms published and effective on" in q:
        terms=re.search(r"effective on (\d{4}-\d\d-\d\d) are (.+?)\. These",q)
        if not terms or terms[1]>req["as_of"]:
            review.append("Check signed price availability")
            return
        offers={}
        for amount,aid in re.findall(r"\$([0-9.]+)[^$]*?(ad_\d+)",terms[2]):
            for r in rows:
                if r["ad"]["ad_id"]!=aid:
                    continue
                key=r["scope"]["scope_id"],aid
                price=Decimal(req["budget_usd"])
                n=int(price*r["outcome"]["count"]/Decimal(str(r["delivery"]["spend_usd"])))
                net=n*(Decimal(amount)-Decimal(req["incentive_cost_usd"] or 0))-price
                m=metrics[key]
                if m["primary"]["value"] is None or not isclose(float(net),m["primary"]["value"]):
                    errors.append("Missing or incorrect signed contribution for "+aid)
                if m["secondary"]["meets_limit"] and net>0:
                    offers[key]=net
        if offers and (len(allocated)!=1 or offers.get(next(iter(allocated),None))!=max(offers.values())):
            errors.append("Inferior signed contribution")
    if "bundle overlaps" in q:
        options=[]
        for p,aid,city,n,d,u in re.findall(r"\$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+)",q):
            options.append([(city,aid,int(p),int(n),int(u),int(d))])
        amounts=re.findall(r"\$(\d+) on (\w+) (ad_\d+) for (\d+)",q)
        rates=re.findall(r"(\d+)(?: uninstalls?)? from (\d+) (\w+) installs",q)
        rates={city:(int(num),int(den)) for num,den,city in rates}
        if len(options)!=2 or len(amounts)!=2 or len(rates)!=2:
            review.append("Unrecognized fixed offer format")
            return
        options.extend([options[0]+options[1],[(city,aid,int(p),int(n),*rates[city]) for p,city,aid,n in amounts]])
        local=re.search(r"(\d+)% uninstall cap",q)
        valid=[]
        for option in options:
            if sum(o[2] for o in option)>float(req["budget_usd"]):
                continue
            if local and any(100*o[4]>int(local[1])*o[5] for o in option):
                continue
            if 100*sum(o[4] for o in option)>float(req["secondary_limit_pct"])*sum(o[5] for o in option):
                continue
            plan={}
            for city,aid,p,*_ in option:
                for r in rows:
                    s=r["scope"]
                    if s["region"]==city and r["ad"]["ad_id"]==aid and all(
                        cap is None or p<=cap for cap in [s["max_spend_usd"],r["limit"].get("max_spend_usd")]):
                        plan[s["scope_id"],aid]=p
            if len(plan)==len(option):
                valid.append((sum(o[3] for o in option),plan))
        if not any(a==allocated and n==max(v[0] for v in valid) for n,a in valid):
            errors.append("Invalid market rate or inferior signed booking")
    if "worst-case" in q and "adjudicated" in q and req["secondary_metric"]=="live_mode_misrouting_rate":
        audit=re.search(r"records (\d+) misroutes among the (\d+)",q)
        if not audit:
            review.append("Missing routing adjudication")
            return
        allowed={}
        for r in rows:
            key=r["scope"]["scope_id"],r["ad"]["ad_id"]
            sec=r["secondary"]
            den=sec["denominator"]
            n=sec["numerator"]
            if n is None:
                n=int(audit[1])+den-int(audit[2])
                bounds=metrics[key]["secondary"].get("bounds",{})
                if bounds.get("worst_pct")!=n*100/den or bounds.get("best_pct")!=int(audit[1])*100/den:
                    errors.append("Missing or incorrect routing bounds")
            if n*100<=float(req["secondary_limit_pct"])*den:
                allowed[key]=r["delivery"]["spend_usd"]/r["outcome"]["count"]
        if allowed and allocated!={min(allowed,key=allowed.get):float(req["budget_usd"])}:
            errors.append("Routing bound winner mismatch")


def conflicts(text,allocations):
    pattern=r"\b(?:allocate|spend|book|fund|commit|assign|put)\s+(?:(?:all|the full)\s+)?(?:USD\s*|\$)([\d.]+)(?: of (?:the )?\$[\d.]+)? (?:to|on|for) (ad_\d+)\b"
    for amount,aid in re.findall(pattern,text,re.I):
        values=[a["allocation_usd"] for a in allocations if a["ad_variant_id"]==aid]
        if not any(isclose(float(amount),v) for v in [*values,sum(values)]):
            return True
    return False

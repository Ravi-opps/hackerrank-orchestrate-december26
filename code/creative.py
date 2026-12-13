"""Use observed copy, playback windows and optional human-reviewed media annotations."""
import json
import re
from pathlib import Path


def enrich(req, records, result):
    from experiments import requested
    question = req["question"]
    refs = result["evidence_refs_json"]
    funded = {(a["scope"]["scope_id"], a["ad_variant_id"]) for a in result["allocations_json"]}
    annotations = Path(__file__).with_name("media_notes.json")
    notes = json.loads(annotations.read_text(encoding="utf8")) if annotations.exists() else {}
    change = re.search(r"draft creative question is [‘'](.*?)[’']", question, re.I)
    proposal = change[1] if change else None
    for row in records:
        ad, d = row["ad"], row["delivery"]
        aid = ad["ad_id"]
        if (d["scope_id"], aid) not in funded:
            continue
        segments = [r for r in row["video_segment_metrics"] if r["playbacks_at_start"]]
        if segments:
            seg = min(segments, key=lambda r: r["segment_start_ms"])
            window = f"{seg['segment_start_ms']/1000:g}–{seg['segment_end_ms']/1000:g}s"
            refs.append(dict(source_id=seg["segment_report_id"], detail=(
                f"{window}: {seg['playbacks_at_start']} starts and {seg['playbacks_at_end']} at end. "
                "Engagement alone does not establish order lift.")))
        if ad["media_path"] in notes:
            note = notes[ad["media_path"]]
            refs.append(dict(source_id=aid, detail=note["reference"]))
            result["creative_recommendations_json"].append(dict(ad_variant_id=aid, **note))
            proposal = proposal or note["proposed_change"]
        if not proposal and requested(question) and ad["ad_copy"]:
            proposal = f"Lead the caption with the benefit of {req['success_event'].replace('_',' ')}."
    if not proposal:
        return
    direction = "lower" if req["objective"] == "cost_per_outcome" else "higher"
    test = dict(status="proposed", comparison_id=None, arms=["Current", "Edited"],
                varied=[proposal], held_fixed=["audience", "placement", "offer", "spend", "measurement window"],
                decision_rule=f"Switch only with {direction} {req['objective']} on settled cohorts "
                f"and {req['secondary_metric']} {req['secondary_operator']} {req['secondary_limit_pct']}%.")
    result["comparisons_json"].append(test)

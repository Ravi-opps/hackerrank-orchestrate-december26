"""Re-run local tools with saved model responses and verify the complete CSV before promotion."""
import argparse
import json
import re
import tempfile
from collections import Counter
from pathlib import Path
import publish
from evidence import Store, requests
from tools import CaseTools
from evaluation.main import evaluate


def replay(old, db):
    req = old["request"]
    agent = CaseTools(req, db, "media" in old)
    if old["evidence"] != agent.rows or old["references"] != db.reference(req):
        raise ValueError("Evidence changed, fresh inference required")
    for call in old["tools"]:
        if call["name"] == "inspect_media":
            # Replay the original timestamped evidence without resampling the video.
            agent.assets = old["media"]
            agent.calls.append(call)
            agent.seen.add(call["name"])
        else:
            agent.call(call["name"],call["arguments"])
    if not agent.done:
        raise ValueError("Cached tool sequence did not finish")
    trace = agent.trace
    trace["usage"] = old["usage"]
    trace["inference_source"] = "Saved model responses, local benchmark replay"
    trace["verdict"] = evaluate(trace)
    result = trace["decision"]
    finding = old["tools"][-1]["arguments"]["finding"].strip()
    if not finding or finding not in result["rationale"]:
        raise ValueError("Finding missing")
    if any(v != result[k] for k,v in old["decision"].items() if k!="rationale"):
        raise ValueError("Unexpected decision changes")
    return trace


def main(promote):
    db = Store()
    root = publish.ROOT/"sample_benchmark"
    root.mkdir(exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="benchmark_replay_",dir=root))
    counts = Counter()
    for req in requests():
        filename = req["case_id"]+".json"
        old = json.loads((publish.EVAL/"traces"/filename).read_text(encoding="utf8"))
        if req != old["request"]:
            raise ValueError("Request mismatch")
        t = old
        if re.search(r"\bdelivery_\d+\b",req["question"],re.I):
            t = replay(old,db)
            counts[old["verdict"].split()[0], t["verdict"].split()[0]] += 1
            if not t["verdict"].startswith("PASS"):
                print(req["case_id"],ascii(t["verdict"][:120]))
        (stage/filename).write_text(json.dumps(t,allow_nan=False),encoding="utf8")
    print(counts,stage.name)
    if promote:
        publish.WORK=stage
        if not publish.publish():
            raise SystemExit(1)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--publish",action="store_true")
    main(parser.parse_args().publish)

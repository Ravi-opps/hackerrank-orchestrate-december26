"""Case-scoped text tools. No unrestricted SQL, files, network or media access."""
from agent import plan
from evaluation.main import evaluate


def function(name, description, **fields):
    return dict(type="function", name=name, description=description, strict=True,
                parameters=dict(type="object", properties=fields, required=list(fields),
                                additionalProperties=False))


STRING = {"type":"string"}
STRINGS = {"type":"array", "items":STRING}
TOOLS = [
    function("read_brief", "Read the client's brief and current request."),
    function("get_evidence", "Retrieve scopes, ad copy, limits, deliveries and cutoff-filtered reports."),
    function("get_comparisons", "Read completed arm assignments, changes and controls for this case."),
    function("optimize", "Run LP or MILP with the request objective, rates and caps. "
             "Only add restrictions explicitly supported by cited records. Default [], false, 0. "
             "exclusive means at most one placement. Use false for bundles. "
             "blocked contains delivery IDs, never ad IDs. Explain any restrictions.",
             blocked=STRINGS, exclusive={"type":"boolean"}, min_count={"type":"integer","minimum":0},
             justification=STRING),
    function("finish", "Explain the latest solver plan using its evidence IDs. "
             "Give only text-based recommendations, flag missing evidence. Do not alter amounts.",
             rationale=STRING, sources=STRINGS, review=STRINGS)
]


MEDIA = function("inspect_media", "Inspect eligible case stills and timestamped frames from reported windows.")
OBS = dict(delivery_id=STRING,timestamp_ms={"type":["integer","null"]},detail=STRING)
FINISH = function("finish", "Report completed findings. If a test is requested specify one change, "
                  "its base ad and controls. Otherwise leave change empty.",
                         rationale=STRING, sources=STRINGS, review=STRINGS, finding=STRING,
                         base_ad=STRING, reference=STRING, change=STRING, held_fixed=STRINGS, decision_rule=STRING)
TOOLS[-1] = FINISH
VISUAL_FINISH = function("finish", "Assemble findings. Use original frame timestamps in ms, null for stills. "
    "Observations must describe only what is visible in that frame. Report compatibility with the signed placement separately.",
    **FINISH["parameters"]["properties"], observations=dict(type="array",items=dict(type="object",
    properties=OBS,required=list(OBS),additionalProperties=False)), incompatible_deliveries=STRINGS)


class CaseTools:
    def __init__(self, req, store, media=False):
        self.req, self.store = req, store
        self.rows = list(store.retrieve(req))
        self.seen = set()
        self.calls = []
        self.result = None
        self.trace = None
        self.done = False
        self.media = media
        self.assets = []

    def call(self, name, args):
        if self.done:
            raise ValueError("Case already closed")
        self.calls.append(dict(name=name, arguments=args))
        if name == "inspect_media" and self.media:
            from media_tool import inspect_media, image_inputs
            self.assets = inspect_media(self.rows,question=self.req["question"])
            output = image_inputs(self.assets) or "No eligible media with supported windows."
        elif name == "read_brief":
            output = dict(brief=self.store.briefs[self.req["campaign_id"]], request=self.req)
        elif name == "get_evidence":
            output = [{**{k:r[k] for k in ("scope","delivery","limit","outcome","secondary")},
                       "ad":{k:v for k,v in r["ad"].items() if k != "media_path"}} for r in self.rows]
        elif name == "get_comparisons":
            output = [a for r in self.rows for a in r["ab_tests"]]
            if hasattr(self.store,"peers"):
                output = dict(arms=output,peer_copy_only=self.store.peers(self.req),
                              reference_only=self.store.reference(self.req))
        elif name == "optimize":
            if not {"read_brief","get_evidence","get_comparisons"} <= self.seen:
                return {"error":"Read brief, evidence and comparisons first."}
            known = {r["delivery"]["delivery_id"] for r in self.rows}
            if not set(args["blocked"]) <= known:
                return {"error":"Unknown delivery ID."}
            if any(args[k] for k in ("blocked","exclusive","min_count")) and not args["justification"].strip():
                return {"error":"Justify restrictions from the request or records."}
            self.result, self.trace = plan(self.req, self.store, text_only=True,
                **{k:args[k] for k in ("blocked","exclusive","min_count")})
            for a in self.assets:
                self.result["evidence_refs_json"].append(dict(source_id=a.get("segment_id") or a["ad_id"],
                    detail=f"{a['delivery_id']} " + (f"{a['window_ms']} ms, frame {a['timestamp_ms']} ms"
                    if a.get("segment_id") else "catalog reference only, played window unknown"
                    if a["kind"]=="frame" else "catalog still")))
            output = dict(plan=self.result, checks=evaluate(self.trace,allocation_only=True))
        elif name == "finish":
            if self.result is None:
                return {"error":"Run optimize first."}
            from evaluation.decisions import conflicts
            if conflicts(args["rationale"],self.result["allocations_json"]):
                return {"error":"Explicit funding statement conflicts with solver amounts. Recheck the draft."}
            funded={(a["scope"]["scope_id"],a["ad_variant_id"]) for a in self.result["allocations_json"]}
            if any(r["delivery"]["delivery_id"] in args.get("incompatible_deliveries",[])
                   and (r["scope"]["scope_id"],r["ad"]["ad_id"]) in funded for r in self.rows):
                return {"error":"Incompatible rollout is funded. Block it via optimize or check whether a signed crop resolves it."}
            known = {r["source_id"] for r in self.result["evidence_refs_json"]}
            if not args["sources"] or not set(args["sources"]) <= known or not args["rationale"].strip():
                return {"error":"Supply rationale and valid source IDs.", "allowed":sorted(known)}
            self.result["rationale"] += " " + args["rationale"]
            if self.media:
                self.trace["media"] = [{k:v for k,v in a.items() if k!="path"} for a in self.assets]
                self.trace["observations"] = args["observations"]
                self.trace["incompatible"] = args["incompatible_deliveries"]
            from experiments import finalize
            finalize(self.req,self.rows,self.result,args)
            self.trace["review"] = args["review"]
            self.trace["tools"] = self.calls
            self.trace["verdict"] = evaluate(self.trace)
            if self.media and all("path" in a for a in self.assets) and not self.trace["verdict"].startswith("FAIL"):
                from media_tool import remember
                remember(self.assets,args["observations"])
            self.done = True
            output = {"complete":True}
        else:
            raise ValueError("Unsupported tool")
        self.seen.add(name)
        return output

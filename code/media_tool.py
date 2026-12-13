"""Read case-linked stills or sample only the reported video windows."""
import base64
import json
import hashlib
import re
import subprocess
from tempfile import NamedTemporaryFile
from pathlib import Path
from evidence import DATA
from video_frames import extract_frames

CACHE = DATA.parent / "sample_benchmark" / "cache"


def needs_media(req, rows):
    text = req["question"] + " " + " ".join(r["limit"].get("reason") or "" for r in rows)
    return any(r["ad"]["media_path"] and r["scope"]["eligible"] for r in rows) and bool(
        re.search(r"video|still\b|image|clip|creative|framing|crop|opening|shot|footage|gallery|"
                  r"visible|visually|artwork|overlay|timestamp|pictured|look at|as served|scene", text, re.I))


def save(path, obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile("w",dir=path.parent,delete=False,encoding="utf8") as f:
        json.dump(obj,f)
    Path(f.name).replace(path)


def remember(assets, observations):
    for obs in observations:
        matches = [a for a in assets if a["delivery_id"] == obs["delivery_id"]
                   and a.get("timestamp_ms") == obs["timestamp_ms"]]
        if len(matches)==1 and obs["detail"].strip():
            save(CACHE / (matches[0]["digest"]+".note"), obs["detail"])


def inspect_media(rows, output_dir=None, question=""):
    assets = []
    for r in rows:
        ad = r["ad"]
        if not r["scope"]["eligible"] or ad["ad_source"] != "campaign" or not ad["media_path"]:
            continue
        if len(ad["media_path"].splitlines())>1:
            for card,path in enumerate(ad["media_path"].splitlines(),1):
                if path.strip():
                    sub = dict(r,ad=dict(ad,media_path=path.strip()))
                    assets.extend(dict(a,card=card) for a in inspect_media([sub],output_dir))
            continue
        source = (DATA / ad["media_path"]).resolve()
        if not source.is_relative_to((DATA / "media").resolve()):
            raise ValueError("Outside media directory")
        item = dict(delivery_id=r["delivery"]["delivery_id"], ad_id=ad["ad_id"])
        if source.suffix.lower() == ".jpg":
            assets.append(dict(item, path=str(source), kind="still"))
            crop=re.search(r"top (\d+)% of (?:the image|its height)",question+" "+(r["limit"].get("reason") or ""),re.I)
            if crop and 0<int(crop[1])<100:
                CACHE.mkdir(parents=True,exist_ok=True)
                with NamedTemporaryFile(suffix=".jpg",dir=CACHE,delete=False) as f:
                    preview=f.name
                subprocess.run(["ffmpeg","-nostdin","-loglevel","error","-y","-i",str(source),
                    "-vf",f"crop=iw:ih*{crop[1]}/100:0:0","-frames:v","1",preview],check=True)
                assets.append(dict(item,path=preview,kind="still",render=f"Approved rollout crop top {crop[1]}%, historical full still above"))
        elif source.suffix.lower() == ".mp4":
            segments = r["video_segment_metrics"]
            if not segments:
                duration = subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration",
                    "-of","default=nw=1:nk=1",str(source)],text=True)
                segments = [dict(segment_start_ms=0,segment_end_ms=max(1,int(float(duration)*1000)),
                                 segment_report_id=None)]
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            for seg in sorted(segments, key=lambda v:v["segment_start_ms"]):
                start, end = seg["segment_start_ms"], seg["segment_end_ms"]
                n = 3 if seg["segment_report_id"] else 10
                step = max(1000,(end-start+n-1)//n)
                index = CACHE / f"{digest}-{start}-{end}-{step}.json"
                frames = json.loads(index.read_text()) if index.exists() else []
                root = Path(output_dir or CACHE).resolve()
                if not frames or not all(Path(f["path"]).resolve().is_relative_to(root)
                                         and Path(f["path"]).is_file() for f in frames):
                    frames = extract_frames(source,start,end,step,root)
                    save(index,frames)
                for f in frames:
                    if start <= f["timestamp_ms"] < end:
                        assets.append(dict(item, **f, kind="frame", window_ms=[start,end],
                                           segment_id=seg["segment_report_id"]))
    for a in assets:
        a["digest"] = hashlib.sha256(Path(a["path"]).read_bytes()).hexdigest()
        note = CACHE / (a["digest"]+".note")
        if note.exists():
            a["cached_observation"] = json.loads(note.read_text())
    return assets


def image_inputs(assets):
    parts = []
    seen = {}
    for a in assets:
        if a["digest"] in seen:
            parts.append(dict(type="input_text",text=json.dumps(dict(
                delivery_id=a["delivery_id"],ad_id=a["ad_id"],timestamp_ms=a.get("timestamp_ms"),
                card=a.get("card"),same_image_as=seen[a["digest"]]))))
            continue
        seen[a["digest"]] = dict(delivery_id=a["delivery_id"],timestamp_ms=a.get("timestamp_ms"),card=a.get("card"))
        parts.append(dict(type="input_text",text=json.dumps({k:v for k,v in a.items() if k not in ("path","digest")})))
        if a.get("cached_observation"):
            continue
        data = base64.b64encode(Path(a["path"]).read_bytes()).decode("ascii")
        parts.append(dict(type="input_image", image_url="data:image/jpeg;base64,"+data))
    return parts


if __name__ == "__main__":
    from evidence import Store, requests
    import sys
    request = next(r for r in requests() if r["case_id"] == sys.argv[1])
    folder = DATA.parent / "sample_benchmark" / request["case_id"]
    folder.mkdir(parents=True,exist_ok=True)
    assets = inspect_media(Store().retrieve(request), folder)
    (folder/"media.json").write_text(json.dumps(assets, indent=2),encoding="utf8")
    print(len(assets), "local images")

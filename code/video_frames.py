"""Extract JPEGs with original presentation times. Requires ffmpeg on PATH."""
import argparse
import json
import re
import subprocess
from pathlib import Path
from tempfile import mkdtemp


def extract_frames(video, start_ms, end_ms, step_ms=1000, output_dir=None):
    """Sample [start_ms, end_ms) in the source video. Return timestamped paths."""
    if not all(type(x) is int for x in (start_ms, end_ms, step_ms)):
        raise TypeError("Use integer milliseconds")
    if not 0 <= start_ms < end_ms or step_ms <= 0:
        raise ValueError("Expected 0 <= start_ms < end_ms and positive step_ms")
    source = Path(video).absolute()
    output_dir = output_dir or Path.cwd() / "sample_benchmark" / "frames"
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="frames-", dir=output_dir)).absolute()
    # Select the first frame in each interval without resetting its timestamp.
    bucket = f"floor((t*1000-{start_ms})/{step_ms})"
    filters = (
        f"trim=start={start_ms/1000}:end={end_ms/1000},"
        f"select='isnan(prev_selected_t)+gt({bucket},{bucket.replace('t*', 'prev_selected_t*')})',"
        "scale='min(960,iw)':'min(960,ih)':force_original_aspect_ratio=decrease,showinfo"
    )
    result = subprocess.run([
        "ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", str(source),
        "-map", "0:v:0", "-vf", filters, "-fps_mode", "vfr", "-q:v", "2",
        "frame_%05d.jpg",
    ], cwd=folder, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(result.stderr[-1500:])
    times = re.findall(r"Parsed_showinfo[^\n]*?\bpts_time:\s*([0-9.eE+-]+)", result.stderr)
    files = sorted(folder.glob("frame_*.jpg"))
    if not files or len(times) != len(files):
        raise ValueError("No frames in window or timestamp count mismatch")
    frames = [{"timestamp_ms": round(float(t)*1000), "path": str(p)}
              for t, p in zip(times, files)]
    (folder / "frames.json").write_text(json.dumps(frames, indent=2), encoding="utf8")
    return frames


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video")
    parser.add_argument("--start-ms", type=int, default=0)
    parser.add_argument("--end-ms", type=int, required=True)
    parser.add_argument("--step-ms", type=int, default=1000)
    parser.add_argument("--output-dir")
    print(json.dumps(extract_frames(**vars(parser.parse_args())), indent=2))



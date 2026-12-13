from pathlib import Path
import tempfile
import shutil
import publish

if __name__ == "__main__":
    target = publish.ROOT / "output.csv"
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        publish.WORK = temp / "work"
        shutil.copytree(publish.EVAL / "traces", publish.WORK)
        publish.EVAL = temp / "evaluation"
        publish.EVAL.mkdir()
        publish.ROOT = temp
        publish.publish()
        result = (temp / "output.csv").read_bytes()
        if target.exists() and target.read_bytes() != result:
            raise SystemExit("Existing output.csv differs. Preserved existing file.")
        if not target.exists():
            target.write_bytes(result)
        print("Verified output.csv against packaged decisions.")

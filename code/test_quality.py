import unittest
from main import run_case, requests, store, evaluate
from media_tool import needs_media, inspect_media
from unittest.mock import patch
from shutil import which


class Quality(unittest.TestCase):
    def sample(self, cid):
        return run_case(next(r for r in requests(True) if r["case_id"]==cid))

    def test_price_and_tamper(self):
        row,t = self.sample("case_637")
        test = row["comparisons_json"][-1]
        self.assertEqual(test["estimated_cost_usd"],50)
        self.assertFalse(test["fits_budget"])
        test["estimated_cost_usd"] = 25
        self.assertTrue(evaluate(t).startswith("FAIL"))

    def test_arm_and_missing_citation(self):
        row,t = self.sample("case_01")
        row["comparisons_json"][0]["arms"].pop()
        self.assertIn("Missing comparison arm",evaluate(t))
        row["evidence_refs_json"] = []
        self.assertIn("Missing funded evidence",evaluate(t))

    def test_time_and_inventory(self):
        n = 0
        for req in requests():
            rows = list(store().retrieve(req))
            if not any("day zero" in (r["limit"].get("reason") or "") for r in rows):
                continue
            row,t = run_case(req)
            test = row["comparisons_json"][-1]
            self.assertIn("fits_deadline",test)
            self.assertIn("fits_inventory",test)
            self.assertFalse(evaluate(t).startswith("FAIL"))
            n += 1
        self.assertEqual(n,6)

    def test_invalid_timestamp_and_visual_selection(self):
        req = next(r for r in requests() if r["case_id"]=="case_71")
        row,t = run_case(req)
        self.assertTrue(needs_media(req,t["evidence"]))
        a = row["allocations_json"][0]
        record = next(r for r in t["evidence"] if r["ad"]["ad_id"]==a["ad_variant_id"])
        did = record["delivery"]["delivery_id"]
        t["incompatible"] = [did]
        t["media"] = [dict(segment_id=record["video_segment_metrics"][0]["segment_report_id"],
                           timestamp_ms=-1,delivery_id=did,kind="frame")]
        self.assertIn("Frame outside",evaluate(t))
        self.assertIn("visually incompatible",evaluate(t))

    @unittest.skipUnless(which("ffmpeg") and which("ffprobe"),"needs ffmpeg")
    def test_preview_cached(self):
        req = next(r for r in requests() if r["case_id"]=="case_71")
        record = next(r for r in store().retrieve(req) if r["scope"]["eligible"])
        record["video_segment_metrics"]=[]
        assets = inspect_media([record])
        self.assertTrue(assets and all(not a["segment_id"] for a in assets))
        with patch("media_tool.extract_frames",side_effect=AssertionError):
            self.assertEqual(assets,inspect_media([record]))

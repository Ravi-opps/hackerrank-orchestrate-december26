import unittest
from evidence import Store, requests
from tools import CaseTools
from shutil import which


class MediaTests(unittest.TestCase):
    def case(self, cid):
        return CaseTools(next(r for r in requests() if r["case_id"] == cid), Store(), media=True)

    def test_nike(self):
        t = self.case("case_78")
        parts = t.call("inspect_media", {})
        self.assertEqual([a["kind"] for a in t.assets], ["still", "still"])
        self.assertEqual(sum(p["type"]=="input_image" for p in parts)
                         +sum("cached_observation" in a for a in t.assets),2)

    @unittest.skipUnless(which("ffmpeg"), "ffmpeg not installed")
    def test_video_windows_local_only(self):
        t = self.case("case_71")
        t.call("inspect_media", {})
        self.assertEqual(len({a["segment_id"] for a in t.assets}), 6)
        for a in t.assets:
            start, end = a["window_ms"]
            self.assertTrue(start <= a["timestamp_ms"] < end)

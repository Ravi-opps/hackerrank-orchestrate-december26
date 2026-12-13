import unittest
from main import requests,store,run_case,evaluate
from evaluation.decisions import conflicts
from terms import contribution


class Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases={r["case_id"]:r for r in requests()}

    def get(self,num):
        result,trace=run_case(self.cases[f"case_{num}"])
        self.assertFalse(evaluate(trace).startswith("FAIL"),trace["verdict"])
        return result,trace

    def test_prices(self):
        for number,winner in [(36,"ad_09"),(44,"ad_50"),(158,"ad_123"),
                              (296,"ad_124"),(532,"ad_11"),(569,"ad_51")]:
            result,t=self.get(number)
            self.assertEqual(result["allocations_json"][0]["ad_variant_id"],winner)
            self.assertIsNone(contribution(t["request"]["question"],winner,"2020-01-01"))
            result["decision_metrics_json"][1]["primary"]["value"]=None
            self.assertIn("incorrect signed contribution",evaluate(t))

    def test_market_ceiling(self):
        for num,amounts in [(442,[42,58]),(293,[60,60])]:
            a,t=self.get(num)
            self.assertEqual(sorted(v["allocation_usd"] for v in a["allocations_json"]),amounts)
            if num==442:
                for v in a["allocations_json"]:
                    v["allocation_usd"]=60
                a["unallocated_budget_usd"]=0
                self.assertIn("Invalid market rate",evaluate(t))

    def test_pending(self):
        for num,expected,upper in [(642,"ad_191",2),(643,"ad_107",3)]:
            a,t=self.get(num)
            self.assertEqual(a["allocations_json"][0]["ad_variant_id"],expected)
            sec=next(m["secondary"] for m in a["decision_metrics_json"] if m["ad_variant_id"]=="ad_191")
            self.assertIsNone(sec["value"])
            self.assertEqual(sec["status"],"pending")
            self.assertEqual(sec["bounds"]["worst_pct"],upper)
            sec["bounds"]["worst_pct"]=0
            self.assertTrue(evaluate(t).startswith("FAIL"))

    def test_trial_pooling(self):
        a,t=self.get(107)
        self.assertEqual(a["allocations_json"][0]["ad_variant_id"],"ad_156")
        self.assertEqual(a["decision_metrics_json"][1]["primary"]["qualifying_outcomes"],168)
        self.assertEqual(self.get(161)[0]["allocations_json"][0]["ad_variant_id"],"ad_92")

    def test_ref(self):
        for num in (106,133):
            a,t=self.get(num)
            self.assertEqual(len(t["references"]),1)
            self.assertNotIn(t["references"][0]["scope"]["scope_id"],[x["scope"]["scope_id"] for x in a["allocations_json"]])

    def test_benchmark_without_trial(self):
        from experiments import finalize
        a,t=self.get(57)
        did=t["references"][0]["delivery"]["delivery_id"]
        finding=f"{did} is a traffic reference only."
        args={"finding":finding}
        t["tools"]=[{"name":"finish","arguments":args}]
        self.assertIn("Benchmark finding lost",evaluate(t))
        finalize(t["request"],t["evidence"],a,args)
        self.assertIn(finding,a["rationale"])
        self.assertNotIn("Benchmark finding lost",evaluate(t))

    def test_advice(self):
        result,t=self.get(36)
        t["review"]=["Historical performance is observational."]
        self.assertTrue(evaluate(t).startswith("PASS"))
        t["review"]=["Unable to verify inventory clearance."]
        self.assertTrue(evaluate(t).startswith("REVIEW"))
        self.assertTrue(conflicts("Allocate all $125 to ad_11.",result["allocations_json"]))
        self.assertFalse(conflicts("Historical cost was $9.51 for ad_11.",result["allocations_json"]))
        self.assertFalse(conflicts("Book $125 of the $160 to ad_09.",result["allocations_json"]))

import unittest
from optimizer import Offer, solve, passes, project, score
from main import run_case, requests


class Tests(unittest.TestCase):
    def test_overlapping_caps(self):
        choices = [Offer({k: 1}, v) for k,v in zip("abc", (3, 2.5, 2.5))]
        a, _ = solve(choices, 200, dict.fromkeys("abc", 100), [("ab",100), ("ac",100)])
        self.assertEqual(a, {"b":100, "c":100})

    def test_fixed(self):
        choices = [Offer({k:p}, n, True) for k,p,n in zip("abc",(60,50,50),(120,95,95))]
        a, _ = solve(choices, 100, dict.fromkeys("abc", 100))
        self.assertEqual(a, {"b":50, "c":50})

    def test_combined(self):
        rows = [Offer({"a":60},12,True,3,20),Offer({"b":60},8,True,1,20)]
        a, _ = solve(rows,120,{"a":60,"b":60},rate=("<=",10))
        self.assertEqual(sum(a.values()),120)
        self.assertEqual(solve(rows,60,{"a":60,"b":60},rate=("<=",10))[0], {"b":60})

    def test_metrics(self):
        self.assertEqual(project(3,0.3,0.1),1)
        self.assertEqual(score("net_value",15,100,20,3),155)
        self.assertIsNone(passes(None,"<=",10))
        self.assertTrue(passes(88,">=",88))

    def test_cutoff(self):
        row,trace = run_case(requests(True)[0])
        self.assertEqual(row["unallocated_budget_usd"],15)
        self.assertTrue(any(m["secondary"]["status"]=="pending" for m in row["decision_metrics_json"]))
        self.assertNotIn("FAIL",trace["verdict"])

    def test_gallery(self):
        _,trace = run_case(next(r for r in requests() if r["case_id"]=="case_303"))
        self.assertFalse(any(o["fixed"] for o in trace["offers"]))
        self.assertNotIn("FAIL",trace["verdict"])

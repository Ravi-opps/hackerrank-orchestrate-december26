import json
import unittest
from main import store, requests
from model_agent import run_model
from tools import CaseTools


class MockClient:
    model = "offline-test"

    def __call__(self, history, available):
        calls = []
        for tool in available:
            name = tool["name"]
            args = {}
            if name == "optimize":
                if len(available) > 1:
                    continue
                args = dict(blocked=[], exclusive=False, min_count=0, justification="")
            if name == "finish":
                plan = json.loads(history[-1]["output"])["plan"]
                args = dict(rationale="Offline test", sources=[plan["evidence_refs_json"][0]["source_id"]],review=[])
            calls.append(dict(type="function_call",name=name,call_id=name,arguments=json.dumps(args)))
        return dict(output=calls,usage=dict(input_tokens=1,output_tokens=1))


class AgentTests(unittest.TestCase):
    def test_loop(self):
        row, trace = run_model(requests(True)[0], store(), MockClient())
        self.assertEqual(len(trace["usage"]),3)
        self.assertEqual(row["unallocated_budget_usd"],15)
        self.assertNotIn("FAIL",trace["verdict"])

    def test_scope(self):
        tools = CaseTools(requests(True)[0],store())
        self.assertIn("error",tools.call("finish",{}))
        for name in ("read_brief","get_evidence","get_comparisons"):
            data = tools.call(name,{})
            self.assertNotIn("media_path",json.dumps(data))
        self.assertIn("error", tools.call("optimize",dict(blocked=["unknown"])))
        with self.assertRaises(ValueError):
            tools.call("execute_sql",{})

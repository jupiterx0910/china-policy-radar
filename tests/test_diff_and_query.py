import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import diff_policy as dp  # noqa: E402
import policy_parser as pp  # noqa: E402
import query_policy as qp  # noqa: E402


class TestDiffAndQuery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policies = pp.load_policies()
        cls.by_id = {p.id: p for p in cls.policies}

    def test_compare_equipment_loan_subsidy_v1_vs_v2(self):
        v1 = self.by_id["2024-06-25-equipment-renewal"]
        v2 = self.by_id["2026-01-21-equipment-renewal"]
        res = dp.compare_policies(v1, v2)
        self.assertTrue(res["clause_diff_available"])
        self.assertTrue(res["supersedes_match"])
        self.assertGreaterEqual(res["summary"]["modified"], 2)
        # 21家 -> 26家 numeric delta detected
        deltas = [p.get("numeric_delta") for p in res["pairs"] if p["kind"] == "modified"]
        self.assertTrue(any("21家" in d["removed"] and "26家" in d["added"] for d in deltas if d))

    def test_compare_refuses_pending_stub(self):
        structured = self.by_id["2025-08-26-ai-plus"]
        pending = next(p for p in self.policies if p.status == "pending")
        res = dp.compare_policies(structured, pending)
        self.assertFalse(res["clause_diff_available"])
        self.assertEqual(res["pairs"], [])
        self.assertIn("pending", res["unavailable_reason"])

    def test_generated_timelines_exist_and_have_zero_drift(self):
        code, msgs = dp.build_or_check_timelines(check_only=True, policies=self.policies)
        self.assertEqual(code, 0, f"Timeline drift detected: {msgs}")
        self.assertTrue((ROOT / "diffs" / "data-elements-timeline.md").exists())
        self.assertTrue((ROOT / "diffs" / "equipment-renewal-timeline.md").exists())
        # Preserve C-002 public correction in AI-plus-timeline.md
        ai_doc = (ROOT / "diffs" / "AI-plus-timeline.md").read_text(encoding="utf-8")
        self.assertIn("重要更正（2026-10-10）", ai_doc)

    def test_query_search_and_l3_tree(self):
        hits = qp.search_policies(self.policies, query="贴息", family="equipment-renewal", level="fiscal")
        hit_ids = {h["policy"].id for h in hits}
        self.assertIn("2024-06-25-equipment-renewal", hit_ids)
        self.assertIn("2026-01-21-equipment-renewal", hit_ids)

        tree = qp.build_tree(self.policies, "equipment-renewal")
        self.assertEqual(tree["anchor_id"], "2024-03-07-equipment-renewal")
        self.assertEqual(len(tree["roots"]), 1)
        self.assertGreaterEqual(len(tree["roots"][0]["children"]), 10)

    def test_query_cli_json_output(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "query_policy.py"), "数据集", "--status", "structured", "--json"],
            capture_output=True, text=True, check=True,
        )
        payload = json.loads(proc.stdout)
        self.assertGreaterEqual(payload["total"], 3)
        self.assertTrue(all(r["status"] == "structured" for r in payload["results"]))


if __name__ == "__main__":
    unittest.main()

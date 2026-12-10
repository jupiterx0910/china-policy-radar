import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import mcp_server as ms  # noqa: E402


class TestMCPServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ms.PolicyRadarMCPServer()

    def test_initialize_and_list_tools_and_resources(self):
        init = self.server.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init["result"]["serverInfo"]["name"], "china-policy-radar")

        tools = self.server.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertEqual(names, {
            "policy_search",
            "policy_get",
            "policy_lineage_tree",
            "policy_compare_clauses",
            "policy_funding_channels",
        })

        res_list = self.server.handle_rpc({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})["result"]["resources"]
        self.assertEqual(len(res_list), 3)
        read_res = self.server.handle_rpc({
            "jsonrpc": "2.0", "id": 4, "method": "resources/read",
            "params": {"uri": "policy://radar/agents-guide"},
        })
        self.assertIn("可信度分级", read_res["result"]["contents"][0]["text"])

    def test_local_l3_search_and_funding_channels(self):
        resp = self.server.handle_rpc({
            "jsonrpc": "2.0", "id": 10, "method": "tools/call",
            "params": {"name": "policy_search", "arguments": {"query": "模型券", "region": "上海"}},
        })
        self.assertFalse(resp["result"]["isError"])
        data = json.loads(resp["result"]["content"][0]["text"])
        self.assertGreaterEqual(data["total_matched"], 1)
        self.assertEqual(data["results"][0]["id"], "2026-04-30-shanghai-moshu-subsidy")
        self.assertEqual(data["results"][0]["level"], "local")

        f_resp = self.server.handle_rpc({
            "jsonrpc": "2.0", "id": 11, "method": "tools/call",
            "params": {"name": "policy_funding_channels", "arguments": {"keyword": "贴息", "region": "上海"}},
        })
        fdata = json.loads(f_resp["result"]["content"][0]["text"])
        ids = {p["id"] for p in fdata["funding_policies"]}
        self.assertIn("2025-01-27-shanghai-equipment-renewal", ids)

    def test_policy_get_separates_verbatim_from_analysis(self):
        resp = self.server.handle_rpc({
            "jsonrpc": "2.0", "id": 12, "method": "tools/call",
            "params": {"name": "policy_get", "arguments": {"id": "2025-01-27-shanghai-equipment-renewal"}},
        })
        payload = json.loads(resp["result"]["content"][0]["text"])
        self.assertEqual(payload["region"], "上海")
        self.assertGreaterEqual(len(payload["verbatim_clauses"]), 4)
        self.assertGreaterEqual(len(payload["analysis_non_official"]), 4)
        for c in payload["verbatim_clauses"]:
            self.assertNotIn("分析（非原文）", c["verbatim_excerpt"])

    def test_stdio_transport_both_framings(self):
        # 1) Newline-delimited JSON-RPC
        req_line = json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping"}) + "\n"
        p1 = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "mcp_server.py")],
            input=req_line.encode("utf-8"),
            capture_output=True, check=True,
        )
        r1 = json.loads(p1.stdout.decode("utf-8").strip())
        self.assertEqual(r1["id"], 99)

        # 2) Content-Length header framing
        body = json.dumps({"jsonrpc": "2.0", "id": 100, "method": "tools/list"}).encode("utf-8")
        framed = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
        p2 = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "mcp_server.py")],
            input=framed,
            capture_output=True, check=True,
        )
        out = p2.stdout.decode("utf-8")
        self.assertTrue(out.startswith("Content-Length:"))
        json_part = out.split("\r\n\r\n", 1)[1]
        r2 = json.loads(json_part)
        self.assertEqual(r2["id"], 100)
        self.assertEqual(len(r2["result"]["tools"]), 5)


if __name__ == "__main__":
    unittest.main()

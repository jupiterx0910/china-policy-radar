import json
import shutil
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_index as bi  # noqa: E402


class TestBuildIndexAndWeb(unittest.TestCase):
    def test_index_radar_data_and_feed_zero_drift(self):
        self.assertEqual(bi.check(), 0)

    def test_index_json_backward_and_v2_fields(self):
        idx = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(idx["repo"], "china-policy-radar")
        self.assertFalse(idx["official"])
        self.assertEqual(idx["schema_version"], "2.0")
        self.assertEqual(idx["count"], len(idx["entries"]))
        self.assertIn("count_by_status", idx)
        self.assertIn("count_by_level", idx)
        self.assertIn("count_by_family", idx)
        for e in idx["entries"]:
            self.assertNotIn("\\", e["title"], f"Escaped backslash leaked into title: {e['title']}")
            self.assertTrue(e["sources"], f"Missing primary source in {e['id']}")

    def test_atom_feed_valid_xml(self):
        root = ET.parse(ROOT / "feed.xml").getroot()
        ns = {"a": "http://www.w3.org/2005/Atom"}
        entries = root.findall("a:entry", ns)
        self.assertGreater(len(entries), 10)
        first_title = entries[0].find("a:title", ns)
        self.assertIsNotNone(first_title)
        self.assertTrue(first_title.text)

    def test_web_dashboard_assets_and_js_syntax(self):
        for rel in ["docs/index.html", "docs/styles.css", "docs/app.js", "docs/data/radar-data.json"]:
            self.assertTrue((ROOT / rel).exists(), f"Missing web asset: {rel}")

        radar = json.loads((ROOT / "docs" / "data" / "radar-data.json").read_text(encoding="utf-8"))
        by_id = {e["id"]: e for e in radar["entries"]}
        self.assertEqual(len(radar["families"]), 3)
        self.assertGreaterEqual(len(radar["preset_comparisons"]), 4)
        for pr in radar["preset_comparisons"]:
            self.assertEqual(by_id[pr["left"]]["status"], "structured")
            self.assertEqual(by_id[pr["right"]]["status"], "structured")

        node = shutil.which("node")
        if node:
            subprocess.run([node, "--check", str(ROOT / "docs" / "app.js")], check=True)


if __name__ == "__main__":
    unittest.main()

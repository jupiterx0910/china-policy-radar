import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import validate_data as vd  # noqa: E402


class TestValidateData(unittest.TestCase):
    def test_repository_data_passes_with_zero_errors(self):
        issues, stats = vd.validate_all()
        errors = [i for i in issues if i.severity == "error"]
        self.assertEqual(errors, [], f"Repo data has validation errors: {errors}")
        self.assertGreaterEqual(stats["total"], 90)
        self.assertGreaterEqual(stats["by_status"].get("structured", 0), 20)
        self.assertEqual(set(stats["by_family"].keys()), {"ai-plus", "data-elements", "equipment-renewal"})

    def _setup_sandbox(self, tmp: str) -> tuple[Path, Path]:
        base = Path(tmp)
        data_dir = base / "data" / "2026"
        schema_dir = base / "schema"
        data_dir.mkdir(parents=True)
        schema_dir.mkdir(parents=True)
        (schema_dir / "policy.schema.json").write_text("{}", encoding="utf-8")
        (schema_dir / "families.json").write_text(
            json.dumps({"families": [{"id": "ai-plus", "anchor_id": None, "key_chain": []}]}),
            encoding="utf-8",
        )
        return base, data_dir

    def test_detects_missing_primary_source_and_clause_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            base, data_dir = self._setup_sandbox(tmp)
            # secondary only + structured without clauses
            (data_dir / "2026-01-02-bad-entry.md").write_text(
                "---\n"
                "id: 2026-01-02-bad-entry\n"
                "title: 缺少一手源且无条款\n"
                "issuer: [某部]\n"
                "date: 2026-01-02\n"
                "sources:\n"
                "  - publisher: 某媒体\n"
                "    url: https://example.com/news\n"
                "    type: secondary\n"
                "status: structured\n"
                "---\n\n# 标题\n",
                encoding="utf-8",
            )
            issues, _ = vd.validate_all(data_dir=base / "data", schema_dir=base / "schema", root=base)
            codes = {i.code for i in issues if i.severity == "error"}
            self.assertIn("NO_PRIMARY_SOURCE", codes)
            self.assertIn("STRUCTURED_NO_CLAUSES", codes)

    def test_detects_parent_cycle_and_missing_explicit_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            base, data_dir = self._setup_sandbox(tmp)
            for pid, parent in [("2026-01-01-a", "2026-01-02-b"), ("2026-01-02-b", "2026-01-01-a")]:
                (data_dir / f"{pid}.md").write_text(
                    f"---\n"
                    f"id: {pid}\n"
                    f"title: 节点 {pid}\n"
                    f"issuer: [某部]\n"
                    f"date: {pid[:10]}\n"
                    f"sources:\n"
                    f"  - publisher: 官网\n"
                    f"    url: https://www.gov.cn/{pid}.htm\n"
                    f"    type: primary\n"
                    f"status: pending\n"
                    f"policy_family: ai-plus\n"
                    f"level: local\n"
                    f"parent_id: {parent}\n"
                    f"parent_basis: explicit\n"
                    f"---\n\n# stub\n",
                    encoding="utf-8",
                )
            issues, _ = vd.validate_all(data_dir=base / "data", schema_dir=base / "schema", root=base)
            codes = {i.code for i in issues if i.severity == "error"}
            self.assertIn("PARENT_CYCLE", codes)
            self.assertIn("MISSING_PARENT_EVIDENCE", codes)
            self.assertIn("LOCAL_NO_REGION", codes)


if __name__ == "__main__":
    unittest.main()

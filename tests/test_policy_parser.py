import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import policy_parser as pp  # noqa: E402


class TestPolicyParser(unittest.TestCase):
    def test_escaped_and_embedded_quotes_in_title(self):
        md1 = (
            '---\n'
            'id: 2025-08-26-ai-plus\n'
            'title: "国务院关于深入实施\\"人工智能+\\"行动的意见"\n'
            'issuer: ["国务院"]\n'
            'date: 2025-08-26\n'
            'doc_number: null\n'
            'sources:\n'
            '  - publisher: 中国政府网\n'
            '    url: https://www.gov.cn/a.htm\n'
            '    type: primary\n'
            '---\n'
        )
        p1 = pp.parse_policy_text(md1)
        self.assertEqual(p1.title, '国务院关于深入实施"人工智能+"行动的意见')
        self.assertNotIn("\\", p1.title)

        md2 = (
            '---\n'
            'id: 2025-12-25-ai-plus-manufacturing\n'
            'title: "人工智能+制造"专项行动实施意见\n'
            'issuer: [工业和信息化部, "国家发展改革委, 数据局"]\n'
            'date: 2025-12-25\n'
            '---\n'
        )
        p2 = pp.parse_policy_text(md2)
        self.assertEqual(p2.title, '"人工智能+制造"专项行动实施意见')
        self.assertEqual(p2.issuer, ["工业和信息化部", "国家发展改革委, 数据局"])

    def test_chinese_numerals_and_clause_keys(self):
        self.assertEqual(pp.cn_to_int("十三"), 13)
        self.assertEqual(pp.cn_to_int("二十一"), 21)
        self.assertEqual(pp.cn_to_int("一百零五"), 105)
        self.assertEqual(pp.clause_key("（十三）"), "item:13")
        self.assertEqual(pp.clause_key("二（一）"), "part:2/item:1")
        self.assertEqual(pp.clause_key("第十四条"), "article:14")
        self.assertEqual(pp.clause_key("九、"), "part:9")

    def test_clause_and_analysis_separation(self):
        md = (
            "---\n"
            "id: 2026-01-01-sample\n"
            "title: 测试政策\n"
            "issuer: [国务院]\n"
            "date: 2026-01-01\n"
            "sources:\n"
            "  - publisher: 中国政府网\n"
            "    url: https://www.gov.cn/test.htm\n"
            "    type: primary\n"
            "status: structured\n"
            "---\n\n"
            "# 测试政策\n\n"
            "## 重点条款原文摘录\n\n"
            "> 以下引用块逐字取自官方原文，未作改写。\n\n"
            "### 二（一）构建智能审评体系 ★\n"
            "> 推动申报资料电子提交标准化、结构化。\n\n"
            "**要点（分析，非原文）**：人机协同定调，AI 仅作辅助。\n\n"
            "### （六）提升部署效率\n"
            "> 助力形成工业应用模型体系。\n\n"
            "> **分析（非原文）**：重心转向边缘侧工程化。\n\n"
            "## 量化目标（原文）\n"
            "| 时点 | 原文表述 |\n"
            "|---|---|\n"
            "| 到2028年 | 融合赋能水平显著提升。 |\n"
        )
        pol = pp.parse_policy_text(md)
        self.assertEqual(len(pol.clauses), 2)
        self.assertEqual(pol.clauses[0].no, "二（一）")
        self.assertEqual(pol.clauses[0].key, "part:2/item:1")
        self.assertTrue(pol.clauses[0].starred)
        self.assertEqual(pol.clauses[0].excerpt, "推动申报资料电子提交标准化、结构化。")
        self.assertIn("人机协同定调", pol.clauses[0].relevance)
        self.assertNotIn("分析", pol.clauses[0].excerpt)
        self.assertNotIn("重心转向", pol.clauses[1].excerpt)
        self.assertIn("重心转向", pol.clauses[1].relevance)
        self.assertEqual(pol.targets, [{"when": "到2028年", "text": "融合赋能水平显著提升。"}])

    def test_set_front_matter_fields_preserves_sources(self):
        orig = (
            "---\n"
            "id: 2026-01-01-sample\n"
            "title: 测试\n"
            "sources:\n"
            "  - publisher: 中国政府网\n"
            "    url: https://www.gov.cn/x.htm\n"
            "    type: primary\n"
            "status: pending\n"
            "---\n\n正文\n"
        )
        updated = pp.set_front_matter_fields(orig, {
            "status": "structured",
            "policy_family": "ai-plus",
            "parent_id": None,
        })
        pol = pp.parse_policy_text(updated)
        self.assertEqual(pol.status, "structured")
        self.assertEqual(pol.policy_family, "ai-plus")
        self.assertIsNone(pol.parent_id)
        self.assertEqual(pol.primary_url(), "https://www.gov.cn/x.htm")


if __name__ == "__main__":
    unittest.main()

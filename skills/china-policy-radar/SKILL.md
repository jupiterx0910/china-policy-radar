---
name: china-policy-radar
description: Query verbatim Chinese central, ministerial, fiscal, and regional (Beijing/Shanghai/Guangdong) policy clauses, L2 cross-version diffs, L3 implementation trees, and actionable funding/subsidy channels (loan interest subsidies, 算力券/模型券/语料券, special treasury bonds) with primary gov.cn citations and strict anti-hallucination guards.
---
# China Policy Radar Skill (v2.1)

Use this skill whenever answering questions about Chinese industrial/tech/AI/data/equipment-renewal policies, comparing policy versions, tracing central-to-local implementation (`中央 → 部委 → 财政口径 → 地方`), or checking eligibility and subsidy parameters for funding channels.

## 1. Non-Negotiable Credibility Rules (`AGENTS.md`)

1. **Three-Tier Content Separation**:
   - **Verbatim Excerpts (`verbatim_clauses` / `> 原文`)**: High trust. May be quoted as official policy wording; ALWAYS include the document title, issuer, date, `doc_number`, and `primary_url`.
   - **Analysis (`analysis_non_official` / `分析（非原文）` / `parent_basis: inferred`)**: Research judgment ONLY. **NEVER** present analysis notes as official government wording.
   - **Unacquired / `status: pending` Stubs**: Entries with `status: pending` contain verified metadata and official primary URLs only (clauses not yet transcribed). Cite their metadata/link only; **NEVER** guess or paraphrase their clause text.
2. **Mandatory Disclaimers**:
   - Always remind the user that this repository is an **unofficial**, **non-exhaustive** open-source dataset ("查不到不等于政策不存在") and does **not** constitute investment, legal, or formal grant-application advice.

## 2. Option A — Mount as Zero-Dependency MCP Server (Recommended)

Add to `mcp_config.json` / `claude_desktop_config.json` / `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "china-policy-radar": {
      "command": "python3",
      "args": ["/path/to/china-policy-radar/scripts/mcp_server.py"]
    }
  }
}
```

Available MCP tools:
- `policy_funding_channels(keyword?, region?)`: Fastest entry point for "真给钱" channels (贴息, 算力券, 模型券, 语料券, 数据券, 超长期特别国债, 揭榜挂帅).
- `policy_search(query?, family?, level?, region?, status?)`: Full-text search across titles, `doc_number`, tags, and verbatim clauses (`family`: `ai-plus` | `data-elements` | `equipment-renewal`; `level`: `central` | `ministerial` | `fiscal` | `local`).
- `policy_get(id)`: Full structured card + ready-to-paste `standard_citation`.
- `policy_lineage_tree(target)`: L3 four-tier implementation tree & `T0+30/90/180d` rollout velocity.
- `policy_compare_clauses(left_id, right_id)`: Clause-level alignment & numeric delta extraction across two `structured` policies.

## 3. Option B — Direct CLI Invocation

When running inside a shell workspace without MCP mounted:

```bash
# Search funding / subsidy clauses (optionally filter by region: 上海 / 北京 / 广东)
python3 scripts/query_policy.py 模型券 --region 上海 --json
python3 scripts/query_policy.py 贴息 --status structured

# Inspect L3 central -> ministerial -> fiscal -> local tree
python3 scripts/query_policy.py --tree equipment-renewal

# Compare two policy versions at clause level
python3 scripts/diff_policy.py --compare 2024-06-25-equipment-renewal 2026-01-21-equipment-renewal

# Print standard AGENTS.md citation
python3 scripts/query_policy.py --cite 2025-01-27-shanghai-equipment-renewal
```

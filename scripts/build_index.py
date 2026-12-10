#!/usr/bin/env python3
"""
从 data/**/*.md 与 schema/families.json 构建三份机器/前端产物（v2）：
  1. index.json               — 面向 AI Agent 与外部脚本的轻量级总索引（向后兼容 v1）
  2. docs/data/radar-data.json — 面向 docs/ 交互式 Web 看板的全量数据（含条款、L2 时间轴、L3 落地树、预设对比对）
  3. feed.xml                 — Atom 1.0 订阅源（最新政策与结构化条目更新）

用法:
    python3 scripts/build_index.py           # 重建全部三份产物
    python3 scripts/build_index.py --check   # 校验三份产物与 data/ 零漂移（CI 闸门）
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_policy as dp  # noqa: E402
import policy_parser as pp  # noqa: E402
import query_policy as qp  # noqa: E402

ROOT = pp.ROOT
DATA = pp.DATA
OUT_INDEX = ROOT / "index.json"
OUT_RADAR = ROOT / "docs" / "data" / "radar-data.json"
OUT_FEED = ROOT / "feed.xml"

REPO_URL = "https://github.com/Focus688/china-policy-radar"
FEED_SELF_URL = "https://raw.githubusercontent.com/Focus688/china-policy-radar/master/feed.xml"

# 面向 Web 看板「条款对比器」的一键预设版本对（全部为 structured 条目）
PRESET_COMPARISONS = [
    {
        "id": "equip-loan-v1-vs-v2",
        "label": "设备更新贷款财政贴息 1.0 → 2.0（财金54号 vs 财金2号）",
        "family": "equipment-renewal",
        "left": "2024-06-25-equipment-renewal",
        "right": "2026-01-21-equipment-renewal",
        "highlight": "贴息比例 1%→1.5%、纳入科技创新类贷款、经办银行 21 家→26 家",
    },
    {
        "id": "ai-anchor-vs-manufacturing",
        "label": "「人工智能+」国务院总纲 → 八部门「AI+制造」专项",
        "family": "ai-plus",
        "left": "2025-08-26-ai-plus",
        "right": "2025-12-25-ai-plus-manufacturing",
        "highlight": "总纲工业五环节要求如何在制造业拆解为 1000 个工业智能体与中试基地",
    },
    {
        "id": "ai-manufacturing-vs-software",
        "label": "工信部「AI+制造」vs「AI+软件」两份专项行动横向对比",
        "family": "ai-plus",
        "left": "2025-12-25-ai-plus-manufacturing",
        "right": "2026-09-11-ai-plus-software",
        "highlight": "同部委先后两份行业专项：从工业大模型/中试基地转向智能体应用商店与技能包（Skills）",
    },
    {
        "id": "data-industry-vs-circulation",
        "label": "数据产业指导意见（2024.12）→ 数据流通服务机构意见（2026.02）",
        "family": "data-elements",
        "left": "2024-12-30-data-industry",
        "right": "2026-02-09-data-elements",
        "highlight": "第三方数据服务企业升格为独立文件，并新增面向 AI 的高质量数据集流通专条",
    },
    {
        "id": "equip-national-vs-shanghai-stack",
        "label": "国家贴息 2.0（财金2号）→ 上海地方三层贴息叠加（沪发改环资21号）",
        "family": "equipment-renewal",
        "left": "2026-01-21-equipment-renewal",
        "right": "2025-01-27-shanghai-equipment-renewal",
        "highlight": "中央 1.5% 贴息在上海如何叠加特别国债额外贴息与市级技改贴息（封顶实际利率）+ 1000 万门槛",
    },
    {
        "id": "ai-voucher-miit-vs-shanghai",
        "label": "八部门「AI+制造」算力券号召 → 上海 2026「模塑申城」三券申报细则",
        "family": "ai-plus",
        "left": "2025-12-25-ai-plus-manufacturing",
        "right": "2026-04-30-shanghai-moshu-subsidy",
        "highlight": "部委“鼓励地方给予算力券模型券”如何落地为每季度首月申报、严卡非关联方与纳入 OPC 创业",
    },
    {
        "id": "ai-ethics-vs-anthropomorphic",
        "label": "AI 科技伦理审查办法 vs 拟人化互动服务管理暂行办法",
        "family": "ai-plus",
        "left": "2026-04-03-ai-plus-2",
        "right": "2026-04-10-ai-plus",
        "highlight": "同月出台的两份 AI 治理规章：伦理复核清单 vs 未成年人保护与百万用户安全评估门槛",
    },
]

# 向后兼容导出（供旧调用方使用）
parse_front_matter = pp.parse_front_matter


def _sorted_policies(data_dir: Path = DATA, root: Path = ROOT) -> list[pp.Policy]:
    pols = pp.load_policies(data_dir=data_dir, root=root, require_title=True)
    pols.sort(key=lambda p: (p.date or "", p.id), reverse=True)
    return pols


def build_doc(data_dir: Path = DATA, root: Path = ROOT) -> dict[str, Any]:
    """构建 index.json 文档结构（保持 v1 字段兼容并扩展 L2/L3 摘要字段）。"""
    pols = _sorted_policies(data_dir, root)
    fams = pp.load_families(root / "schema" / "families.json")
    entries = []
    by_status: dict[str, int] = {}
    by_level: dict[str, int] = {}
    by_family: dict[str, int] = {}
    by_region: dict[str, int] = {}

    for p in pols:
        srcs = [
            {"publisher": s.get("publisher"), "url": s["url"], "type": s.get("type") or "primary"}
            for s in p.sources if s.get("url")
        ]
        entries.append({
            "id": p.id,
            "title": p.title,
            "issuer": p.issuer,
            "date": p.date,
            "doc_number": p.doc_number,
            "status": p.status,
            "level": p.level,
            "region": p.region,
            "policy_family": p.policy_family,
            "family_role": p.family_role,
            "parent_id": p.parent_id,
            "parent_basis": p.parent_basis,
            "supersedes": p.supersedes,
            "clauses_count": len(p.clauses),
            "tags": p.tags,
            "path": p.path,
            "sources": srcs,
        })
        by_status[p.status] = by_status.get(p.status, 0) + 1
        if p.level:
            by_level[p.level] = by_level.get(p.level, 0) + 1
        if p.policy_family:
            by_family[p.policy_family] = by_family.get(p.policy_family, 0) + 1
        if p.region:
            by_region[p.region] = by_region.get(p.region, 0) + 1

    return {
        "repo": "china-policy-radar",
        "schema_version": "2.0",
        "official": False,
        "generated": date.today().isoformat(),
        "count": len(entries),
        "count_by_status": by_status,
        "count_by_level": by_level,
        "count_by_family": by_family,
        "count_by_region": by_region,
        "clauses_count": sum(e["clauses_count"] for e in entries),
        "families": [
            {
                "id": f["id"],
                "name": f["name"],
                "anchor_id": f.get("anchor_id"),
                "timeline_doc": f.get("timeline_doc"),
                "member_count": by_family.get(f["id"], 0),
            }
            for f in fams
        ],
        "usage_note": (
            "本索引为机器可读入口（v2 含 L2 主题族与 L3 上下位落地层级）。引用时必须保留 sources 中的官方链接。"
            "status=pending 的条目仅有元数据与一手链接，条款未补录，不得据其内容作任何条款性表述；"
            "status=structured 的条目含条款摘录。parent_basis=inferred 表示按主题与时序归类（分析，非原文）。"
            "条目正文中以「分析（非原文）」开头的段落属判断而非政策原文，不得作为官方口径引用。详见 AGENTS.md。"
        ),
        "entries": entries,
    }


def build_radar_data(data_dir: Path = DATA, root: Path = ROOT) -> dict[str, Any]:
    """构建 docs/data/radar-data.json（供静态 Web 看板零后端加载）。"""
    pols = _sorted_policies(data_dir, root)
    by_id = {p.id: p for p in pols}
    fams = pp.load_families(root / "schema" / "families.json")

    children_map: dict[str, list[str]] = {}
    for p in reversed(pols):  # 时间正序挂接子节点
        if p.parent_id:
            children_map.setdefault(p.parent_id, []).append(p.id)

    by_status: dict[str, int] = {}
    by_level: dict[str, int] = {}
    by_family: dict[str, int] = {}
    by_region: dict[str, int] = {}
    all_tags: dict[str, int] = {}

    full_entries = []
    for p in pols:
        by_status[p.status] = by_status.get(p.status, 0) + 1
        if p.level:
            by_level[p.level] = by_level.get(p.level, 0) + 1
        if p.policy_family:
            by_family[p.policy_family] = by_family.get(p.policy_family, 0) + 1
        if p.region:
            by_region[p.region] = by_region.get(p.region, 0) + 1
        for tg in p.tags:
            all_tags[tg] = all_tags.get(tg, 0) + 1

        srcs = [
            {"publisher": s.get("publisher"), "url": s["url"], "type": s.get("type") or "primary"}
            for s in p.sources if s.get("url")
        ]
        base_lbl = pp.LEVELS.get(p.level or "", {}).get("label", p.level or "未分级")
        lvl_lbl = f"{base_lbl}·{p.region}" if p.region else base_lbl
        full_entries.append({
            "id": p.id,
            "title": p.title,
            "issuer": p.issuer,
            "date": p.date,
            "doc_number": p.doc_number,
            "status": p.status,
            "level": p.level,
            "level_label": lvl_lbl,
            "region": p.region,
            "policy_family": p.policy_family,
            "family_role": p.family_role,
            "parent_id": p.parent_id,
            "parent_basis": p.parent_basis,
            "parent_evidence": p.parent_evidence,
            "children_ids": children_map.get(p.id, []),
            "supersedes": p.supersedes,
            "diff_notes": p.diff_notes,
            "structure": p.structure,
            "tags": p.tags,
            "path": p.path,
            "primary_url": p.primary_url(),
            "sources": srcs,
            "citation": p.citation(),
            "clauses": [c.to_dict() for c in p.clauses],
            "targets": p.targets,
        })

    enriched_families = []
    for f in fams:
        fid = f["id"]
        members = sorted([p for p in pols if p.policy_family == fid], key=lambda x: (x.date or "", x.id))
        anchor = by_id.get(f.get("anchor_id") or "")
        tree = qp.build_tree(pols, fid) if members else {"roots": [], "rollout_windows": {}}
        lvl_dist: dict[str, int] = {}
        for m in members:
            lvl_dist[m.level or "ministerial"] = lvl_dist.get(m.level or "ministerial", 0) + 1
        enriched_families.append({
            **f,
            "member_count": len(members),
            "structured_count": sum(1 for m in members if m.status == "structured"),
            "level_counts": lvl_dist,
            "rollout_windows": dp.compute_rollout_windows(anchor, members),
            "tree_roots": tree["roots"],
            "member_ids": [m.id for m in members],
        })

    valid_presets = [
        pr for pr in PRESET_COMPARISONS
        if pr["left"] in by_id and pr["right"] in by_id
    ]

    top_tags = [k for k, _ in sorted(all_tags.items(), key=lambda kv: (-kv[1], kv[0]))]

    return {
        "repo": "china-policy-radar",
        "repo_url": REPO_URL,
        "schema_version": "2.0",
        "official": False,
        "generated": date.today().isoformat(),
        "stats": {
            "count": len(full_entries),
            "count_by_status": by_status,
            "count_by_level": by_level,
            "count_by_family": by_family,
            "count_by_region": by_region,
            "clauses_count": sum(len(e["clauses"]) for e in full_entries),
            "parent_links_count": sum(1 for e in full_entries if e["parent_id"]),
        },
        "levels": pp.LEVELS,
        "roles": pp.FAMILY_ROLES,
        "tags": top_tags,
        "disclaimers": [
            "非官方项目：本仓库与任何政府机关无关，所有数据取自 gov.cn 及部委官网公开页面。",
            "三类内容分级：原文条款（高可信，可逐字核对）｜ 分析（非原文，属研究判断，不得作官方口径引用）｜ 未获取口径（绝不脑补）。",
            "status=pending 的条目仅含元数据与一手链接，条款未补录，不得作任何条款性表述。",
            "收录不完整：当前为关键词扫描 + 人工核验，查不到不等于不存在；不可用作投资建议、法律意见或申报依据。",
        ],
        "families": enriched_families,
        "preset_comparisons": valid_presets,
        "entries": full_entries,
    }


def build_feed_xml(data_dir: Path = DATA, root: Path = ROOT, max_items: int = 35) -> str:
    """构建确定性的 Atom 1.0 订阅源（updated 取最新条目日期，保证无数据变更时零漂移）。"""
    pols = _sorted_policies(data_dir, root)
    latest_date = (pols[0].date if pols and pols[0].date else "2026-01-01")
    feed_updated = f"{latest_date}T00:00:00Z"

    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="zh-CN">',
        '  <title>中国政策雷达 · China Policy Radar</title>',
        '  <subtitle>条款级中国政策结构化追踪（一手来源 · L2 跨版本演进 · L3 落地链条 · 非官方开源项目）</subtitle>',
        f'  <id>{REPO_URL}</id>',
        f'  <link rel="alternate" type="text/html" href="{REPO_URL}"/>',
        f'  <link rel="self" type="application/atom+xml" href="{FEED_SELF_URL}"/>',
        f'  <updated>{feed_updated}</updated>',
        '  <author><name>China Policy Radar (Unofficial Open-Source Project)</name></author>',
    ]

    for p in pols[:max_items]:
        url = p.primary_url() or f"{REPO_URL}/blob/master/{p.path}"
        updated = f"{p.date or latest_date}T00:00:00Z"
        lvl = pp.LEVELS.get(p.level or "", {}).get("label", p.level or "未分级")
        issuer_str = "、".join(p.issuer) if p.issuer else "见官方原文"
        dn_str = f"（{p.doc_number}）" if p.doc_number else ""
        if p.status == "structured" and p.clauses:
            first_c = p.clauses[0]
            summary = (
                f"[{lvl}|已结构化 {len(p.clauses)} 条条款] 发文：{issuer_str}{dn_str}。"
                f"摘录示例（原文）：“{first_c.no}{first_c.heading}：{first_c.excerpt[:140]}”"
            )
        else:
            summary = (
                f"[{lvl}|status:pending 仅元数据] 发文：{issuer_str}{dn_str}。"
                "条款尚未补录，请访问官方一手链接查阅原文。"
            )
        lines += [
            '  <entry>',
            f'    <id>urn:china-policy-radar:{xml_escape(p.id)}</id>',
            f'    <title>{xml_escape(p.title)}</title>',
            f'    <link rel="alternate" href="{xml_escape(url)}"/>',
            f'    <updated>{updated}</updated>',
        ]
        for tg in p.tags:
            lines.append(f'    <category term="{xml_escape(tg)}"/>')
        if p.policy_family:
            lines.append(f'    <category term="family:{xml_escape(p.policy_family)}"/>')
        lines += [
            f'    <summary type="text">{xml_escape(summary)}</summary>',
            '  </entry>',
        ]

    lines.append('</feed>')
    return "\n".join(lines) + "\n"


def _strip_generated(d: dict[str, Any]) -> dict[str, Any]:
    copy = dict(d)
    copy.pop("generated", None)
    return copy


def check(
    data_dir: Path = DATA,
    root: Path = ROOT,
    out_index: Path = OUT_INDEX,
    out_radar: Path = OUT_RADAR,
    out_feed: Path = OUT_FEED,
) -> int:
    """漂移闸门：比对 index.json、docs/data/radar-data.json、feed.xml 与 data/ 是否一致。"""
    drift = False

    # 1. index.json
    fresh_idx = build_doc(data_dir, root)
    if not out_index.exists():
        print(f"CHECK FAILED: {out_index} 不存在，请先运行 build_index.py", file=sys.stderr)
        drift = True
    else:
        try:
            cur_idx = json.loads(out_index.read_text(encoding="utf-8"))
            if _strip_generated(cur_idx) != _strip_generated(fresh_idx):
                print("DRIFT: index.json 与 data/ 不一致", file=sys.stderr)
                drift = True
        except json.JSONDecodeError as e:
            print(f"CHECK FAILED: index.json 非合法 JSON: {e}", file=sys.stderr)
            drift = True

    # 2. docs/data/radar-data.json
    fresh_radar = build_radar_data(data_dir, root)
    if not out_radar.exists():
        print(f"CHECK FAILED: {out_radar} 不存在，请先运行 build_index.py", file=sys.stderr)
        drift = True
    else:
        try:
            cur_radar = json.loads(out_radar.read_text(encoding="utf-8"))
            if _strip_generated(cur_radar) != _strip_generated(fresh_radar):
                print("DRIFT: docs/data/radar-data.json 与 data/ 不一致", file=sys.stderr)
                drift = True
        except json.JSONDecodeError as e:
            print(f"CHECK FAILED: docs/data/radar-data.json 非合法 JSON: {e}", file=sys.stderr)
            drift = True

    # 3. feed.xml
    fresh_feed = build_feed_xml(data_dir, root)
    if not out_feed.exists():
        print(f"CHECK FAILED: {out_feed} 不存在，请先运行 build_index.py", file=sys.stderr)
        drift = True
    else:
        cur_feed = out_feed.read_text(encoding="utf-8")
        if cur_feed != fresh_feed:
            print("DRIFT: feed.xml 与 data/ 不一致", file=sys.stderr)
            drift = True

    if drift:
        print("CHECK FAILED: 索引产物存在漂移，请运行 python3 scripts/build_index.py 后一并提交", file=sys.stderr)
        return 1

    print(
        f"CHECK OK: index.json + docs/data/radar-data.json + feed.xml 与 data/ 完全一致"
        f"（{fresh_idx['count']} entries, {fresh_idx['clauses_count']} clauses）"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="只校验三份产物是否与 data/ 漂移，不写文件")
    args = ap.parse_args()

    if args.check:
        return check()

    doc = build_doc()
    OUT_INDEX.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    radar = build_radar_data()
    OUT_RADAR.parent.mkdir(parents=True, exist_ok=True)
    OUT_RADAR.write_text(json.dumps(radar, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    feed = build_feed_xml()
    OUT_FEED.write_text(feed, encoding="utf-8")

    print(f"index.json:               {doc['count']} entries -> {OUT_INDEX}")
    print(f"docs/data/radar-data.json: {radar['stats']['clauses_count']} clauses, {len(radar['families'])} families -> {OUT_RADAR}")
    print(f"feed.xml:                 Atom 1.0 feed ({len(feed)} bytes) -> {OUT_FEED}")
    print(f"  status 分布: {doc['count_by_status']} | level 分布: {doc['count_by_level']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
china-policy-radar 命令行检索与 L3 落地链查询工具（v2）。

支持关键词检索（标题 / 文号 / 发文机关 / 标签 / 已结构化条款原文）、
按主题族（L2）/ 层级（L3）/ 状态 / 时间窗口过滤、单条详情与标准引用格式输出、
以及 L3 上下位落地树可视化。

遵守 AGENTS.md 铁律：
  - status=pending 条目明确提示「仅含元数据与一手链接，条款未补录」
  - 条款展示时将「原文摘录」与「分析（非原文）」物理隔离

用法示例:
    python3 scripts/query_policy.py 贴息
    python3 scripts/query_policy.py 数据集 --status structured
    python3 scripts/query_policy.py --family equipment-renewal --level fiscal
    python3 scripts/query_policy.py --id 2026-01-21-equipment-renewal
    python3 scripts/query_policy.py --cite 2025-12-25-ai-plus-manufacturing
    python3 scripts/query_policy.py --tree equipment-renewal
    python3 scripts/query_policy.py --stats --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diff_policy as dp  # noqa: E402
import policy_parser as pp  # noqa: E402


def search_policies(
    policies: list[pp.Policy],
    query: str | None = None,
    family: str | None = None,
    level: str | None = None,
    region: str | None = None,
    status: str | None = None,
    tag: str | None = None,
    issuer: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[dict[str, Any]]:
    q = (query or "").strip().lower()
    terms = [t for t in q.split() if t]
    results: list[dict[str, Any]] = []

    for p in policies:
        if family and p.policy_family != family:
            continue
        if level and p.level != level:
            continue
        if region:
            r_low = region.lower()
            p_reg = (p.region or "全国").lower()
            if r_low not in p_reg and r_low not in p.title.lower():
                continue
        if status and p.status != status:
            continue
        if tag and not any(tag.lower() in t.lower() for t in p.tags):
            continue
        if issuer and not any(issuer.lower() in i.lower() for i in p.issuer):
            continue
        if since and (p.date or "") < since:
            continue
        if until and (p.date or "") > until:
            continue

        matched_clauses: list[dict[str, str]] = []
        score = 0
        if terms:
            meta_blob = " ".join([
                p.id, p.title, p.doc_number or "", " ".join(p.issuer), " ".join(p.tags),
                p.policy_family or "", p.region or "",
            ]).lower()
            clause_blobs = [f"{c.no} {c.heading} {c.excerpt}".lower() for c in p.clauses]
            target_blob = " ".join(f"{t['when']} {t['text']}" for t in p.targets).lower()
            full_blob = " ".join([meta_blob, *clause_blobs, target_blob])
            if not all(t in full_blob for t in terms):
                continue
            for t in terms:
                if t in p.title.lower():
                    score += 10
                if p.doc_number and t in p.doc_number.lower():
                    score += 12
                if p.region and t in p.region.lower():
                    score += 8
                if any(t in tg.lower() for tg in p.tags):
                    score += 6
            for c in p.clauses:
                c_text = f"{c.no} {c.heading} {c.excerpt}"
                if any(t in c_text.lower() for t in terms):
                    score += 4
                    matched_clauses.append({
                        "no": c.no,
                        "heading": c.heading,
                        "snippet": _snippet(c.excerpt, terms[0]),
                    })

        results.append({
            "policy": p,
            "score": score,
            "matched_clauses": matched_clauses,
        })

    results.sort(key=lambda r: (r["score"], r["policy"].date or "", r["policy"].id), reverse=True)
    return results


def _snippet(text: str, term: str, radius: int = 42) -> str:
    idx = text.lower().find(term.lower())
    if idx == -1:
        return text[: radius * 2] + ("…" if len(text) > radius * 2 else "")
    s = max(0, idx - radius)
    e = min(len(text), idx + len(term) + radius)
    return ("…" if s > 0 else "") + text[s:e] + ("…" if e < len(text) else "")


def build_tree(policies: list[pp.Policy], target: str) -> dict[str, Any]:
    """按 family id 或根 policy id 构建 L3 落地树。"""
    by_id = {p.id: p for p in policies}
    families = {f["id"]: f for f in pp.load_families()}

    children_all: dict[str, list[pp.Policy]] = {}
    for p in policies:
        if p.parent_id:
            children_all.setdefault(p.parent_id, []).append(p)
    for lst in children_all.values():
        lst.sort(key=lambda x: (x.date or "", x.id))

    def to_node(pol: pp.Policy, seen: set[str]) -> dict[str, Any]:
        if pol.id in seen:
            return {"id": pol.id, "title": pol.title, "cycle": True, "children": []}
        nxt = seen | {pol.id}
        base_lbl = pp.LEVELS.get(pol.level or "", {}).get("label", pol.level or "—")
        lvl_lbl = f"{base_lbl}·{pol.region}" if pol.region else base_lbl
        return {
            "id": pol.id,
            "date": pol.date,
            "title": pol.title,
            "doc_number": pol.doc_number,
            "level": pol.level,
            "region": pol.region,
            "level_label": lvl_lbl,
            "status": pol.status,
            "family": pol.policy_family,
            "role": pol.family_role,
            "parent_basis": pol.parent_basis,
            "parent_evidence": pol.parent_evidence,
            "url": pol.primary_url(),
            "children": [to_node(ch, nxt) for ch in children_all.get(pol.id, [])],
        }

    if target in families:
        fam = families[target]
        members = sorted([p for p in policies if p.policy_family == target], key=lambda x: (x.date or "", x.id))
        member_ids = {m.id for m in members}
        roots = [m for m in members if not m.parent_id or m.parent_id not in member_ids]
        anchor = by_id.get(fam.get("anchor_id") or "")
        return {
            "mode": "family",
            "family_id": target,
            "family_name": fam["name"],
            "anchor_id": fam.get("anchor_id"),
            "rollout_windows": dp.compute_rollout_windows(anchor, members),
            "roots": [to_node(r, set()) for r in roots],
        }

    if target in by_id:
        return {
            "mode": "policy",
            "root_id": target,
            "roots": [to_node(by_id[target], set())],
        }
    raise KeyError(f"未找到主题族或政策 id: {target}")


def print_tree(tree: dict[str, Any]) -> None:
    if tree["mode"] == "family":
        print(f"L3 落地链条 · {tree['family_name']} ({tree['family_id']})")
        w = tree["rollout_windows"]
        if w.get("t0"):
            c30 = w["d30"]
            c90 = c30 + w["d90"]
            c180 = c90 + w["d180"]
            print(f"总纲 T0={w['t0']} ({w['anchor_id']}) | T0+30d: {c30} | T0+90d: {c90} | T0+180d: {c180} | >180d: {w['after_180']}")
    else:
        print(f"L3 落地链条 · 根节点 {tree['root_id']}")
    print("-" * 78)

    def _rec(nodes: list[dict], prefix: str = "") -> None:
        for idx, n in enumerate(nodes):
            last = idx == len(nodes) - 1
            branch = "└── " if last else "├── "
            dn = f" ({n['doc_number']})" if n.get("doc_number") else ""
            basis = ""
            if n.get("parent_basis") == "explicit":
                basis = " [原文明示]"
            elif n.get("parent_basis") == "inferred":
                basis = " [归类·分析]"
            print(f"{prefix}{branch}[{n['level_label']}|{n['status']}] {n['date']} {n['title']}{dn}{basis}")
            print(f"{prefix}{'    ' if last else '│   '}  id={n['id']}  {n.get('url') or ''}")
            _rec(n.get("children", []), prefix + ("    " if last else "│   "))

    _rec(tree["roots"])


def compute_stats(policies: list[pp.Policy]) -> dict[str, Any]:
    by_status: dict[str, int] = {}
    by_level: dict[str, int] = {}
    by_family: dict[str, int] = {}
    for p in policies:
        by_status[p.status] = by_status.get(p.status, 0) + 1
        lvl = p.level or "unassigned"
        by_level[lvl] = by_level.get(lvl, 0) + 1
        if p.policy_family:
            by_family[p.policy_family] = by_family.get(p.policy_family, 0) + 1
    return {
        "count": len(policies),
        "count_by_status": by_status,
        "count_by_level": by_level,
        "count_by_family": by_family,
        "clauses_total": sum(len(p.clauses) for p in policies),
        "parent_links_total": sum(1 for p in policies if p.parent_id),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query", nargs="?", help="检索关键词（支持空格分隔多词 AND 匹配）")
    ap.add_argument("-q", "--keyword", help="检索关键词（同位置参数 query）")
    ap.add_argument("--family", help="按 L2 主题族过滤（ai-plus / data-elements / equipment-renewal）")
    ap.add_argument("--level", help="按 L3 层级过滤（central / ministerial / fiscal / local）")
    ap.add_argument("--region", help="按地区过滤（如 上海 / 北京 / 广东 / 全国）")
    ap.add_argument("--status", choices=["structured", "pending"], help="按条目状态过滤")
    ap.add_argument("--tag", help="按标签子串过滤")
    ap.add_argument("--issuer", help="按发文机关子串过滤")
    ap.add_argument("--since", help="起始日期 YYYY-MM-DD")
    ap.add_argument("--until", help="截止日期 YYYY-MM-DD")
    ap.add_argument("--id", dest="policy_id", help="查看单条政策的完整结构化详情")
    ap.add_argument("--cite", metavar="POLICY_ID", help="输出 AGENTS.md 规范引用格式及已知限制提示")
    ap.add_argument("--tree", metavar="FAMILY_OR_ID", help="打印指定主题族或政策节点的 L3 上下位落地树")
    ap.add_argument("--stats", action="store_true", help="输出全库统计分布")
    ap.add_argument("--limit", type=int, default=20, help="最多返回条数（0=不限，默认 20）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    policies = pp.load_policies()
    by_id = {p.id: p for p in policies}

    if args.stats:
        st = compute_stats(policies)
        if args.json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            print(f"总条目: {st['count']} | 条款摘录总数: {st['clauses_total']} | L3 上下位链接: {st['parent_links_total']}")
            print(f"  按状态: {st['count_by_status']}")
            print(f"  按层级: {st['count_by_level']}")
            print(f"  按主题族: {st['count_by_family']}")
        return 0

    if args.cite:
        pol = by_id.get(args.cite)
        if not pol:
            print(f"[error] 未找到政策 id: {args.cite}", file=sys.stderr)
            return 2
        note = (
            "【限制提示】本条 status=pending（仅元数据与一手链接，条款未补录），请仅引用元数据，不得声称任何条款内容。"
            if pol.status == "pending"
            else "【限制提示】引用政策请仅使用原文条款与官方链接；「分析（非原文）」段落不代表官方口径。本库非全量收录。"
        )
        if args.json:
            print(json.dumps({"id": pol.id, "status": pol.status, "citation": pol.citation(), "notice": note},
                             ensure_ascii=False, indent=2))
        else:
            print(pol.citation())
            print(note)
        return 0

    if args.tree:
        try:
            tree = build_tree(policies, args.tree)
        except KeyError as e:
            print(f"[error] {e}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(tree, ensure_ascii=False, indent=2))
        else:
            print_tree(tree)
        return 0

    if args.policy_id:
        pol = by_id.get(args.policy_id)
        if not pol:
            print(f"[error] 未找到政策 id: {args.policy_id}", file=sys.stderr)
            return 2
        children = [c.id for c in policies if c.parent_id == pol.id]
        if args.json:
            rec = pol.to_record()
            rec["path"] = pol.path
            rec["children_ids"] = children
            rec["citation"] = pol.citation()
            print(json.dumps(rec, ensure_ascii=False, indent=2))
            return 0
        lvl_label = pp.LEVELS.get(pol.level or "", {}).get("label", pol.level or "—")
        print(f"=== {pol.title} ===")
        print(f"ID: {pol.id}  |  状态: {pol.status}  |  层级: {lvl_label} ({pol.level})")
        print(f"日期: {pol.date}  |  文号: {pol.doc_number or '—'}  |  发文机关: {'、'.join(pol.issuer) or '（未补录）'}")
        print(f"主题族: {pol.policy_family or '—'} ({pol.family_role or '—'})  |  上位政策: {pol.parent_id or '—'} ({pol.parent_basis or '—'})")
        if pol.parent_evidence:
            print(f"上位引述原文: 「{pol.parent_evidence}」")
        if children:
            print(f"下位配套文件 ({len(children)}): {', '.join(children)}")
        print(f"规范引用:\n  " + pol.citation().replace("\n", "\n  "))
        if pol.status == "pending":
            print("\n⚠️ status=pending：本条为 stub，仅含元数据与一手链接，条款未补录，不得据其作条款性表述。")
        else:
            print(f"\n--- 原文条款摘录（共 {len(pol.clauses)} 条，逐字取自一手来源） ---")
            for c in pol.clauses:
                print(f"[{c.no}{c.heading}]")
                print(f"  原文: {c.excerpt}")
                if c.relevance:
                    print(f"  分析（非原文）: {c.relevance}")
            if pol.targets:
                print("\n--- 量化目标（原文） ---")
                for t in pol.targets:
                    print(f"  - {t['when']}: {t['text']}")
        return 0

    kw = args.query if args.query is not None else args.keyword
    hits = search_policies(
        policies, query=kw, family=args.family, level=args.level,
        region=args.region, status=args.status, tag=args.tag, issuer=args.issuer,
        since=args.since, until=args.until,
    )
    total = len(hits)
    shown = hits if args.limit == 0 else hits[: args.limit]

    if args.json:
        out = {
            "total": total,
            "returned": len(shown),
            "disclaimer": "本库非全量收录（查不到不等于不存在）；pending 条目仅含元数据；分析（非原文）不得作官方口径引用。",
            "results": [
                {
                    "id": h["policy"].id,
                    "date": h["policy"].date,
                    "title": h["policy"].title,
                    "doc_number": h["policy"].doc_number,
                    "status": h["policy"].status,
                    "level": h["policy"].level,
                    "region": h["policy"].region,
                    "policy_family": h["policy"].policy_family,
                    "parent_id": h["policy"].parent_id,
                    "tags": h["policy"].tags,
                    "url": h["policy"].primary_url(),
                    "path": h["policy"].path,
                    "score": h["score"],
                    "matched_clauses": h["matched_clauses"],
                }
                for h in shown
            ],
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    print(f"命中 {total} 条（显示前 {len(shown)} 条）| 注：非全量收录，查不到不等于不存在")
    for h in shown:
        p = h["policy"]
        base_lvl = pp.LEVELS.get(p.level or "", {}).get("label", p.level or "—")
        lvl = f"{base_lvl}·{p.region}" if p.region else base_lvl
        fam = f" [{p.policy_family}]" if p.policy_family else ""
        dn = f" ({p.doc_number})" if p.doc_number else ""
        print(f"- {p.date} [{lvl}|{p.status}]{fam} {p.title}{dn}")
        print(f"    id={p.id}  url={p.primary_url()}")
        for mc in h["matched_clauses"][:2]:
            print(f"    ↳ 条款原文 {mc['no']}{mc['heading']}: {mc['snippet']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

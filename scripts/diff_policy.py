#!/usr/bin/env python3
"""
L2 政策 Diff 与主题族时间轴生成器（v2）。

两项核心能力：
  1. 主题族时间轴生成：结合 schema/families.json（逐字核实的关键演进链）与 data/**/*.md
     （族内全量成员、L3 上下位落地树、T0+30/90/180 天配套落地统计、族内 structured 版本对
     条款对比），生成 diffs/data-elements-timeline.md 与 diffs/equipment-renewal-timeline.md。
     对 preserve_manual_timeline=true 的 diffs/AI-plus-timeline.md 默认只校验不覆盖，
     保留其中 C-002 公开更正记录。
  2. 任意两条政策的条款级对比（--compare <id_a> <id_b>）：
     - 先按标题/主题相似度 + 规范化条款编号对齐条款，再做逐句/数字差异高亮
     - 严格遵守 AGENTS.md 五-B：若任一方为 status=pending，仅对比元数据，不编造条款差异。

用法:
    python3 scripts/diff_policy.py                                     # 生成/更新新时间轴
    python3 scripts/diff_policy.py --check                             # CI 漂移校验
    python3 scripts/diff_policy.py --family equipment-renewal          # 打印单族时间轴
    python3 scripts/diff_policy.py --compare 2024-06-25-equipment-renewal 2026-01-21-equipment-renewal
    python3 scripts/diff_policy.py --compare <id_a> <id_b> --json
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy_parser as pp  # noqa: E402

DIFFS_DIR = pp.ROOT / "diffs"
NUM_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?%|\d+(?:\.\d+)?个百分点|\d{4}年(?:\d{1,2}月(?:\d{1,2}日)?)?|\d+家|\d+项|\d+个")


# ═══════════════════════════════════════════════════════════════════════
# 条款相似度与对齐
# ═══════════════════════════════════════════════════════════════════════
def _bigrams(s: str) -> set[str]:
    clean = re.sub(r"[\s，。、；：？！“”‘’\"'（）()《》〈〉—\-·]", "", s)
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def _jaccard(a: str, b: str) -> float:
    sa, sb = _bigrams(a), _bigrams(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def clause_similarity(ca: pp.Clause, cb: pp.Clause) -> float:
    """综合小标题相似度、正文二元语法重合度与条款编号一致性，范围 [0, 1]。"""
    h_sim = difflib.SequenceMatcher(None, ca.heading, cb.heading).ratio() if (ca.heading and cb.heading) else 0.0
    e_sim = _jaccard(ca.excerpt, cb.excerpt)
    key_bonus = 0.18 if (ca.key and ca.key == cb.key and not ca.key.startswith("raw:")) else 0.0
    # 共享核心术语加权（如“贴息”“经办银行”“数据集”“安全”）
    shared_terms = len(_bigrams(ca.heading) & _bigrams(cb.heading + cb.excerpt[:80]))
    term_bonus = min(0.20, shared_terms * 0.05)
    return min(1.0, 0.35 * h_sim + 0.50 * e_sim + key_bonus + term_bonus)


def inline_diff_segments(old_text: str, new_text: str) -> list[dict[str, str]]:
    """生成细粒度字符/词块 diff 片段：op in ('equal', 'delete', 'insert')。"""
    sm = difflib.SequenceMatcher(None, old_text, new_text, autojunk=False)
    segs: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            segs.append({"op": "equal", "text": old_text[i1:i2]})
        elif tag == "delete":
            segs.append({"op": "delete", "text": old_text[i1:i2]})
        elif tag == "insert":
            segs.append({"op": "insert", "text": new_text[j1:j2]})
        elif tag == "replace":
            segs.append({"op": "delete", "text": old_text[i1:i2]})
            segs.append({"op": "insert", "text": new_text[j1:j2]})
    return segs


def extract_numeric_deltas(old_text: str, new_text: str) -> tuple[list[str], list[str]]:
    old_nums = NUM_TOKEN_RE.findall(old_text)
    new_nums = NUM_TOKEN_RE.findall(new_text)
    return [x for x in old_nums if x not in new_nums], [x for x in new_nums if x not in old_nums]


def compare_policies(pol_a: pp.Policy, pol_b: pp.Policy, threshold: float = 0.22) -> dict[str, Any]:
    """对比两条政策，返回机器可读 + 可渲染 Markdown 的对比结构。"""
    meta = {
        "left": {
            "id": pol_a.id, "title": pol_a.title, "date": pol_a.date,
            "doc_number": pol_a.doc_number, "issuer": pol_a.issuer,
            "status": pol_a.status, "level": pol_a.level, "url": pol_a.primary_url(),
        },
        "right": {
            "id": pol_b.id, "title": pol_b.title, "date": pol_b.date,
            "doc_number": pol_b.doc_number, "issuer": pol_b.issuer,
            "status": pol_b.status, "level": pol_b.level, "url": pol_b.primary_url(),
        },
        "supersedes_match": (pol_b.supersedes == pol_a.id) or (pol_a.supersedes == pol_b.id),
        "same_family": bool(pol_a.policy_family and pol_a.policy_family == pol_b.policy_family),
    }

    if pol_a.status != "structured" or pol_b.status != "structured":
        pending_ids = [p.id for p in (pol_a, pol_b) if p.status != "structured"]
        return {
            **meta,
            "clause_diff_available": False,
            "unavailable_reason": (
                f"条目 {', '.join(pending_ids)} 当前为 status=pending（仅含元数据与一手链接，条款未补录）。"
                "按 AGENTS.md 五-B 铁律，不对未补录条目作任何条款级对比或推测。"
            ),
            "summary": {"unchanged": 0, "modified": 0, "added": 0, "removed": 0},
            "pairs": [],
            "targets_diff": {"left": pol_a.targets, "right": pol_b.targets},
        }

    # 贪心最高相似度二分匹配
    candidates: list[tuple[float, int, int]] = []
    for ia, ca in enumerate(pol_a.clauses):
        for ib, cb in enumerate(pol_b.clauses):
            sim = clause_similarity(ca, cb)
            if sim >= threshold:
                candidates.append((sim, ia, ib))
    candidates.sort(key=lambda x: x[0], reverse=True)

    used_a: set[int] = set()
    used_b: set[int] = set()
    matched: list[tuple[int, int, float]] = []
    for sim, ia, ib in candidates:
        if ia not in used_a and ib not in used_b:
            used_a.add(ia)
            used_b.add(ib)
            matched.append((ia, ib, sim))
    matched.sort(key=lambda x: (x[0], x[1]))

    pairs: list[dict[str, Any]] = []
    counts = {"unchanged": 0, "modified": 0, "added": 0, "removed": 0}

    for ia, ib, sim in matched:
        ca, cb = pol_a.clauses[ia], pol_b.clauses[ib]
        if ca.excerpt.strip() == cb.excerpt.strip():
            kind = "unchanged"
        else:
            kind = "modified"
        counts[kind] += 1
        old_nums, new_nums = extract_numeric_deltas(ca.excerpt, cb.excerpt)
        pairs.append({
            "kind": kind,
            "similarity": round(sim, 3),
            "left": ca.to_dict(),
            "right": cb.to_dict(),
            "numeric_delta": {"removed": old_nums, "added": new_nums},
            "segments": inline_diff_segments(ca.excerpt, cb.excerpt) if kind == "modified" else [],
        })

    for ia, ca in enumerate(pol_a.clauses):
        if ia not in used_a:
            counts["removed"] += 1
            pairs.append({"kind": "removed", "similarity": 0.0, "left": ca.to_dict(), "right": None})

    for ib, cb in enumerate(pol_b.clauses):
        if ib not in used_b:
            counts["added"] += 1
            pairs.append({"kind": "added", "similarity": 0.0, "left": None, "right": cb.to_dict()})

    return {
        **meta,
        "clause_diff_available": True,
        "summary": counts,
        "pairs": pairs,
        "targets_diff": {"left": pol_a.targets, "right": pol_b.targets},
    }


def format_comparison_markdown(diff: dict[str, Any]) -> str:
    la, rb = diff["left"], diff["right"]
    lines = [
        f"## 条款级对比：{la['title']} vs {rb['title']}",
        "",
        f"- **旧版 / 基准（A）**：`{la['id']}`（{la['date']}，{la['doc_number'] or '无文号'}，`status:{la['status']}`）[官方原文]({la['url']})",
        f"- **新版 / 对照（B）**：`{rb['id']}`（{rb['date']}，{rb['doc_number'] or '无文号'}，`status:{rb['status']}`）[官方原文]({rb['url']})",
    ]
    if diff["supersedes_match"]:
        lines.append("- **版本关系**：原文明示迭代 / 覆盖不一致条款（`supersedes`）")
    lines.append("")

    if not diff["clause_diff_available"]:
        lines.append(f"> ⚠️ {diff['unavailable_reason']}")
        return "\n".join(lines)

    s = diff["summary"]
    lines.append(
        f"**对比摘要（分析，非原文 — 基于已补录重点条款摘录）**："
        f"对齐修订 **{s['modified']}** 组 ｜ 原文一致 **{s['unchanged']}** 组 ｜ "
        f"仅在 B 摘录 **{s['added']}** 条 ｜ 仅在 A 摘录 **{s['removed']}** 条"
    )
    lines.append("")

    for p in diff["pairs"]:
        kind = p["kind"]
        if kind in ("modified", "unchanged"):
            ca, cb = p["left"], p["right"]
            tag = "修订 / 演进" if kind == "modified" else "一致"
            lines.append(f"### [{tag}] A「{ca['no']}{ca['heading']}」 ↔ B「{cb['no']}{cb['heading']}」（相似度 {p['similarity']:.2f}）")
            lines.append(f"- **A 原文**：{ca['excerpt']}")
            lines.append(f"- **B 原文**：{cb['excerpt']}")
            nd = p.get("numeric_delta") or {}
            if nd.get("removed") or nd.get("added"):
                lines.append(
                    f"- **量化参数变化（自动抽取）**：`{' / '.join(nd['removed']) or '—'}` → `{' / '.join(nd['added']) or '—'}`"
                )
            lines.append("")
        elif kind == "added":
            cb = p["right"]
            lines.append(f"### [B 新增重点条款] {cb['no']}{cb['heading']}")
            lines.append(f"> {cb['excerpt']}")
            lines.append("")
        elif kind == "removed":
            ca = p["left"]
            lines.append(f"### [仅 A 收录条款] {ca['no']}{ca['heading']}")
            lines.append(f"> {ca['excerpt']}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ═══════════════════════════════════════════════════════════════════════
# L3 落地窗口与树构建
# ═══════════════════════════════════════════════════════════════════════
def _days_between(d1: str | None, d2: str | None) -> int | None:
    if not d1 or not d2:
        return None
    try:
        return (date.fromisoformat(d2) - date.fromisoformat(d1)).days
    except ValueError:
        return None


def compute_rollout_windows(anchor: pp.Policy | None, members: list[pp.Policy]) -> dict[str, Any]:
    """按 ROADMAP L3 规范计算总纲发布 T0 后 30 / 90 / 180 天内的配套落地数量。"""
    if not anchor or not anchor.date:
        return {"t0": None, "d30": 0, "d90": 0, "d180": 0, "after_180": 0, "pre_anchor": 0}
    w = {"t0": anchor.date, "anchor_id": anchor.id, "d30": 0, "d90": 0, "d180": 0, "after_180": 0, "pre_anchor": 0}
    for m in members:
        if m.id == anchor.id:
            continue
        delta = _days_between(anchor.date, m.date)
        if delta is None:
            continue
        if delta < 0:
            w["pre_anchor"] += 1
        elif delta <= 30:
            w["d30"] += 1
        elif delta <= 90:
            w["d90"] += 1
        elif delta <= 180:
            w["d180"] += 1
        else:
            w["after_180"] += 1
    return w


def render_family_timeline(family: dict, policies: list[pp.Policy]) -> str:
    """为单个主题族渲染完整 L2+L3 Markdown 时间轴文档。"""
    fid = family["id"]
    by_id = {p.id: p for p in policies}
    members = sorted(
        [p for p in policies if p.policy_family == fid],
        key=lambda x: (x.date or "", x.id),
    )
    anchor = by_id.get(family.get("anchor_id") or "")
    windows = compute_rollout_windows(anchor, members)

    lines: list[str] = [
        f"# 政策族：{family['name']}",
        "",
        f"> **自动生成说明**：本文件由 `scripts/diff_policy.py` 从 `schema/families.json` 与 `data/**/*.md` 生成，请勿手工改写（修改数据后运行 `python3 scripts/diff_policy.py` 同步）。",
        f"> **可信度分级（见 `AGENTS.md`）**：表格中的「原文摘录」与带引号的 `parent_evidence` 均为官方一手来源逐字摘录；标有「**分析（非原文）**」或 `归类判断` 的段落属于研究判断，不得作为官方口径引用。",
        "",
        "---",
        "",
        "## 一、核心表述与参数演进链（逐字核实版）",
        "",
    ]

    ext = family.get("external_precursor")
    if ext:
        lines += [
            f"> **前序基点（库外，{ext['date']}）**：《{ext['title']}》——{ext['note']}",
            "",
        ]

    lines += [
        "| 日期 | 文件 | 文号 | 核心口径 | **原文摘录（逐字）** | 阶段定位（分析） |",
        "|---|---|---|---|---|---|",
    ]
    for node in family.get("key_chain", []):
        dn = node.get("doc_number") or "—"
        url = node["url"]
        title_link = f"[{node['title']}]({url})"
        q = node["quote"].replace("|", "\\|")
        lines.append(
            f"| {node['date']} | {title_link} | {dn} | **{node['keyword']}** | {q} | {node.get('stage', '—')} |"
        )

    lines += [
        "",
        "### 演进主轴（分析，非原文）",
        "",
        "```",
        family.get("evolution_axis", ""),
        "```",
        "",
        f"> **分析（非原文）**：{family.get('summary', '')}",
        "",
        "---",
        "",
        "## 二、L3 落地链条追踪（中央 → 部委 → 财政口径 → 地方）",
        "",
    ]

    by_level: dict[str, int] = {}
    for m in members:
        lvl = m.level or "ministerial"
        by_level[lvl] = by_level.get(lvl, 0) + 1
    level_summary = " ｜ ".join(
        f"{pp.LEVELS[k]['label']}（`{k}`）**{by_level.get(k, 0)}** 条"
        for k in ("central", "ministerial", "fiscal", "local")
    )
    lines.append(f"- **本族已收录条目**：共 **{len(members)}** 条（{level_summary}）")
    if anchor and windows["t0"]:
        c30 = windows["d30"]
        c90 = c30 + windows["d90"]
        c180 = c90 + windows["d180"]
        lines.append(
            f"- **总纲锚点 T0 落地速度**：以《{anchor.title}》（`{anchor.id}`，T0={windows['t0']}）为基准——"
            f"**T0+30 天内**落地 **{c30}** 份 ｜ **T0+90 天内**累计 **{c90}** 份 ｜ "
            f"**T0+180 天内**累计 **{c180}** 份 ｜ **T0+180 天后**持续出台 **{windows['after_180']}** 份"
            + (f"（另有总纲前先导文件 **{windows['pre_anchor']}** 份）" if windows["pre_anchor"] else "")
        )
    if by_level.get("local", 0) == 0:
        lines.append("- **地方层状态**：`local` 层级当前收录 **0** 条（未获取/待补录，不代表地方未出台配套）")
    lines.append("")

    # 渲染落地树
    children_map: dict[str | None, list[pp.Policy]] = {}
    member_ids = {m.id for m in members}
    for m in members:
        pid = m.parent_id if (m.parent_id in member_ids) else None
        children_map.setdefault(pid, []).append(m)

    lines += [
        "### 上下位映射树",
        "",
    ]

    def _walk(parent_key: str | None, depth: int) -> None:
        for node in children_map.get(parent_key, []):
            indent = "  " * depth
            lvl_label = pp.LEVELS.get(node.level or "", {}).get("label", node.level or "未标")
            dn = f"（{node.doc_number}）" if node.doc_number else ""
            st = "`structured`" if node.status == "structured" else "`pending`"
            basis_tag = ""
            if node.parent_id:
                if node.parent_basis == "explicit":
                    basis_tag = f" — 原文明示引述：「{node.parent_evidence}」"
                else:
                    basis_tag = " — *上下位按主题与时序归类（分析，非原文）*"
            lines.append(
                f"{indent}- **[{lvl_label}]** {node.date} [{node.title}]({node.primary_url()}){dn} {st}{basis_tag}"
            )
            _walk(node.id, depth + 1)

    _walk(None, 0)
    lines.append("")

    # 全量成员清单表
    lines += [
        "### 族内全量条目清单",
        "",
        "| 日期 | 层级 | 角色 | 文件 | 文号 | 上位文件 id | 映射依据 | 状态 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for m in members:
        lvl_label = pp.LEVELS.get(m.level or "", {}).get("label", m.level or "—")
        role = m.family_role or "—"
        dn = m.doc_number or "—"
        pid = f"`{m.parent_id}`" if m.parent_id else "—"
        basis = "原文明示" if m.parent_basis == "explicit" else ("归类（分析）" if m.parent_basis == "inferred" else "—")
        lines.append(
            f"| {m.date} | {lvl_label} | `{role}` | [{m.title}]({m.primary_url()}) | {dn} | {pid} | {basis} | `{m.status}` |"
        )
    lines.append("")

    # ── 三、族内跨版本条款对比（仅对 structured 条目） ─────────────────
    structured_members = [m for m in members if m.status == "structured"]
    lines += [
        "---",
        "",
        "## 三、跨版本重点条款对比（仅限 `status: structured` 条目）",
        "",
        f"> 本族当前有 **{len(structured_members)}** 条 `structured` 条目、**{len(members) - len(structured_members)}** 条 `pending` 条目。`pending` 条目未补录条款，按 `AGENTS.md` 纪律不参与条款级对比。",
        "",
    ]

    # 优先挑 supersedes 对，否则按时间相邻的 structured 对
    compare_pairs: list[tuple[pp.Policy, pp.Policy]] = []
    for m in structured_members:
        if m.supersedes and m.supersedes in by_id and by_id[m.supersedes].status == "structured":
            compare_pairs.append((by_id[m.supersedes], m))
    if not compare_pairs and len(structured_members) >= 2:
        for i in range(len(structured_members) - 1):
            compare_pairs.append((structured_members[i], structured_members[i + 1]))

    for pa, pb in compare_pairs[:3]:
        diff = compare_policies(pa, pb)
        lines.append(format_comparison_markdown(diff).replace("## 条款级对比：", "### "))

    # ── 四、未获取口径与限制 ─────────────────────────────────────────
    lines += [
        "---",
        "",
        "## 四、未获取口径与已知限制",
        "",
    ]
    for note in family.get("unacquired_notes", []):
        lines.append(f"- **未获取口径**：{note}")
    lines += [
        "- **非全量声明**：本仓库通过公开检索与人工核验收录政策，查不到不等于不存在；不得将本文件用作投资建议、法律意见或申报依据。",
        "",
    ]
    return "\n".join(lines)


def build_or_check_timelines(
    check_only: bool = False,
    target_family: str | None = None,
    force_all: bool = False,
    policies: list[pp.Policy] | None = None,
    families: list[dict] | None = None,
    root: Path = pp.ROOT,
) -> tuple[int, list[str]]:
    pols = policies if policies is not None else pp.load_policies()
    fams = families if families is not None else pp.load_families()
    messages: list[str] = []
    drift = False

    for fam in fams:
        if target_family and fam["id"] != target_family:
            continue
        if fam.get("preserve_manual_timeline") and not force_all and not target_family:
            out_p = root / fam["timeline_doc"]
            if not out_p.exists():
                messages.append(f"MISSING manual timeline: {fam['timeline_doc']}")
                drift = True
            else:
                messages.append(f"KEEP manual timeline (preserve C-002): {fam['timeline_doc']}")
            continue

        rendered = render_family_timeline(fam, pols)
        out_p = root / fam["timeline_doc"]
        if check_only:
            if not out_p.exists():
                messages.append(f"DRIFT missing timeline: {fam['timeline_doc']}")
                drift = True
            elif out_p.read_text(encoding="utf-8") != rendered:
                messages.append(f"DRIFT out-of-sync timeline: {fam['timeline_doc']}（请运行 python3 scripts/diff_policy.py）")
                drift = True
            else:
                messages.append(f"OK timeline: {fam['timeline_doc']}")
        else:
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(rendered, encoding="utf-8")
            messages.append(f"WROTE timeline: {fam['timeline_doc']} ({len(rendered)} chars)")

    return (1 if drift else 0), messages


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--compare", nargs=2, metavar=("ID_OLD", "ID_NEW"), help="对比两条政策的条款与参数变化")
    ap.add_argument("--family", help="仅渲染指定主题族时间轴并输出到 stdout（除非同时指定 --write）")
    ap.add_argument("--write", action="store_true", help="与 --family 联用时写入 diffs/ 文件")
    ap.add_argument("--check", action="store_true", help="校验 diffs/ 下自动生成的时间轴是否与 data/ 零漂移")
    ap.add_argument("--json", action="store_true", help="--compare 模式下输出 JSON")
    args = ap.parse_args()

    pols = pp.load_policies()
    by_id = {p.id: p for p in pols}

    if args.compare:
        id_a, id_b = args.compare
        for pid in (id_a, id_b):
            if pid not in by_id:
                print(f"[error] 未找到政策 id: {pid}", file=sys.stderr)
                return 2
        res = compare_policies(by_id[id_a], by_id[id_b])
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(format_comparison_markdown(res))
        return 0

    fams = pp.load_families()
    if args.family and not args.write and not args.check:
        matched = [f for f in fams if f["id"] == args.family]
        if not matched:
            print(f"[error] 未知主题族: {args.family}（可选: {[f['id'] for f in fams]}）", file=sys.stderr)
            return 2
        print(render_family_timeline(matched[0], pols))
        return 0

    code, msgs = build_or_check_timelines(check_only=args.check, target_family=args.family, policies=pols, families=fams)
    for m in msgs:
        stream = sys.stderr if m.startswith(("DRIFT", "MISSING")) else sys.stdout
        print(m, file=stream)
    return code


if __name__ == "__main__":
    sys.exit(main())

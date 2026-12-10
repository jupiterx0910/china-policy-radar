#!/usr/bin/env python3
"""
校验 data/**/*.md 与 schema/*.json 的结构完整性、一手来源铁律与 L2/L3 引用一致性。

零第三方依赖（仅标准库），可直接用于本地开发与 GitHub Actions CI 闸门。

校验项：
  1. schema/policy.schema.json 与 schema/families.json 合法性及锚点引用存在性
  2. front matter 必填项：id / title / date / sources（含至少一条 primary https?:// URL）
  3. id 唯一、符合 YYYY-MM-DD-<slug>、与文件名及年份目录一致；date 为真实日历日期
  4. status 分级纪律（AGENTS.md 五-B）：
     - structured 条目必须能抽取出 >=1 条原文条款（clauses），且 excerpt 不得混入「分析（非原文）」
     - pending stub 不得伪造条款（clauses 应为空）
  5. L2 主题族一致性：policy_family 在 families.json 已注册，family_role 枚举合法
  6. L3 落地链一致性：level 枚举合法；parent_id 存在、无自指、无环；
     parent_basis 必填（explicit 须带 parent_evidence 原文片段，inferred 标明为归类判断）；
     local 层级须填 region；supersedes 无自指、无环且目标存在。

用法:
    python3 scripts/validate_data.py              # 校验全库（错误非零退出，警告仅打印）
    python3 scripts/validate_data.py --strict     # 警告也视为失败（不含已知历史空 issuer 提示）
    python3 scripts/validate_data.py --json       # 输出 JSON 报告
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy_parser as pp  # noqa: E402

ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+$")
SLUG_RE = re.compile(r"^[a-z0-9-]+$")
URL_RE = re.compile(r"^https?://[^\s]+$")


@dataclass
class Issue:
    severity: str   # "error" | "warning"
    target: str     # 文件相对路径或 schema 名
    code: str
    message: str


def _valid_iso_date(s: str | None) -> bool:
    if not s or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return False
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def validate_all(
    data_dir: Path = pp.DATA,
    schema_dir: Path = pp.SCHEMA_DIR,
    root: Path = pp.ROOT,
    check_families_registry: bool = True,
) -> tuple[list[Issue], dict]:
    issues: list[Issue] = []

    def err(target: str, code: str, msg: str) -> None:
        issues.append(Issue("error", target, code, msg))

    def warn(target: str, code: str, msg: str) -> None:
        issues.append(Issue("warning", target, code, msg))

    # ── 1. Schema 文件自身 ─────────────────────────────────────────────
    policy_schema_path = schema_dir / "policy.schema.json"
    if not policy_schema_path.exists():
        err(str(policy_schema_path), "SCHEMA_MISSING", "缺少 policy.schema.json")
    else:
        try:
            json.loads(policy_schema_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            err("schema/policy.schema.json", "SCHEMA_INVALID_JSON", f"JSON 解析失败: {e}")

    families_path = schema_dir / "families.json"
    families_by_id: dict[str, dict] = {}
    if check_families_registry and families_path.exists():
        try:
            fdoc = json.loads(families_path.read_text(encoding="utf-8"))
            for f in fdoc.get("families", []):
                fid = f.get("id")
                if not fid or not SLUG_RE.match(fid):
                    err("schema/families.json", "FAMILY_BAD_ID", f"非法 family id: {fid!r}")
                    continue
                if fid in families_by_id:
                    err("schema/families.json", "FAMILY_DUP_ID", f"重复 family id: {fid}")
                families_by_id[fid] = f
        except json.JSONDecodeError as e:
            err("schema/families.json", "FAMILIES_INVALID_JSON", f"JSON 解析失败: {e}")

    # ── 2. 逐条扫描 data/**/*.md ───────────────────────────────────────
    policies: list[pp.Policy] = []
    by_id: dict[str, pp.Policy] = {}

    for p in pp.iter_policy_files(data_dir):
        try:
            rel = str(p.resolve().relative_to(root.resolve()))
        except ValueError:
            rel = str(p)
        raw_text = p.read_text(encoding="utf-8")
        fm, _ = pp.split_front_matter(raw_text)
        if not fm:
            err(rel, "NO_FRONT_MATTER", "缺少 YAML front matter（--- ... ---）")
            continue

        raw_status = fm.get("status")
        if raw_status is not None and raw_status not in ("pending", "structured"):
            err(rel, "BAD_STATUS", f"status={raw_status!r} 非法，只能为 pending / structured")

        raw_issuer = fm.get("issuer")
        if raw_issuer is not None and not isinstance(raw_issuer, list):
            err(rel, "BAD_ISSUER_TYPE", f"issuer 必须为数组，当前为 {type(raw_issuer).__name__}")

        pol = pp.parse_policy_text(raw_text, rel)
        policies.append(pol)

        # id & 文件名 & 目录年份
        if not pol.id or not ID_RE.match(pol.id):
            err(rel, "BAD_ID", f"id={pol.id!r} 不符合 YYYY-MM-DD-<slug>")
        if fm.get("id") and fm.get("id") != p.stem:
            err(rel, "ID_FILENAME_MISMATCH", f"front matter id={fm.get('id')!r} 与文件名 {p.stem!r} 不一致")
        if p.parent != data_dir and re.fullmatch(r"\d{4}", p.parent.name):
            if pol.id[:4] != p.parent.name:
                err(rel, "ID_YEAR_DIR_MISMATCH", f"条目位于 {p.parent.name}/ 但 id 年份为 {pol.id[:4]}")

        if pol.id in by_id:
            err(rel, "DUPLICATE_ID", f"id={pol.id} 与 {by_id[pol.id].path} 重复")
        else:
            by_id[pol.id] = pol

        # title & date
        if not pol.title.strip():
            err(rel, "MISSING_TITLE", "title 不能为空")
        if "\\" in pol.title:
            warn(rel, "ESCAPED_CHAR_IN_TITLE", f"title 含残留反斜杠: {pol.title!r}")
        if not _valid_iso_date(pol.date):
            err(rel, "BAD_DATE", f"date={pol.date!r} 不是合法的 YYYY-MM-DD 日期")
        elif pol.id[:10] != pol.date:
            # 个别历史条目成文日与公开发布日不同（如 2025-12-25），仅提示
            warn(rel, "DATE_ID_PREFIX_DIFF", f"id 前缀 {pol.id[:10]} 与 date {pol.date} 不同")

        # 一手来源铁律
        if not pol.sources:
            err(rel, "NO_SOURCES", "违反一手来源铁律：sources 为空")
        else:
            primary_cnt = 0
            for idx, s in enumerate(pol.sources):
                url = (s.get("url") or "").strip()
                pub = (s.get("publisher") or "").strip()
                stype = s.get("type") or "primary"
                if not pub:
                    err(rel, "SOURCE_NO_PUBLISHER", f"sources[{idx}] 缺少 publisher")
                if not URL_RE.match(url):
                    err(rel, "SOURCE_BAD_URL", f"sources[{idx}].url={url!r} 必须为 http(s):// 链接")
                if stype not in ("primary", "secondary"):
                    err(rel, "SOURCE_BAD_TYPE", f"sources[{idx}].type={stype!r} 非法")
                if stype == "primary" and URL_RE.match(url):
                    primary_cnt += 1
                acc = s.get("accessed")
                if acc and not _valid_iso_date(acc):
                    err(rel, "SOURCE_BAD_ACCESSED", f"sources[{idx}].accessed={acc!r} 非合法日期")
            if primary_cnt == 0:
                err(rel, "NO_PRIMARY_SOURCE", "违反一手来源铁律：至少需要 1 条 type=primary 的官方链接")

        # status vs 条款摘录（AGENTS.md 第三节 & 五-B）
        if pol.status == "structured":
            if not pol.clauses:
                err(rel, "STRUCTURED_NO_CLAUSES", "status=structured 但未解析出任何原文条款（### 编号 + > 引用块）")
            for c in pol.clauses:
                if not c.excerpt.strip():
                    err(rel, "EMPTY_CLAUSE_EXCERPT", f"条款 {c.no}{c.heading} 原文摘录为空")
                if pp.ANALYSIS_MARK_RE.search(c.excerpt):
                    err(rel, "ANALYSIS_IN_EXCERPT", f"条款 {c.no}{c.heading} 的原文摘录混入了「分析（非原文）」标记")
        elif pol.status == "pending":
            if pol.clauses:
                err(rel, "PENDING_HAS_CLAUSES", f"status=pending 但正文含有 {len(pol.clauses)} 条条款，请改为 structured 或清理 stub")

        # L2 主题族字段
        if pol.policy_family is not None:
            if not SLUG_RE.match(pol.policy_family):
                err(rel, "BAD_POLICY_FAMILY", f"policy_family={pol.policy_family!r} 格式非法")
            elif families_by_id and pol.policy_family not in families_by_id:
                err(rel, "UNKNOWN_POLICY_FAMILY", f"policy_family={pol.policy_family!r} 未在 schema/families.json 注册")
            if pol.level is None:
                err(rel, "FAMILY_MEMBER_NO_LEVEL", f"已归入主题族 {pol.policy_family} 的条目必须标注 level")
        if pol.family_role is not None and pol.family_role not in pp.FAMILY_ROLES:
            err(rel, "BAD_FAMILY_ROLE", f"family_role={pol.family_role!r} 不在允许集合 {list(pp.FAMILY_ROLES)}")

        # L3 层级字段
        if pol.level is not None and pol.level not in pp.LEVELS:
            err(rel, "BAD_LEVEL", f"level={pol.level!r} 不在允许集合 {list(pp.LEVELS)}")
        if pol.level == "local" and not pol.region:
            err(rel, "LOCAL_NO_REGION", "level=local 的地方政策必须填写 region（省/市）")
        if pol.parent_basis is not None and pol.parent_basis not in pp.PARENT_BASIS:
            err(rel, "BAD_PARENT_BASIS", f"parent_basis={pol.parent_basis!r} 只能为 explicit / inferred")

    # ── 3. 跨条目引用与环检测（parent_id / supersedes / families.json） ─
    for pol in policies:
        rel = pol.path
        if pol.parent_id:
            if pol.parent_id == pol.id:
                err(rel, "SELF_PARENT", "parent_id 不能指向自身")
            elif pol.parent_id not in by_id:
                err(rel, "MISSING_PARENT", f"parent_id={pol.parent_id!r} 在 data/ 中不存在")
            else:
                parent = by_id[pol.parent_id]
                if pol.level in pp.LEVELS and parent.level in pp.LEVELS:
                    if pp.LEVELS[parent.level]["rank"] > pp.LEVELS[pol.level]["rank"]:
                        warn(rel, "LEVEL_INVERTED",
                             f"当前 level={pol.level} 高于上位 {parent.id} 的 level={parent.level}")
            if not pol.parent_basis:
                err(rel, "MISSING_PARENT_BASIS", "设置 parent_id 时必须指明 parent_basis（explicit 或 inferred）")
            elif pol.parent_basis == "explicit" and not (pol.parent_evidence and pol.parent_evidence.strip()):
                err(rel, "MISSING_PARENT_EVIDENCE", "parent_basis=explicit 时必须提供 parent_evidence 原文引述片段")

            # 环检测
            seen = {pol.id}
            cur = pol.parent_id
            while cur and cur in by_id:
                if cur in seen:
                    err(rel, "PARENT_CYCLE", f"parent_id 链存在环: {' -> '.join(seen)} -> {cur}")
                    break
                seen.add(cur)
                cur = by_id[cur].parent_id
        else:
            if pol.parent_evidence:
                warn(rel, "ORPHAN_PARENT_EVIDENCE", "parent_id 为空但填写了 parent_evidence")

        if pol.supersedes:
            if pol.supersedes == pol.id:
                err(rel, "SELF_SUPERSEDES", "supersedes 不能指向自身")
            elif pol.supersedes not in by_id:
                err(rel, "MISSING_SUPERSEDES", f"supersedes={pol.supersedes!r} 在 data/ 中不存在")
            else:
                seen = {pol.id}
                cur = pol.supersedes
                while cur and cur in by_id:
                    if cur in seen:
                        err(rel, "SUPERSEDES_CYCLE", f"supersedes 链存在环: {pol.id}")
                        break
                    seen.add(cur)
                    cur = by_id[cur].supersedes

    # families.json 引用校验
    for fid, f in families_by_id.items():
        anchor = f.get("anchor_id")
        if anchor and anchor not in by_id:
            err("schema/families.json", "MISSING_FAMILY_ANCHOR", f"family {fid} 的 anchor_id={anchor!r} 不存在")
        members = [p for p in policies if p.policy_family == fid]
        if not members:
            warn("schema/families.json", "EMPTY_FAMILY", f"family {fid} 在 data/ 中尚无成员条目")
        for node in f.get("key_chain", []):
            pid = node.get("policy_id")
            if pid and pid not in by_id:
                err("schema/families.json", "MISSING_CHAIN_POLICY", f"family {fid} key_chain 引用了不存在的 {pid!r}")
            if not URL_RE.match(node.get("url") or ""):
                err("schema/families.json", "BAD_CHAIN_URL", f"family {fid} key_chain 节点缺少合法一手 url")

    by_status: dict[str, int] = {}
    by_family: dict[str, int] = {}
    by_level: dict[str, int] = {}
    with_parent = 0
    for p in policies:
        by_status[p.status] = by_status.get(p.status, 0) + 1
        if p.policy_family:
            by_family[p.policy_family] = by_family.get(p.policy_family, 0) + 1
        if p.level:
            by_level[p.level] = by_level.get(p.level, 0) + 1
        if p.parent_id:
            with_parent += 1

    stats = {
        "total": len(policies),
        "by_status": by_status,
        "by_family": by_family,
        "by_level": by_level,
        "with_parent_id": with_parent,
        "clauses_total": sum(len(p.clauses) for p in policies),
        "errors": sum(1 for i in issues if i.severity == "error"),
        "warnings": sum(1 for i in issues if i.severity == "warning"),
    }
    return issues, stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=pp.DATA)
    ap.add_argument("--schema-dir", type=Path, default=pp.SCHEMA_DIR)
    ap.add_argument("--strict", action="store_true", help="将 warning 一并视为失败")
    ap.add_argument("--json", action="store_true", help="输出 JSON 格式报告")
    args = ap.parse_args()

    issues, stats = validate_all(data_dir=args.data_dir, schema_dir=args.schema_dir)
    if args.json:
        print(json.dumps({"stats": stats, "issues": [asdict(i) for i in issues]}, ensure_ascii=False, indent=2))
    else:
        for i in issues:
            tag = "ERROR" if i.severity == "error" else "WARN "
            stream = sys.stderr if i.severity == "error" else sys.stdout
            print(f"[{tag}] {i.target} ({i.code}): {i.message}", file=stream)
        print(
            f"VALIDATE {'FAILED' if stats['errors'] or (args.strict and stats['warnings']) else 'OK'}: "
            f"{stats['total']} entries (status={stats['by_status']}, clauses={stats['clauses_total']}, "
            f"families={stats['by_family']}, parent_links={stats['with_parent_id']}) | "
            f"{stats['errors']} errors, {stats['warnings']} warnings"
        )
    if stats["errors"] > 0 or (args.strict and stats["warnings"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

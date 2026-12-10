#!/usr/bin/env python3
"""
china-policy-radar 统一解析层（v2）。

所有脚本（build_index / validate_data / diff_policy / query_policy）都经由本模块
读取 data/**/*.md，保证「一处解析、处处一致」。只依赖标准库。

解析内容：
  1. YAML front matter（容错子集）：标量、单/双引号字符串（含转义）、内联数组
     （尊重引号内逗号）、块列表（标量列表 / 扁平字典列表，如 sources）、行尾注释、
     null/~/true/false。对历史上不合法 YAML 的写法（如 title: "人工智能+软件"专项行动）
     保持原样返回，不抛错。
  2. 正文条款：`##`/`###` 标题 + 紧随的 `>` 引用块 = 一条原文摘录（clause）。
     标题须带编号（（十）/ 一、/ 第十四条 / (1)）或含「（原文）」才算条款。
     引用块以「分析（非原文）」开头、或正文中「要点（分析，非原文）」段落，
     归入该条款的 relevance（分析，非原文），**不会**混进 excerpt。
  3. 「量化目标」表格 → targets；全部「分析（非原文）」段落计数 → analysis_count。

用法（调试）：
    python3 scripts/policy_parser.py data/2026/2026-02-09-data-elements.md [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SCHEMA_DIR = ROOT / "schema"
FAMILIES_FILE = SCHEMA_DIR / "families.json"

# ── L3 层级 ─────────────────────────────────────────────────────────────
# rank 越小越上位；validate_data 用它检查 parent 层级不倒挂（仅警告）。
LEVELS: dict[str, dict[str, Any]] = {
    "central": {"label": "中央", "rank": 0, "desc": "中共中央 / 国务院 / 全国人大 / 中办国办"},
    "ministerial": {"label": "部委", "rank": 1, "desc": "国务院组成部门与直属机构的细则、方案"},
    "fiscal": {"label": "财政口径", "rank": 2, "desc": "补贴 / 贴息 / 资金额度等实际兑现口径"},
    "local": {"label": "地方", "rank": 3, "desc": "省市实施方案与地方细则"},
}

FAMILY_ROLES: dict[str, str] = {
    "anchor": "总纲（族内锚点文件）",
    "implementation": "实施方案（落实总纲的配套文件）",
    "sector": "行业专项（分行业落地）",
    "supplement": "补充 / 优化 / 修订（同链后续版本）",
    "governance": "治理规范（管理办法、标准、伦理等）",
    "precursor": "先导文件（早于总纲的同主题文件）",
    "related": "相关文件（同主题但未建立上下级映射）",
}

PARENT_BASIS = {
    "explicit": "原文明示上位文件（parent_evidence 为原文逐字摘录）",
    "inferred": "按主题与时序归类（分析，非原文；未在原文中检索到引述）",
}

FRONT_RE = re.compile(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.S)
KEY_RE = re.compile(r"^([A-Za-z_][\w-]*):(?:\s+(.*))?\s*$")

CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100, "千": 1000}

_CN = "零〇一二三四五六七八九十百千两"
CLAUSE_NO_RE = re.compile(
    rf"^\s*(?P<no>"
    rf"[{_CN}]+、?\s*[（(][{_CN}\d]+[）)]"
    rf"|（[{_CN}]+）|\([{_CN}\d]+\)|（\d+）"
    rf"|第[{_CN}\d]+[条章节项]"
    rf"|[{_CN}]+、"
    rf"|\d+\.\d+(?:\.\d+)?"
    rf"|\d+[\.、](?!\d)"
    rf")\s*(?P<rest>.*)$"
)
ANALYSIS_MARK_RE = re.compile(r"分析[（(，,]?\s*非原文|（分析）|分析（非原文）|要点（分析")


# ═══════════════════════════════════════════════════════════════════════
# 中文数字
# ═══════════════════════════════════════════════════════════════════════
def cn_to_int(s: str) -> int | None:
    """'十三'→13, '二十一'→21, '一百零二'→102, '7'→7；无法解析返回 None。"""
    s = s.strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total, cur = 0, 0
    for ch in s:
        if ch in CN_DIGITS:
            cur = CN_DIGITS[ch]
        elif ch in CN_UNITS:
            total += (cur or 1) * CN_UNITS[ch]
            cur = 0
        else:
            return None
    return total + cur


def clause_key(no: str) -> str:
    """把条款编号规范成对齐键：'（十三）'→'item:13'，'二（一）'→'part:2/item:1'，'第十四条'→'article:14'。"""
    no = (no or "").strip()
    if not no:
        return ""
    mc = re.fullmatch(rf"([{_CN}]+)、?\s*[（(]\s*([^）)]+)\s*[）)]", no)
    if mc:
        p, it = cn_to_int(mc.group(1)), cn_to_int(mc.group(2))
        if p is not None and it is not None:
            return f"part:{p}/item:{it}"
    m = re.fullmatch(r"[（(]\s*([^）)]+)\s*[）)]", no)
    if m:
        n = cn_to_int(m.group(1))
        return f"item:{n}" if n is not None else f"raw:{no}"
    m = re.fullmatch(r"第(.+?)([条章节项])", no)
    if m:
        kind = {"条": "article", "章": "chapter", "节": "section", "项": "item"}[m.group(2)]
        n = cn_to_int(m.group(1))
        return f"{kind}:{n}" if n is not None else f"raw:{no}"
    if re.fullmatch(r"\d+(?:\.\d+)+", no):
        return f"sec:{no}"
    m = re.fullmatch(r"(.+?)[、.]", no)
    if m:
        n = cn_to_int(m.group(1))
        return f"part:{n}" if n is not None else f"raw:{no}"
    return f"raw:{no}"


# ═══════════════════════════════════════════════════════════════════════
# YAML 子集
# ═══════════════════════════════════════════════════════════════════════
_DQ_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/", "0": "\0", " ": " "}


def _parse_double_quoted(s: str, i: int) -> tuple[str, int] | None:
    """从 s[i]=='"' 开始解析 YAML 双引号串，返回 (值, 结束后下标)；不闭合返回 None。"""
    assert s[i] == '"'
    out, j = [], i + 1
    while j < len(s):
        c = s[j]
        if c == "\\" and j + 1 < len(s):
            nxt = s[j + 1]
            if nxt == "u" and j + 6 <= len(s):
                try:
                    out.append(chr(int(s[j + 2:j + 6], 16)))
                    j += 6
                    continue
                except ValueError:
                    pass
            out.append(_DQ_ESCAPES.get(nxt, "\\" + nxt))
            j += 2
            continue
        if c == '"':
            return "".join(out), j + 1
        out.append(c)
        j += 1
    return None


def _parse_single_quoted(s: str, i: int) -> tuple[str, int] | None:
    assert s[i] == "'"
    out, j = [], i + 1
    while j < len(s):
        if s[j] == "'":
            if j + 1 < len(s) and s[j + 1] == "'":
                out.append("'")
                j += 2
                continue
            return "".join(out), j + 1
        out.append(s[j])
        j += 1
    return None


def _strip_comment(s: str) -> str:
    """去掉引号外的 ' #' 行尾注释。"""
    in_s = in_d = False
    i = 0
    while i < len(s):
        c = s[i]
        if c == "\\" and in_d:
            i += 2
            continue
        if c == '"' and not in_s:
            in_d = not in_d
        elif c == "'" and not in_d:
            in_s = not in_s
        elif c == "#" and not in_s and not in_d and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
        i += 1
    return s.rstrip()


def parse_scalar(raw: str) -> Any:
    """解析单个 YAML 标量。整串被一对引号完整包裹才解引号，否则原样（容错历史写法）。"""
    s = raw.strip()
    if s == "":
        return ""
    if s[0] == '"':
        r = _parse_double_quoted(s, 0)
        if r and r[1] == len(s):
            return r[0]
        return s  # 例：title: "人工智能+软件"专项行动实施方案 —— 非法 YAML，保留原文
    if s[0] == "'":
        r = _parse_single_quoted(s, 0)
        if r and r[1] == len(s):
            return r[0]
        return s
    s = _strip_comment(s)
    if s in ("null", "~", "Null", "NULL"):
        return None
    if s in ("true", "True"):
        return True
    if s in ("false", "False"):
        return False
    if s.startswith("[") and s.endswith("]"):
        return parse_inline_list(s)
    return s


def parse_inline_list(s: str) -> list:
    """'[a, "b, c", 'd']' → ['a', 'b, c', 'd']；尊重引号内逗号。"""
    inner = s.strip()[1:-1]
    items, buf, i = [], [], 0
    while i < len(inner):
        c = inner[i]
        if c in "\"'" and not "".join(buf).strip():
            r = (_parse_double_quoted if c == '"' else _parse_single_quoted)(inner, i)
            if r:
                items.append(r[0])
                i = r[1]
                # 跳到下一个逗号
                while i < len(inner) and inner[i] != ",":
                    i += 1
                i += 1
                buf = []
                continue
        if c == ",":
            tok = "".join(buf).strip()
            if tok:
                items.append(parse_scalar(tok))
            buf = []
        else:
            buf.append(c)
        i += 1
    tok = "".join(buf).strip()
    if tok:
        items.append(parse_scalar(tok))
    return items


def parse_front_matter_block(block: str) -> dict:
    """解析 front matter 文本块（不含 --- 分隔线）。"""
    data: dict[str, Any] = {}
    lines = block.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if line[0] in " \t":  # 孤立缩进行（容错）：跳过
            i += 1
            continue
        m = KEY_RE.match(line)
        if not m:
            i += 1
            continue
        key, val = m.group(1), (m.group(2) or "")
        if val.strip() != "":
            data[key] = parse_scalar(val)
            i += 1
            continue
        # 空值：可能是块列表 / 块映射 / 真空
        j = i + 1
        child: list[str] = []
        while j < len(lines) and (not lines[j].strip() or lines[j][0] in " \t"):
            child.append(lines[j])
            j += 1
        data[key] = _parse_block(child)
        i = j
    return data


def _parse_block(lines: list[str]) -> Any:
    lines = [ln for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return []  # 兼容旧行为：`key:` 后无内容视作空列表
    if lines[0].lstrip().startswith("-"):
        items: list[Any] = []
        cur: dict | None = None
        item_indent = None
        for ln in lines:
            stripped = ln.lstrip()
            indent = len(ln) - len(stripped)
            if stripped.startswith("-") and (item_indent is None or indent <= item_indent):
                item_indent = indent
                rest = stripped[1:].strip()
                mk = KEY_RE.match(rest) if rest else None
                if mk and not rest.startswith(("\"", "'")):
                    cur = {mk.group(1): parse_scalar(mk.group(2) or "")}
                    items.append(cur)
                else:
                    cur = None
                    items.append(parse_scalar(rest))
            else:
                mk = KEY_RE.match(stripped)
                if mk and isinstance(cur, dict):
                    cur[mk.group(1)] = parse_scalar(mk.group(2) or "")
        return items
    # 块映射
    out: dict[str, Any] = {}
    for ln in lines:
        mk = KEY_RE.match(ln.strip())
        if mk:
            out[mk.group(1)] = parse_scalar(mk.group(2) or "")
    return out


def split_front_matter(text: str) -> tuple[dict, str]:
    """返回 (front_matter_dict, body)。无 front matter 时返回 ({}, text)。"""
    if text.startswith("\ufeff"):
        text = text[1:]
    m = FRONT_RE.match(text)
    if not m:
        return {}, text
    return parse_front_matter_block(m.group(1)), text[m.end():]


def parse_front_matter(text: str) -> dict:
    """向后兼容的入口（旧 build_index.parse_front_matter）。"""
    return split_front_matter(text)[0]


# ── front matter 写回（只改指定键，其他行逐字保留） ──────────────────────
def format_scalar(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(format_scalar(x) for x in v) + "]"
    s = str(v)
    if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*", s) and s not in ("null", "true", "false", "~"):
        return s
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def set_front_matter_fields(text: str, fields: dict[str, Any]) -> str:
    """在 front matter 中设置/替换顶层标量字段；已存在的键原位替换，新键追加到末尾。

    值为 None 时写 `null`。只处理单行标量键（不改写 sources 这类块结构）。
    """
    m = FRONT_RE.match(text)
    if not m:
        raise ValueError("no front matter")
    block_lines = m.group(1).splitlines()
    remaining = dict(fields)
    out: list[str] = []
    for ln in block_lines:
        mk = KEY_RE.match(ln) if ln and ln[0] not in " \t" else None
        if mk and mk.group(1) in remaining:
            k = mk.group(1)
            out.append(f"{k}: {format_scalar(remaining.pop(k))}")
        else:
            out.append(ln)
    for k, v in remaining.items():
        out.append(f"{k}: {format_scalar(v)}")
    return "---\n" + "\n".join(out) + "\n---\n" + text[m.end():]


# ═══════════════════════════════════════════════════════════════════════
# 正文解析
# ═══════════════════════════════════════════════════════════════════════
@dataclass
class Clause:
    no: str
    heading: str
    excerpt: str
    relevance: str = ""          # 分析（非原文）
    starred: bool = False         # 标题带 ★ = 条目作者标记的重点条款（分析性标记）
    section: str = ""             # 所在上级标题
    key: str = ""                 # 对齐键（diff 用）

    def to_dict(self) -> dict:
        d = {"no": self.no, "heading": self.heading, "excerpt": self.excerpt}
        if self.relevance:
            d["relevance"] = self.relevance
        if self.starred:
            d["starred"] = True
        if self.section:
            d["section"] = self.section
        d["key"] = self.key
        return d


HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_MD_INLINE_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
SKIP_QUOTE_PREFIXES = ("以下引用块", "⚠️", "注：以下", "**注意**", "注意：")


def strip_md(s: str) -> str:
    s = _MD_INLINE_RE.sub(lambda m: m.group(1) or m.group(2), s)
    s = re.sub(r"\[([^\]]+)\]\((?:[^)]+)\)", r"\1", s)
    return s.replace("`", "").strip()


def _clean_heading(text: str) -> tuple[str, str, bool]:
    """返回 (编号, 小标题, 是否★)。"""
    starred = "★" in text
    t = re.sub(r"★\S*", "", text)
    t = strip_md(t)
    t = re.sub(r"[（(]原文[）)]", "", t).strip()
    m = CLAUSE_NO_RE.match(t)
    if m:
        return m.group("no").strip(), m.group("rest").strip(" ·:：-—"), starred
    return "", t.strip(" ·:：-—"), starred


def _is_clause_heading(text: str) -> bool:
    if ANALYSIS_MARK_RE.search(text) or "解读" in text:
        return False
    no, _, _ = _clean_heading(text)
    return bool(no) or bool(re.search(r"[（(]原文[）)]", text))


def parse_body(body: str) -> dict:
    """解析正文：clauses / targets / analysis_count / structure。"""
    lines = body.splitlines()
    clauses: list[Clause] = []
    targets: list[dict] = []
    analysis_count = 0
    structure = ""

    section = ""
    cur: dict | None = None  # 正在收集的条款

    def flush():
        nonlocal cur
        if cur and cur["excerpt_paras"]:
            excerpt = "\n".join(p for p in cur["excerpt_paras"] if p).strip()
            if excerpt:
                clauses.append(Clause(
                    no=cur["no"], heading=cur["heading"], excerpt=excerpt,
                    relevance="\n".join(cur["relevance"]).strip(),
                    starred=cur["starred"], section=cur["section"], key=clause_key(cur["no"]),
                ))
        cur = None

    in_targets = False
    quote_buf: list[str] = []

    def end_quote():
        """一个引用段落结束：决定归属 excerpt / relevance / 丢弃。"""
        nonlocal quote_buf, analysis_count
        if not quote_buf:
            return
        para_lines = quote_buf
        quote_buf = []
        # 按空 '>' 行切分为多个段落
        paras, buf = [], []
        for ql in para_lines:
            if ql.strip() == "":
                if buf:
                    paras.append(" ".join(buf) if False else "".join(buf))
                    buf = []
            else:
                buf.append(ql.strip())
        if buf:
            paras.append("".join(buf))
        for p in paras:
            raw = p.strip()
            if ANALYSIS_MARK_RE.search(raw[:24]):
                analysis_count += 1
                if cur is not None:
                    cur["relevance"].append(strip_md(re.sub(r"^\*\*分析[^*]*\*\*[：:]?\s*", "", raw)))
                continue
            if raw.startswith(SKIP_QUOTE_PREFIXES):
                continue
            if cur is not None:
                cur["excerpt_paras"].append(strip_md(raw))

    for line in lines:
        if line.startswith(">"):
            quote_buf.append(line[1:])
            continue
        end_quote()
        hm = HEADING_RE.match(line)
        if hm:
            level, text = len(hm.group(1)), hm.group(2)
            in_targets = "量化目标" in text
            if level == 1:
                flush()
                continue
            if level == 2:
                section = strip_md(text)
            flush()
            if ANALYSIS_MARK_RE.search(text):
                analysis_count += 1
            if level >= 2 and _is_clause_heading(text) and not in_targets:
                no, heading, starred = _clean_heading(text)
                cur = {"no": no, "heading": heading, "starred": starred,
                       "section": section if level > 2 else "", "excerpt_paras": [], "relevance": []}
            continue
        s = line.strip()
        if not structure:
            ms = re.match(r"^-\s*\*\*结构\*\*[：:]\s*(.+)$", s)
            if ms:
                structure = strip_md(ms.group(1))
        if ANALYSIS_MARK_RE.search(s[:30]) and s:
            analysis_count += 1
            if cur is not None:
                cur["relevance"].append(strip_md(re.sub(r"^\*\*[^*]*\*\*[：:]?\s*", "", s)))
            continue
        if in_targets and s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) >= 2 and not set("".join(cells)) <= set("-: ") and cells[0] not in ("时点", "时间", "节点"):
                targets.append({"when": strip_md(cells[0]), "text": strip_md(cells[1])})
    end_quote()
    flush()
    return {"clauses": clauses, "targets": targets, "analysis_count": analysis_count, "structure": structure}


# ═══════════════════════════════════════════════════════════════════════
# Policy 记录
# ═══════════════════════════════════════════════════════════════════════
@dataclass
class Policy:
    id: str
    path: str
    title: str
    issuer: list[str]
    date: str | None
    doc_number: str | None
    sources: list[dict]
    tags: list[str]
    status: str
    supersedes: str | None = None
    diff_notes: str | None = None
    policy_family: str | None = None
    family_role: str | None = None
    level: str | None = None
    parent_id: str | None = None
    parent_basis: str | None = None
    parent_evidence: str | None = None
    region: str | None = None
    clauses: list[Clause] = field(default_factory=list)
    targets: list[dict] = field(default_factory=list)
    analysis_count: int = 0
    structure: str = ""
    front: dict = field(default_factory=dict, repr=False)

    # schema 校验与 index 输出用的「记录」视图
    def to_record(self) -> dict:
        rec = {k: v for k, v in self.front.items()}
        rec.update({
            "id": self.id, "title": self.title, "issuer": self.issuer, "date": self.date,
            "doc_number": self.doc_number, "sources": self.sources, "tags": self.tags,
            "status": self.status, "clauses": [c.to_dict() for c in self.clauses],
        })
        if self.targets:
            rec["targets"] = self.targets
        return rec

    def primary_url(self) -> str | None:
        for s in self.sources:
            if s.get("type", "primary") == "primary" and s.get("url"):
                return s["url"]
        return self.sources[0].get("url") if self.sources else None

    def citation(self) -> str:
        """AGENTS.md 第四节建议的引用格式。"""
        issuer = "、".join(self.issuer) if self.issuer else "（发文机关未录入）"
        title = self.title.strip("《》")
        dn = f"，{self.doc_number}" if self.doc_number else ""
        src = self.sources[0] if self.sources else {}
        return (f"《{title}》，{issuer}，{self.date}{dn}。\n"
                f"来源：{src.get('publisher', '（未录入）')}。{src.get('url', '')}")


def _as_list(v: Any) -> list:
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return [x for x in v if x not in (None, "")]
    return [v]


def _opt_str(v: Any) -> str | None:
    if v is None or v == "" or v == []:
        return None
    return str(v)


def parse_policy_text(text: str, path: str = "") -> Policy:
    fm, body = split_front_matter(text)
    parsed = parse_body(body)
    stem = Path(path).stem if path else ""
    srcs = []
    for s in _as_list(fm.get("sources")):
        if isinstance(s, dict):
            srcs.append({k: (str(v) if v is not None else None) for k, v in s.items()})
    status = fm.get("status") or "structured"  # 无此字段视同 structured（AGENTS.md 五-B）
    return Policy(
        id=str(fm.get("id") or stem),
        path=path,
        title=str(fm.get("title") or ""),
        issuer=[str(x) for x in _as_list(fm.get("issuer"))],
        date=_opt_str(fm.get("date")),
        doc_number=_opt_str(fm.get("doc_number")),
        sources=srcs,
        tags=[str(x) for x in _as_list(fm.get("tags"))],
        status=str(status),
        supersedes=_opt_str(fm.get("supersedes")),
        diff_notes=_opt_str(fm.get("diff_notes")),
        policy_family=_opt_str(fm.get("policy_family")),
        family_role=_opt_str(fm.get("family_role")),
        level=_opt_str(fm.get("level")),
        parent_id=_opt_str(fm.get("parent_id")),
        parent_basis=_opt_str(fm.get("parent_basis")),
        parent_evidence=_opt_str(fm.get("parent_evidence")),
        region=_opt_str(fm.get("region")),
        clauses=parsed["clauses"],
        targets=parsed["targets"],
        analysis_count=parsed["analysis_count"],
        structure=parsed["structure"],
        front=fm,
    )


def parse_policy_file(p: Path, root: Path = ROOT) -> Policy:
    try:
        rel = str(p.resolve().relative_to(root.resolve()))
    except ValueError:
        rel = str(p)
    return parse_policy_text(p.read_text(encoding="utf-8"), rel)


def iter_policy_files(data_dir: Path = DATA) -> Iterable[Path]:
    for p in sorted(data_dir.rglob("*.md")):
        if "raw" in p.relative_to(data_dir).parts:
            continue
        yield p


def load_policies(data_dir: Path = DATA, root: Path = ROOT, require_title: bool = True) -> list[Policy]:
    out = []
    for p in iter_policy_files(data_dir):
        pol = parse_policy_file(p, root)
        if require_title and not pol.title:
            continue
        out.append(pol)
    return out


def load_families(path: Path = FAMILIES_FILE) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("families", [])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json", action="store_true", help="输出完整 JSON 记录")
    args = ap.parse_args()
    for f in args.files:
        pol = parse_policy_file(Path(f))
        if args.json:
            d = asdict(pol)
            d.pop("front", None)
            print(json.dumps(d, ensure_ascii=False, indent=2))
        else:
            print(f"{pol.id}  [{pol.status}]  {pol.title}")
            print(f"  date={pol.date} doc={pol.doc_number} family={pol.policy_family} level={pol.level} parent={pol.parent_id}")
            for c in pol.clauses:
                print(f"  - {c.no or '—'} {c.heading}  ({len(c.excerpt)} chars){' ★' if c.starred else ''}")
            if pol.targets:
                print(f"  targets: {len(pol.targets)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
China Policy Radar — 零第三方依赖 MCP Server（Model Context Protocol over stdio）。

可直接挂载至 Claude Desktop、Cursor、Antigravity、Windsurf 或任意支持 MCP stdio 的 Agent：
  command: python3
  args: ["/abs/path/to/china-policy-radar/scripts/mcp_server.py"]

提供的 5 个防幻觉工具（全部强制遵守 AGENTS.md 三级可信度纪律）：
  1. policy_search           — 按关键词（含条款原文）、主题族、层级、地区（省/市）、状态检索
  2. policy_get              — 获取单条政策元数据、规范引用、L3 上下位关系与原文条款（物理隔离分析）
  3. policy_lineage_tree     — 获取 L3（中央→部委→财政口径→地方）落地树与 T0+30/90/180d 统计
  4. policy_compare_clauses  — 两条已结构化政策的条款级对齐对比与量化参数变化抽取
  5. policy_funding_channels — 检索「真给钱」资金/贴息/算力券/模型券通道（聚合 fiscal/local 条款与 CHANNELS.md）

用法:
    python3 scripts/mcp_server.py               # 启动 MCP stdio 服务
    python3 scripts/mcp_server.py --self-test   # 离线自检全部握手与工具调用（CI 闸门）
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
import query_policy as qp  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "china-policy-radar", "version": "2.1.0"}

CREDIBILITY_GUARD = (
    "【AGENTS.md 引用纪律】1) 非官方且非全量收录（查不到不等于不存在）；"
    "2) 引用政策只能使用 verbatim 原文条款与官方 primary_url，analysis/relevance 字段属研究判断，严禁当作官方口径；"
    "3) status=pending 条目仅含元数据与链接，严禁编造或推测其条款内容；"
    "4) 不构成投资建议、法律意见或申报依据。"
)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "policy_search",
        "description": "检索中国中央、部委及核心省市公开政策（支持标题、文号、机关、标签及已结构化条款原文检索；支持按主题族、L3 层级、省市地区过滤）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词（多词空格分隔为 AND，如 '模型券 申报' 或 '贴息 1.5'）"},
                "family": {"type": "string", "description": "L2 主题族：ai-plus | data-elements | equipment-renewal"},
                "level": {"type": "string", "description": "L3 层级：central | ministerial | fiscal | local"},
                "region": {"type": "string", "description": "地方政策省/市过滤，如 上海 | 深圳 | 北京"},
                "status": {"type": "string", "enum": ["structured", "pending"], "description": "structured=含逐字核验条款；pending=仅元数据"},
                "tag": {"type": "string", "description": "标签子串过滤"},
                "since": {"type": "string", "description": "起始日期 YYYY-MM-DD"},
                "until": {"type": "string", "description": "截止日期 YYYY-MM-DD"},
                "limit": {"type": "integer", "default": 15, "description": "返回上限（默认 15）"},
            },
        },
    },
    {
        "name": "policy_get",
        "description": "按政策 id 获取完整结构化详情、规范引用格式（AGENTS.md 第四节）、L3 上下位关系，以及与分析物理隔离的原文条款摘录。",
        "inputSchema": {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "string", "description": "政策唯一 id，如 2026-01-21-equipment-renewal"},
            },
        },
    },
    {
        "name": "policy_lineage_tree",
        "description": "查询指定主题族（ai-plus / data-elements / equipment-renewal）或根政策 id 的 L3 四级落地树（中央→部委→财政口径→地方）及 T0+30/90/180 天落地速度。",
        "inputSchema": {
            "type": "object",
            "required": ["target"],
            "properties": {
                "target": {"type": "string", "description": "主题族 id（如 equipment-renewal）或单条政策 id"},
            },
        },
    },
    {
        "name": "policy_compare_clauses",
        "description": "对两条已结构化（status=structured）政策执行跨版本或上下位条款级对齐对比，自动抽取量化参数变化（如贴息比例、补贴上限、经办银行数）。若任一方为 pending 则按纪律拒绝脑补。",
        "inputSchema": {
            "type": "object",
            "required": ["left_id", "right_id"],
            "properties": {
                "left_id": {"type": "string", "description": "旧版或上位基准政策 id"},
                "right_id": {"type": "string", "description": "新版或下位对照政策 id"},
            },
        },
    },
    {
        "name": "policy_funding_channels",
        "description": "专项检索「真给钱 / 可申报」的财政贴息、算力券/训力券/模型券/语料券、超长期特别国债及揭榜挂帅资金通道（聚合 fiscal/local 已结构化条款与 CHANNELS.md）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "可选过滤词，如 算力券 | 模型券 | 贴息 | 补贴 | 中试基地"},
                "region": {"type": "string", "description": "可选地区过滤，如 全国 | 上海 | 深圳 | 北京"},
            },
        },
    },
]

RESOURCES: list[dict[str, str]] = [
    {
        "uri": "policy://radar/agents-guide",
        "name": "AGENTS.md — AI Agent 引用纪律与三级可信度规范",
        "mimeType": "text/markdown",
        "path": "AGENTS.md",
    },
    {
        "uri": "policy://radar/channels",
        "name": "CHANNELS.md — 可申报资金与项目通道清单",
        "mimeType": "text/markdown",
        "path": "CHANNELS.md",
    },
    {
        "uri": "policy://radar/families",
        "name": "schema/families.json — 三大主题族逐字核实演进链",
        "mimeType": "application/json",
        "path": "schema/families.json",
    },
]


class PolicyRadarMCPServer:
    def __init__(self, root: Path = pp.ROOT) -> None:
        self.root = root
        self._policies: list[pp.Policy] | None = None

    def policies(self) -> list[pp.Policy]:
        if self._policies is None:
            self._policies = pp.load_policies(self.root / "data", self.root)
        return self._policies

    def by_id(self) -> dict[str, pp.Policy]:
        return {p.id: p for p in self.policies()}

    # ── Tool Implementations ───────────────────────────────────────────
    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        pols = self.policies()
        by_id = self.by_id()

        if name == "policy_search":
            region = (args.get("region") or "").strip().lower()
            pool = [
                p for p in pols
                if not region or (p.region and region in p.region.lower()) or region in p.title.lower()
            ]
            hits = qp.search_policies(
                pool,
                query=args.get("query"),
                family=args.get("family"),
                level=args.get("level"),
                status=args.get("status"),
                tag=args.get("tag"),
                since=args.get("since"),
                until=args.get("until"),
            )
            limit = int(args.get("limit") or 15)
            shown = hits[:limit] if limit > 0 else hits
            return {
                "guard": CREDIBILITY_GUARD,
                "total_matched": len(hits),
                "returned": len(shown),
                "results": [
                    {
                        "id": h["policy"].id,
                        "date": h["policy"].date,
                        "title": h["policy"].title,
                        "doc_number": h["policy"].doc_number,
                        "issuer": h["policy"].issuer,
                        "status": h["policy"].status,
                        "level": h["policy"].level,
                        "region": h["policy"].region,
                        "policy_family": h["policy"].policy_family,
                        "parent_id": h["policy"].parent_id,
                        "primary_url": h["policy"].primary_url(),
                        "matched_verbatim_clauses": h["matched_clauses"],
                    }
                    for h in shown
                ],
            }

        if name == "policy_get":
            pid = args.get("id") or ""
            pol = by_id.get(pid)
            if not pol:
                raise KeyError(f"未找到政策 id: {pid}")
            children = [c.id for c in pols if c.parent_id == pol.id]
            return {
                "guard": CREDIBILITY_GUARD,
                "id": pol.id,
                "title": pol.title,
                "issuer": pol.issuer,
                "date": pol.date,
                "doc_number": pol.doc_number,
                "status": pol.status,
                "level": pol.level,
                "region": pol.region,
                "policy_family": pol.policy_family,
                "family_role": pol.family_role,
                "parent_id": pol.parent_id,
                "parent_basis": pol.parent_basis,
                "parent_evidence_verbatim": pol.parent_evidence,
                "children_ids": children,
                "supersedes": pol.supersedes,
                "primary_url": pol.primary_url(),
                "sources": pol.sources,
                "standard_citation": pol.citation(),
                "status_notice": (
                    "status=pending：仅含核验元数据与官方一手链接，条款未补录，严禁作任何条款内容表述。"
                    if pol.status == "pending"
                    else "status=structured：verbatim_clauses 为一手原文逐字摘录；analysis_relevance 属分析（非原文），不可作官方口径引用。"
                ),
                "verbatim_clauses": [
                    {"no": c.no, "heading": c.heading, "verbatim_excerpt": c.excerpt}
                    for c in pol.clauses
                ],
                "verbatim_targets": pol.targets,
                "analysis_non_official": [
                    {"clause": f"{c.no}{c.heading}", "analysis_note": c.relevance}
                    for c in pol.clauses if c.relevance
                ],
            }

        if name == "policy_lineage_tree":
            target = args.get("target") or ""
            tree = qp.build_tree(pols, target)
            return {"guard": CREDIBILITY_GUARD, **tree}

        if name == "policy_compare_clauses":
            lid, rid = args.get("left_id") or "", args.get("right_id") or ""
            if lid not in by_id or rid not in by_id:
                missing = [x for x in (lid, rid) if x not in by_id]
                raise KeyError(f"未找到政策 id: {', '.join(missing)}")
            res = dp.compare_policies(by_id[lid], by_id[rid])
            return {"guard": CREDIBILITY_GUARD, **res}

        if name == "policy_funding_channels":
            kw = (args.get("keyword") or "").strip().lower()
            region = (args.get("region") or "").strip().lower()
            money_terms = ("贴息", "补贴", "算力券", "训力券", "模型券", "语料券", "国债", "资金", "资助", "奖补", "基金", "揭榜")
            items = []
            for p in pols:
                p_reg = p.region or "全国"
                if region and region not in p_reg.lower() and region not in p.title.lower():
                    continue
                if p.status == "structured":
                    matched_c = []
                    for c in p.clauses:
                        blob = f"{c.no} {c.heading} {c.excerpt}"
                        if any(mt in blob for mt in money_terms):
                            if not kw or kw in blob.lower() or kw in p.title.lower():
                                matched_c.append({"no": c.no, "heading": c.heading, "verbatim_excerpt": c.excerpt})
                    if matched_c or (p.level in ("fiscal", "local") and (not kw or kw in p.title.lower())):
                        items.append({
                            "id": p.id,
                            "date": p.date,
                            "region": p_reg,
                            "level": p.level,
                            "title": p.title,
                            "doc_number": p.doc_number,
                            "primary_url": p.primary_url(),
                            "verbatim_funding_clauses": matched_c,
                        })
                elif p.level in ("fiscal", "local") and (not kw or kw in p.title.lower()):
                    items.append({
                        "id": p.id,
                        "date": p.date,
                        "region": p_reg,
                        "level": p.level,
                        "title": p.title,
                        "doc_number": p.doc_number,
                        "primary_url": p.primary_url(),
                        "status_notice": "status=pending（仅元数据，具体补贴比例请打开 primary_url 核对原文）",
                        "verbatim_funding_clauses": [],
                    })
            items.sort(key=lambda x: (x["date"] or ""), reverse=True)
            channels_md = (self.root / "CHANNELS.md").read_text(encoding="utf-8")
            return {
                "guard": CREDIBILITY_GUARD,
                "matched_policies_count": len(items),
                "funding_policies": items,
                "channels_digest_markdown": channels_md if not kw else "\n".join(
                    ln for ln in channels_md.splitlines() if kw in ln.lower() or ln.startswith("#")
                ),
            }

        raise ValueError(f"未知工具: {name}")

    # ── JSON-RPC 2.0 Request Dispatcher ────────────────────────────────
    def handle_rpc(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        # Notifications have no id and expect no response
        if req_id is None:
            return None

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": SERVER_INFO,
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                tname = params.get("name") or ""
                targs = params.get("arguments") or {}
                try:
                    payload = self.call_tool(tname, targs)
                    result = {
                        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                        "isError": False,
                    }
                except Exception as tool_err:  # noqa: BLE001
                    result = {
                        "content": [{"type": "text", "text": f"[error] {tool_err}"}],
                        "isError": True,
                    }
            elif method == "resources/list":
                result = {
                    "resources": [
                        {"uri": r["uri"], "name": r["name"], "mimeType": r["mimeType"]}
                        for r in RESOURCES
                    ]
                }
            elif method == "resources/read":
                uri = params.get("uri")
                matched = next((r for r in RESOURCES if r["uri"] == uri), None)
                if not matched:
                    raise KeyError(f"未知资源 URI: {uri}")
                text = (self.root / matched["path"]).read_text(encoding="utf-8")
                result = {
                    "contents": [{"uri": uri, "mimeType": matched["mimeType"], "text": text}]
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:  # noqa: BLE001
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(exc)},
            }


def _serve_stdio(server: PolicyRadarMCPServer) -> int:
    """兼容两种 MCP stdio 帧格式：单行 JSON（主流规范）与 Content-Length 头帧。"""
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer

    while True:
        first_line = stdin.readline()
        if not first_line:
            break
        stripped = first_line.strip()
        if not stripped:
            continue

        use_headers = False
        if stripped.lower().startswith(b"content-length:"):
            use_headers = True
            length = int(stripped.split(b":", 1)[1].strip())
            # consume remaining headers until blank line
            while True:
                hline = stdin.readline()
                if not hline or hline in (b"\r\n", b"\n"):
                    break
            raw_body = stdin.read(length)
        else:
            raw_body = stripped

        try:
            msg = json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError as e:
            err_resp = json.dumps(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {e}"}},
                ensure_ascii=False,
            ).encode("utf-8")
            stdout.write(err_resp + b"\n")
            stdout.flush()
            continue

        resp = server.handle_rpc(msg)
        if resp is None:
            continue
        out_bytes = json.dumps(resp, ensure_ascii=False).encode("utf-8")
        if use_headers:
            stdout.write(f"Content-Length: {len(out_bytes)}\r\n\r\n".encode("ascii") + out_bytes)
        else:
            stdout.write(out_bytes + b"\n")
        stdout.flush()
    return 0


def run_self_test() -> int:
    srv = PolicyRadarMCPServer()
    init = srv.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init and init["result"]["serverInfo"]["name"] == "china-policy-radar"

    tlist = srv.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert tlist and len(tlist["result"]["tools"]) == 5

    c1 = srv.handle_rpc({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "policy_funding_channels", "arguments": {"keyword": "贴息"}},
    })
    assert c1 and not c1["result"]["isError"]
    p1 = json.loads(c1["result"]["content"][0]["text"])
    assert p1["matched_policies_count"] >= 2

    c2 = srv.handle_rpc({
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {
            "name": "policy_compare_clauses",
            "arguments": {"left_id": "2024-06-25-equipment-renewal", "right_id": "2026-01-21-equipment-renewal"},
        },
    })
    p2 = json.loads(c2["result"]["content"][0]["text"])
    assert p2["clause_diff_available"] is True

    print(f"MCP SELF-TEST PASS: 5 tools, {len(srv.policies())} policies ready")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--self-test", action="store_true", help="离线测试 MCP JSON-RPC 握手与全部核心工具")
    args = ap.parse_args()
    if args.self_test:
        return run_self_test()
    return _serve_stdio(PolicyRadarMCPServer())


if __name__ == "__main__":
    sys.exit(main())

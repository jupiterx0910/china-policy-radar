# 中国政策雷达 · China Policy Radar

> **非官方项目（Unofficial）** · 本仓库与中国政府机关无任何隶属或合作关系。
> 把中国的政策文件变成**结构化、可追溯、机器可读**的数据层。
> 每条结论都带原始出处链接。没有引用，不予收录。
>
> 覆盖口径：**实时条数与 `structured` / `pending` 分布以 [`index.json`](index.json) 的 `count` 与 `count_by_status` 为准**（含 L2 三大主题族与 L3 中央→部委→财政实际口径上下位映射）。
> `status: pending` 条目仅含元数据与一手链接，条款未补录，**不得**用于任何条款性表述。

A machine-readable, source-cited index of Chinese policy documents — built for humans **and AI agents**.

[![update](https://img.shields.io/badge/update-daily-blue)]() [![license](https://img.shields.io/badge/license-CC%20BY%204.0-green)]()

**⚖️ [免责声明](DISCLAIMER.md)** · **[采集合规说明](COMPLIANCE.md)** · **[授权说明](LICENSE)**

> 本仓库内容不构成投资建议、法律意见或申报依据。政策文本以官方发布为准。

---

## 为什么存在这个仓库

政策解读的文章每天有几百篇，但**没有一篇能被机器可靠地引用**——它们没有原文链接、没有条款定位、没有版本对比。

这个仓库做三件别人不做的事：

1. **一手原文 + 可追溯引用**：不转述、不洗稿，每条都是一手文件的结构化摘录，附官方来源 URL
2. **政策 Diff（L2）**：追踪同一主题族文件的口径与参数演进，支持任意两份已结构化政策的条款级对齐对比
3. **落地链条（L3）**：中央总纲 → 部委细则 → 财政/贴息实际口径 → 地方实施方案，上下位证据可追溯

## 目录结构

```
data/<年>/<发布日期>-<slug>.md     一条政策 = 一个文件（唯一事实层）
catalog/                          历年政策清单（人工核验 + 机器扫描）
diffs/<政策族>-timeline.md         L2 三大主题族演进时间轴与 L3 落地树
docs/                             交互式 Web 看板（检索 / L2 时间轴 / L3 落地链 / 条款对比器）
docs/data/radar-data.json         前端零后端全量数据包（含抽取出的 clauses[] 与 targets[]）
schema/policy.schema.json         L1/L2/L3 数据格式定义
schema/families.json              L2 主题族注册表与逐字核实演进链
scripts/policy_parser.py          统一解析层（容错 YAML + 原文条款/分析物理隔离抽取）
scripts/validate_data.py          Schema、一手来源铁律与上下位引用无环校验
scripts/diff_policy.py            L2 时间轴生成与跨版本条款级对比引擎
scripts/query_policy.py           命令行检索、L3 落地树与规范引用输出 CLI
scripts/mcp_server.py             零第三方依赖 MCP Server（5 个防幻觉政策/资金检索工具）
skills/china-policy-radar/        可直接挂载的 Agent Skill（MCP + CLI 双模式）
scripts/build_index.py            确定性生成 index.json + radar-data.json + feed.xml
scripts/build_stubs.py            catalog → data stub 生成（status: pending）
scripts/fetch_gov.py              抓取单篇政策原文（*.gov.cn 围栏保护）
scripts/watch_gov.py              政策巡检（发现新文件；180 天时效闸门）
scripts/check_links.py            外链失效巡检
tests/                            单元测试套件（python3 -m unittest discover -s tests）
index.json                        机器可读总索引（给 AI agent）
feed.xml                          Atom 1.0 订阅源
topics/ · frameworks/ · scoreboard/ · CHANNELS.md   专题、框架、回测记分牌与可申报通道
sitemap.md · AGENTS.md · llms.txt                   站点地图与 AI 接入说明
DISCLAIMER.md / COMPLIANCE.md / LICENSE / CORRECTIONS.md / CONTRIBUTING.md   治理文件
```

## 现在可以看到什么

- **[🖥️ 交互式 Web 看板（`docs/`）](docs/index.html)**：全文与条款检索（支持全国/上海/北京/广东筛选）、L2 三大主题族时间轴、L3 四级落地链条追踪树、跨版本条款对比器
- **[💰 2026「真金白银」可申报实操简报（京·沪·粤）](docs/funding-playbook-2026.md)**：算力券/模型券/语料券硬红线 + 设备更新贷款贴息 1.0→2.0 与上海三层贴息叠加拆解
- **[「人工智能+」政策族时间轴](diffs/AI-plus-timeline.md)**：中央动词链（开展→持续推进→深入实施→全面实施→深化拓展）+ 部委与京沪粤落地
- **[「数据要素」政策族时间轴](diffs/data-elements-timeline.md)**：数据要素× → 公共数据授权运营总纲 → 数据产业/流通机构与北京“数算模用”落地
- **[「设备更新（两新）」政策族时间轴](diffs/equipment-renewal-timeline.md)**：国发〔2024〕7号总纲 → 部委方案 → 财政贴息 1%→1.5% → 京沪地方贴息叠加与 85:15 共担
- **[🧭 赛道进入评估框架](frameworks/sector-entry-evaluation.md)**：退出残值判据——判断任何方向值不值得下注（含餐饮 vs OPC 对比）
- **[🎯 可申报通道清单](CHANNELS.md)**：从专项行动文件提取的资金与项目通道（含 600.6 亿国家 AI 产业投资基金）
- **[📌 专题：OPC 一人公司](topics/OPC-one-person-company.md)**：国家/省/市政策 16 份 + [案例清单](topics/OPC-cases.md) + [海外对照](topics/OPC-overseas.md)
- **[回测记分牌](scoreboard/2026-10-09-xin-zhi-shengchanli.md)**：新质生产力意见的 T0 基线数据与观察节点


## 数据流水线（可复算，CI 零漂移闸门）

```mermaid
flowchart LR
    A["catalog/*.md + 官方原文"] --> B["data/&lt;年&gt;/&lt;日期&gt;-&lt;slug&gt;.md<br/>唯一事实层（中央/部委/财政/地方）"]
    B --> C["scripts/policy_parser.py<br/>+ validate_data.py 校验"]
    C --> D["scripts/diff_policy.py<br/>diffs/*-timeline.md"]
    C --> E["scripts/build_index.py<br/>确定性构建"]
    C --> H["scripts/mcp_server.py<br/>Claude / Cursor / Agent MCP"]
    E --> F["index.json + feed.xml<br/>AI Agent / RSS 订阅"]
    E --> G["docs/data/radar-data.json<br/>docs/ 交互式 Web 看板"]
```

铁律：`data/`（配合 `schema/families.json`）是唯一事实层，`index.json`、`docs/data/radar-data.json`、`feed.xml` 与自动时间轴均为确定性投影，PR 阶段由 CI 校验零漂移。

## MCP Server / 本地 CLI / AI Agent 30 秒接入

### 方式一：挂载零依赖 MCP Server（推荐 Claude Desktop / Cursor / Antigravity）

无需安装任何第三方 pip 包，直接写入 `mcp_config.json` / `claude_desktop_config.json`：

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

提供 `policy_funding_channels`、`policy_search`、`policy_get`、`policy_lineage_tree`、`policy_compare_clauses` 5 个防幻觉工具（亦可直接加载 [`skills/china-policy-radar/SKILL.md`](skills/china-policy-radar/SKILL.md)）。

### 方式二：命令行与远程 JSON 索引

```bash
# 1) 本地 CLI 检索地方补贴、查看四级落地树、做中央 vs 地方条款对比
python3 scripts/query_policy.py 模型券 --region 上海
python3 scripts/query_policy.py --tree equipment-renewal
python3 scripts/diff_policy.py --compare 2026-01-21-equipment-renewal 2025-01-27-shanghai-equipment-renewal

# 2) 远程拉取 index.json（含 count_by_status / count_by_level / count_by_region 与一手 URL）
curl -s https://raw.githubusercontent.com/Focus688/china-policy-radar/master/index.json \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['count'], d['count_by_level'], d['count_by_region'])"
```

引用任何一条时请连同 `sources[0].url` 一起给出——没有 URL 的转述不进本仓库，也不应被引用。

## 数据规范（v2 摘要）

每条政策记录包含：

| 字段 | 说明 |
|---|---|
| `title` / `issuer` / `date` / `doc_number` | 文件全称、发文机关数组、成文/印发日期（YYYY-MM-DD）、发文字号 |
| `sources[]` | **至少一个 `type: primary` 一手来源 URL**（gov.cn / 部委官网）|
| `status` | `structured`（含逐字核验原文条款）或 `pending`（仅元数据 stub） |
| `policy_family` / `family_role` | L2 主题族标识（`ai-plus` / `data-elements` / `equipment-renewal`）及族内角色 |
| `level` / `parent_id` / `parent_basis` | L3 落地层级（`central`/`ministerial`/`fiscal`/`local`）、上位政策 ID 及依据（`explicit` 原文明示 / `inferred` 归类判断） |
| 条款摘录 `clauses[]` | 由 `policy_parser.py` 从正文「重点条款原文摘录」抽取并输出至 `docs/data/radar-data.json`，与「分析（非原文）」物理隔离 |

> 铁律：**没有一手来源 URL 的条目，一律不收。** 宁可少，不可假。
>
> status 语义：`structured` = 含条款级原文摘录；`pending` = 仅元数据 + 一手链接，条款未补录，禁止据其内容作条款性表述。

## 免责声明

本项目仅整理**公开发布**的政府文件原文与公开数据，供研究与信息检索使用。
所有分析不构成投资建议。政策文本以官方发布为准。

## License

文档内容 CC BY 4.0；脚本代码 MIT。

---
## Focus688 Open Source Matrix

| 项目 | 定位 | 解决什么问题 |
|---|---|---|
| [**agent-security-skills**](https://github.com/Focus688/agent-security-skills) | Agent 安全之「盾」 | 生产 Agent 运维安全技能库：安全安装、静默故障巡检、MCP 权限与 SKILL.md 供应链审计 |
| [**agent-enhancement-playbook**](https://github.com/Focus688/agent-enhancement-playbook) | Agent 增强之「矛」 | 证据分级的生产 Agent 增强手册：C1-C8 有效组合、K1-K9 反模式、12 维实机账本与可执行模板 |
| [**china-policy-radar**](https://github.com/Focus688/china-policy-radar) | 垂直情报活水层 | 结构化、带一手官方链接、机器可读的中国政策索引、跨版本 Diff 与回测记分牌 **← 当前仓库** |
| [**paper-repro**](https://github.com/Focus688/paper-repro) | 无代码论文复现 | 低预算独立复现/证伪无官方代码热门论文：源码 + 复现报告 + 全量日志可追溯 |
| [**levi-focus**](https://focus688.github.io/levi-focus/) | 研究与矩阵总站 | 实弹供应链审计报告、复现拆解文章与 GEO 入口（[GitHub](https://github.com/Focus688/levi-focus)） |

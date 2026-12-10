/* China Policy Radar v2 — Static Interactive Dashboard (Zero-Backend) */
(function () {
  "use strict";

  const state = {
    data: null,
    byId: new Map(),
    familiesById: new Map(),
    tab: "search",
    query: "",
    familyFilter: "",
    levelFilter: "",
    regionFilter: "",
    statusFilter: "",
    yearFilter: "",
    tagFilter: "",
    timelineFamily: "ai-plus",
    lineageFamily: "equipment-renewal",
    compareLeft: "2024-06-25-equipment-renewal",
    compareRight: "2026-01-21-equipment-renewal",
    compareDiffOnly: false,
    showAnalysisInCompare: true,
  };

  function esc(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function highlightText(text, terms) {
    const safe = esc(text || "");
    if (!terms || !terms.length) return safe;
    let out = safe;
    for (const rawTerm of terms) {
      const t = esc(rawTerm).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      if (!t) continue;
      out = out.replace(new RegExp(`(${t})`, "gi"), "<mark>$1</mark>");
    }
    return out;
  }

  function levelBadge(level, label) {
    const lvl = level || "ministerial";
    const txt = label || ({ central: "中央", ministerial: "部委", fiscal: "财政口径", local: "地方" }[lvl] || lvl);
    return `<span class="badge badge-level-${esc(lvl)}">${esc(txt)}</span>`;
  }

  function statusBadge(status, clauseCount) {
    if (status === "structured") {
      const suffix = typeof clauseCount === "number" ? ` · ${clauseCount} 条款` : "";
      return `<span class="badge badge-status-structured">已结构化${esc(suffix)}</span>`;
    }
    return `<span class="badge badge-status-pending" title="仅含核验元数据与官方一手链接，条款未补录">待补录 stub</span>`;
  }

  function familyName(fid) {
    if (!fid) return "";
    const f = state.familiesById.get(fid);
    return f ? (f.short_name || f.name) : fid;
  }

  // ── Clause Alignment & Diff Engine (mirrors scripts/diff_policy.py) ────
  function bigrams(s) {
    const clean = (s || "").replace(/[\s，。、；：？！“”‘’"'（）()《》〈〉—\-·]/g, "");
    const set = new Set();
    if (clean.length < 2) {
      if (clean) set.add(clean);
      return set;
    }
    for (let i = 0; i < clean.length - 1; i++) {
      set.add(clean.slice(i, i + 2));
    }
    return set;
  }

  function jaccard(a, b) {
    const sa = bigrams(a);
    const sb = bigrams(b);
    if (!sa.size || !sb.size) return 0;
    let inter = 0;
    for (const x of sa) if (sb.has(x)) inter++;
    return inter / (sa.size + sb.size - inter);
  }

  function clauseSimilarity(ca, cb) {
    const hSim = jaccard(ca.heading || "", cb.heading || "");
    const eSim = jaccard(ca.excerpt || "", cb.excerpt || "");
    const keyBonus = (ca.key && ca.key === cb.key && !ca.key.startsWith("raw:")) ? 0.18 : 0;
    const hSet = bigrams(ca.heading || "");
    const targetSet = bigrams((cb.heading || "") + (cb.excerpt || "").slice(0, 80));
    let shared = 0;
    for (const x of hSet) if (targetSet.has(x)) shared++;
    const termBonus = Math.min(0.2, shared * 0.05);
    return Math.min(1, 0.35 * hSim + 0.50 * eSim + keyBonus + termBonus);
  }

  // Tokenize into short Chinese phrases / numbers / punctuation for crisp visual diffs
  function tokenizeForDiff(text) {
    return (text || "").match(/\d+(?:\.\d+)?(?:%|个百分点|年|月|日|家|项|个)?|[A-Za-z0-9_]+|[\u4e00-\u9fff]|[^\s]/g) || [];
  }

  function computeInlineDiff(oldStr, newStr) {
    const a = tokenizeForDiff(oldStr);
    const b = tokenizeForDiff(newStr);
    const n = a.length;
    const m = b.length;
    // DP LCS (clauses are ~80-400 tokens so n*m <= 160,000, < 3ms in JS)
    const dp = new Uint16Array((n + 1) * (m + 1));
    const W = m + 1;
    for (let i = n - 1; i >= 0; i--) {
      for (let j = m - 1; j >= 0; j--) {
        if (a[i] === b[j]) {
          dp[i * W + j] = dp[(i + 1) * W + (j + 1)] + 1;
        } else {
          const d1 = dp[(i + 1) * W + j];
          const d2 = dp[i * W + (j + 1)];
          dp[i * W + j] = d1 >= d2 ? d1 : d2;
        }
      }
    }
    const ops = [];
    let i = 0, j = 0;
    while (i < n && j < m) {
      if (a[i] === b[j]) {
        ops.push({ op: "eq", t: a[i] });
        i++; j++;
      } else if (dp[(i + 1) * W + j] >= dp[i * W + (j + 1)]) {
        ops.push({ op: "del", t: a[i++] });
      } else {
        ops.push({ op: "ins", t: b[j++] });
      }
    }
    while (i < n) ops.push({ op: "del", t: a[i++] });
    while (j < m) ops.push({ op: "ins", t: b[j++] });

    let leftHtml = "";
    let rightHtml = "";
    for (const seg of ops) {
      if (seg.op === "eq") {
        const s = esc(seg.t);
        leftHtml += s;
        rightHtml += s;
      } else if (seg.op === "del") {
        leftHtml += `<del class="diff-del">${esc(seg.t)}</del>`;
      } else {
        rightHtml += `<ins class="diff-ins">${esc(seg.t)}</ins>`;
      }
    }
    return { leftHtml, rightHtml };
  }

  function extractNumericDeltas(oldText, newText) {
    const re = /\d+(?:\.\d+)?%|\d+(?:\.\d+)?个百分点|\d{4}年(?:\d{1,2}月(?:\d{1,2}日)?)?|\d+家|\d+项|\d+个/g;
    const oldNums = oldText.match(re) || [];
    const newNums = newText.match(re) || [];
    return {
      removed: oldNums.filter((x) => !newNums.includes(x)),
      added: newNums.filter((x) => !oldNums.includes(x)),
    };
  }

  function comparePoliciesClient(polA, polB) {
    if (polA.status !== "structured" || polB.status !== "structured") {
      const pending = [polA, polB].filter((p) => p.status !== "structured").map((p) => p.id);
      return {
        available: false,
        reason: `所选条目（${pending.join("、")}）当前为 status: pending（仅含元数据与官方一手链接，条款未补录）。按 AGENTS.md 五-B 纪律，不对未补录条目作任何条款级对比或脑补。`,
      };
    }
    const cands = [];
    polA.clauses.forEach((ca, ia) => {
      polB.clauses.forEach((cb, ib) => {
        const sim = clauseSimilarity(ca, cb);
        if (sim >= 0.20) cands.push({ sim, ia, ib });
      });
    });
    cands.sort((x, y) => y.sim - x.sim);
    const usedA = new Set();
    const usedB = new Set();
    const matched = [];
    for (const c of cands) {
      if (!usedA.has(c.ia) && !usedB.has(c.ib)) {
        usedA.add(c.ia);
        usedB.add(c.ib);
        matched.push(c);
      }
    }
    matched.sort((x, y) => x.ia - y.ia || x.ib - y.ib);

    const pairs = [];
    const counts = { modified: 0, unchanged: 0, added: 0, removed: 0 };
    for (const m of matched) {
      const ca = polA.clauses[m.ia];
      const cb = polB.clauses[m.ib];
      const same = (ca.excerpt || "").trim() === (cb.excerpt || "").trim();
      const kind = same ? "unchanged" : "modified";
      counts[kind]++;
      const diffHtml = same
        ? { leftHtml: esc(ca.excerpt), rightHtml: esc(cb.excerpt) }
        : computeInlineDiff(ca.excerpt, cb.excerpt);
      pairs.push({
        kind,
        sim: m.sim,
        left: ca,
        right: cb,
        diffHtml,
        numDelta: extractNumericDeltas(ca.excerpt, cb.excerpt),
      });
    }
    polA.clauses.forEach((ca, ia) => {
      if (!usedA.has(ia)) {
        counts.removed++;
        pairs.push({ kind: "removed", sim: 0, left: ca, right: null });
      }
    });
    polB.clauses.forEach((cb, ib) => {
      if (!usedB.has(ib)) {
        counts.added++;
        pairs.push({ kind: "added", sim: 0, left: null, right: cb });
      }
    });
    return { available: true, counts, pairs };
  }

  // ── Header & Filters Setup ─────────────────────────────────────────────
  function renderHeaderStats() {
    const st = state.data.stats;
    document.getElementById("stat-total").textContent = st.count;
    document.getElementById("stat-structured").textContent =
      `${st.count_by_status.structured || 0} / ${st.clauses_count}`;
    document.getElementById("stat-families").textContent =
      `${state.data.families.length} 族 (${Object.values(st.count_by_family).reduce((a, b) => a + b, 0)} 条)`;
    document.getElementById("stat-links").textContent = st.parent_links_count;
    document.getElementById("generated-date").textContent = state.data.generated;
  }

  function populateFilterControls() {
    const famSel = document.getElementById("filter-family");
    for (const f of state.data.families) {
      const opt = document.createElement("option");
      opt.value = f.id;
      opt.textContent = `${f.short_name || f.name} (${f.member_count})`;
      famSel.appendChild(opt);
    }
    const optNone = document.createElement("option");
    optNone.value = "__none__";
    optNone.textContent = "未归入三大主题族";
    famSel.appendChild(optNone);

    const regSel = document.getElementById("filter-region");
    const regCounts = state.data.stats.count_by_region || {};
    for (const [reg, cnt] of Object.entries(regCounts)) {
      const opt = document.createElement("option");
      opt.value = reg;
      opt.textContent = `${reg} (${cnt})`;
      regSel.appendChild(opt);
    }

    const years = Array.from(
      new Set(state.data.entries.map((e) => (e.date || "").slice(0, 4)).filter(Boolean))
    ).sort().reverse();
    const yearSel = document.getElementById("filter-year");
    for (const y of years) {
      const opt = document.createElement("option");
      opt.value = y;
      opt.textContent = `${y} 年`;
      yearSel.appendChild(opt);
    }

    const chipWrap = document.getElementById("tag-chips");
    const topTags = (state.data.tags || []).filter((t) => t !== "待分类").slice(0, 12);
    chipWrap.innerHTML = `<span style="font-size:0.8rem;color:var(--muted);">高频标签：</span>` +
      topTags.map((tg) =>
        `<button type="button" class="chip-btn${state.tagFilter === tg ? " active" : ""}" data-tag="${esc(tg)}">${esc(tg)}</button>`
      ).join("");

    chipWrap.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-tag]");
      if (!btn) return;
      const tg = btn.getAttribute("data-tag");
      state.tagFilter = state.tagFilter === tg ? "" : tg;
      chipWrap.querySelectorAll("[data-tag]").forEach((el) => {
        el.classList.toggle("active", el.getAttribute("data-tag") === state.tagFilter);
      });
      renderSearchResults();
    });
  }

  // ── View 1: Policy Search & Clause Explorer ────────────────────────────
  function renderSearchResults() {
    const q = state.query.trim().toLowerCase();
    const terms = q ? q.split(/\s+/).filter(Boolean) : [];
    const results = [];

    for (const e of state.data.entries) {
      if (state.familyFilter === "__none__" && e.policy_family) continue;
      if (state.familyFilter && state.familyFilter !== "__none__" && e.policy_family !== state.familyFilter) continue;
      if (state.levelFilter && e.level !== state.levelFilter) continue;
      if (state.regionFilter === "__national__" && e.region) continue;
      if (state.regionFilter && state.regionFilter !== "__national__" && e.region !== state.regionFilter) continue;
      if (state.statusFilter && e.status !== state.statusFilter) continue;
      if (state.yearFilter && !(e.date || "").startsWith(state.yearFilter)) continue;
      if (state.tagFilter && !(e.tags || []).includes(state.tagFilter)) continue;

      let score = 0;
      const clauseHits = [];
      if (terms.length) {
        const metaBlob = [
          e.id, e.title, e.doc_number || "", (e.issuer || []).join(" "),
          (e.tags || []).join(" "), e.policy_family || "", e.region || "",
        ].join(" ").toLowerCase();
        const clauseBlob = (e.clauses || []).map((c) => `${c.no} ${c.heading} ${c.excerpt}`).join(" ").toLowerCase();
        const targetBlob = (e.targets || []).map((t) => `${t.when} ${t.text}`).join(" ").toLowerCase();
        const allBlob = `${metaBlob} ${clauseBlob} ${targetBlob}`;
        if (!terms.every((t) => allBlob.includes(t))) continue;

        for (const t of terms) {
          if (e.title.toLowerCase().includes(t)) score += 10;
          if ((e.doc_number || "").toLowerCase().includes(t)) score += 12;
          if ((e.tags || []).some((tg) => tg.toLowerCase().includes(t))) score += 5;
        }
        for (const c of e.clauses || []) {
          const ct = `${c.no} ${c.heading} ${c.excerpt}`;
          if (terms.some((t) => ct.toLowerCase().includes(t))) {
            score += 4;
            clauseHits.push(c);
          }
        }
      }
      results.push({ entry: e, score, clauseHits });
    }

    if (terms.length) {
      results.sort((a, b) => b.score - a.score || (b.entry.date || "").localeCompare(a.entry.date || ""));
    }

    document.getElementById("results-count").innerHTML =
      `匹配 <strong>${results.length}</strong> / ${state.data.entries.length} 条政策` +
      `（其中已结构化 <strong>${results.filter((r) => r.entry.status === "structured").length}</strong> 条）`;

    const listEl = document.getElementById("policy-list");
    if (!results.length) {
      listEl.innerHTML = `<div class="panel-card" style="text-align:center;color:var(--muted);padding:32px;">
        未检索到匹配条目。请尝试放宽筛选条件，或注意：<strong>本仓库非全量收录，查不到不等于政策不存在</strong>。
      </div>`;
      return;
    }

    listEl.innerHTML = results.map(({ entry: e, clauseHits }) => {
      const famBadge = e.policy_family
        ? `<span class="badge badge-family">主题族：${esc(familyName(e.policy_family))}</span>`
        : "";
      const issuerText = (e.issuer && e.issuer.length) ? e.issuer.join("、") : "发文机关见原文";
      const parentInfo = e.parent_id
        ? `<span>上位：<a href="# inspect" data-open-id="${esc(e.parent_id)}">${esc(e.parent_id)}</a> (${e.parent_basis === "explicit" ? "原文明示" : "归类·分析"})</span>`
        : "";

      const previewClauses = terms.length ? clauseHits.slice(0, 2) : (e.clauses || []).slice(0, 1);
      const clausesHtml = previewClauses.length
        ? `<div class="clause-hit-list">` + previewClauses.map((c) => {
            const rawExcerpt = (c.excerpt || "").length > 170 ? c.excerpt.slice(0, 170) + "……" : c.excerpt;
            return `<div class="clause-hit">
              <span class="badge badge-verbatim" style="margin-right:6px;">原文摘录</span>
              <strong>${highlightText((c.no || "") + (c.heading || ""), terms)}</strong>：${highlightText(rawExcerpt, terms)}
            </div>`;
          }).join("") + `</div>`
        : "";

      const compareBtn = e.status === "structured"
        ? `<button type="button" class="btn" data-set-compare="${esc(e.id)}" title="送入条款对比器">对比条款</button>`
        : "";

      return `<article class="policy-item" data-policy-card="${esc(e.id)}">
        <div class="policy-item-head">
          <div>
            <div class="policy-item-badges">
              ${levelBadge(e.level, e.level_label)}
              ${statusBadge(e.status, (e.clauses || []).length)}
              ${famBadge}
              ${(e.tags || []).map((t) => `<span class="badge" style="background:var(--paper);border:1px solid var(--border);color:var(--muted);">#${esc(t)}</span>`).join("")}
            </div>
            <button type="button" class="policy-title-btn" data-open-id="${esc(e.id)}">
              ${highlightText(e.title, terms)}
            </button>
            <div class="policy-meta-row">
              <span>日期：<strong>${esc(e.date || "—")}</strong></span>
              <span>文号：<strong>${highlightText(e.doc_number || "无文号", terms)}</strong></span>
              <span>机关：${highlightText(issuerText, terms)}</span>
              ${parentInfo}
            </div>
          </div>
          <div class="item-actions">
            <button type="button" class="btn" data-open-id="${esc(e.id)}">详情与引用</button>
            ${compareBtn}
            <a class="btn" href="${esc(e.primary_url)}" target="_blank" rel="noopener noreferrer">官方原文 ↗</a>
          </div>
        </div>
        ${clausesHtml}
      </article>`;
    }).join("");
  }

  // ── Family Switcher Helper (shared by Views 2 & 3) ─────────────────────
  function renderFamilySwitcher(containerId, activeId, onSelect) {
    const el = document.getElementById(containerId);
    el.innerHTML = state.data.families.map((f) => {
      const active = f.id === activeId ? " active" : "";
      const w = f.rollout_windows || {};
      const c180 = (w.d30 || 0) + (w.d90 || 0) + (w.d180 || 0);
      return `<button type="button" class="family-card-btn${active}" data-fam-pick="${esc(f.id)}">
        <div class="family-card-title">${esc(f.name)}</div>
        <div class="family-card-meta">
          收录 <strong>${f.member_count}</strong> 条（已结构化 ${f.structured_count} 条）· 总纲 T0+180d 落地 ${c180} 份
        </div>
      </button>`;
    }).join("");
    el.onclick = (ev) => {
      const btn = ev.target.closest("[data-fam-pick]");
      if (!btn) return;
      onSelect(btn.getAttribute("data-fam-pick"));
    };
  }

  // ── View 2: L2 Policy Family Evolution Timeline ────────────────────────
  function renderTimelineView() {
    renderFamilySwitcher("timeline-family-switcher", state.timelineFamily, (fid) => {
      state.timelineFamily = fid;
      syncHash();
      renderTimelineView();
    });

    const fam = state.familiesById.get(state.timelineFamily) || state.data.families[0];
    if (!fam) return;
    const container = document.getElementById("timeline-content");

    const precursorHtml = fam.external_precursor
      ? `<div class="panel-card" style="margin-bottom:14px;border-left:3px solid var(--border-strong);">
          <span class="badge badge-family">前序库外基点 · ${esc(fam.external_precursor.date)}</span>
          <strong style="margin-left:6px;">${esc(fam.external_precursor.title)}</strong>
          <p style="font-size:0.86rem;color:var(--muted);margin-top:4px;">${esc(fam.external_precursor.note)}</p>
        </div>`
      : "";

    const nodesHtml = (fam.key_chain || []).map((n) => {
      const linked = state.byId.get(n.policy_id);
      const inspectBtn = linked
        ? `<button type="button" class="btn" data-open-id="${esc(linked.id)}">库内卡片 (${esc(linked.status)})</button>`
        : "";
      return `<div class="timeline-node">
        <div class="timeline-node-head">
          <div>
            <strong class="mono">${esc(n.date)}</strong>
            <span class="keyword-tag" style="margin-left:8px;">${esc(n.keyword)}</span>
            <strong style="margin-left:8px;">${esc(n.title)}</strong>
            ${n.doc_number ? `<span style="color:var(--muted);font-size:0.85rem;margin-left:6px;">（${esc(n.doc_number)}）</span>` : ""}
          </div>
          <div class="item-actions">
            ${inspectBtn}
            <a class="btn" href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">逐字核对原文 ↗</a>
          </div>
        </div>
        <div class="verbatim-quote">
          <span class="badge badge-verbatim" style="margin-right:6px;">原文逐字摘录</span>
          ${esc(n.quote)}
        </div>
        ${n.stage ? `<div style="margin-top:7px;font-size:0.83rem;color:var(--analysis-fg);">
          <span class="badge badge-analysis" style="margin-right:6px;">阶段定位（分析，非原文）</span>${esc(n.stage)}
        </div>` : ""}
      </div>`;
    }).join("");

    const members = (fam.member_ids || []).map((id) => state.byId.get(id)).filter(Boolean);
    const memberRows = members.map((m) => `<tr>
      <td class="mono">${esc(m.date)}</td>
      <td>${levelBadge(m.level, m.level_label)}</td>
      <td><code>${esc(m.family_role || "—")}</code></td>
      <td><button type="button" class="policy-title-btn" style="font-size:0.9rem;" data-open-id="${esc(m.id)}">${esc(m.title)}</button></td>
      <td>${esc(m.doc_number || "—")}</td>
      <td>${statusBadge(m.status)}</td>
      <td><a href="${esc(m.primary_url)}" target="_blank" rel="noopener noreferrer">原文 ↗</a></td>
    </tr>`).join("");

    const unacqHtml = (fam.unacquired_notes || []).map((u) => `<li>${esc(u)}</li>`).join("");

    container.innerHTML = `
      <div class="axis-banner">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
          <div>
            <span class="badge badge-analysis">演进主轴（分析，非原文）</span>
            <strong style="margin-left:6px;">${esc(fam.name)}</strong>
          </div>
          <a class="btn" href="${esc(state.data.repo_url + "/blob/master/" + fam.timeline_doc)}" target="_blank" rel="noopener noreferrer">
            查看 Markdown 时间轴 (${esc(fam.timeline_doc)}) ↗
          </a>
        </div>
        <div class="axis-code">${esc(fam.evolution_axis)}</div>
        <p style="font-size:0.88rem;color:var(--ink-secondary);margin-top:8px;">${esc(fam.summary)}</p>
      </div>
      ${precursorHtml}
      <h2 style="font-size:1.1rem;margin-bottom:8px;">一、核心口径与参数演进节点（逐字核实）</h2>
      <div class="timeline-track">${nodesHtml}</div>

      <h2 style="font-size:1.1rem;margin:24px 0 10px;">二、族内已收录全量政策清单（${members.length} 条）</h2>
      <div class="data-table-wrap">
        <table class="data-table">
          <thead><tr><th>日期</th><th>层级</th><th>角色</th><th>文件标题</th><th>发文字号</th><th>状态</th><th>一手源</th></tr></thead>
          <tbody>${memberRows}</tbody>
        </table>
      </div>

      <div class="panel-card" style="margin-top:18px;background:var(--paper-subtle);">
        <strong style="font-size:0.92rem;">三、未获取口径与已知限制（严禁推测填补）</strong>
        <ul style="margin:8px 0 0 18px;font-size:0.86rem;color:var(--ink-secondary);">
          ${unacqHtml}
          <li>本仓库为关键词扫描 + 人工核验，非全量收录；查不到不等于政策不存在。</li>
        </ul>
      </div>
    `;
  }

  // ── View 3: L3 Implementation Lineage & T0 Velocity ────────────────────
  function renderTreeNodes(nodes, parentStructuredId) {
    if (!nodes || !nodes.length) return "";
    return `<ul class="tree-list">` + nodes.map((n) => {
      const basisBadge = n.parent_basis === "explicit"
        ? `<span class="badge badge-verbatim">原文明示上下位</span>`
        : (n.parent_basis === "inferred"
          ? `<span class="badge badge-analysis">归类判断（分析，非原文）</span>`
          : "");
      const evidenceHtml = n.parent_evidence
        ? `<div class="tree-evidence"><span class="badge badge-verbatim" style="margin-right:6px;">原文引述证据</span>「${esc(n.parent_evidence)}」</div>`
        : "";

      const canCompareParent = parentStructuredId && n.status === "structured";
      const compareParentBtn = canCompareParent
        ? `<button type="button" class="btn" data-compare-pair="${esc(parentStructuredId)}|${esc(n.id)}">与上位对比条款</button>`
        : "";

      const nextStructuredParent = n.status === "structured" ? n.id : parentStructuredId;
      const childrenHtml = (n.children && n.children.length)
        ? `<div class="tree-children">${renderTreeNodes(n.children, nextStructuredParent)}</div>`
        : "";

      return `<li>
        <div class="tree-node-card">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap;">
            <div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:4px;">
                ${levelBadge(n.level, n.level_label)}
                ${statusBadge(n.status)}
                ${basisBadge}
                <span class="mono" style="font-size:0.82rem;color:var(--muted);">${esc(n.date)}</span>
              </div>
              <button type="button" class="policy-title-btn" style="font-size:0.96rem;" data-open-id="${esc(n.id)}">
                ${esc(n.title)}
              </button>
              ${n.doc_number ? `<span style="font-size:0.83rem;color:var(--muted);margin-left:6px;">（${esc(n.doc_number)}）</span>` : ""}
            </div>
            <div class="item-actions">
              ${compareParentBtn}
              <button type="button" class="btn" data-open-id="${esc(n.id)}">详情</button>
              <a class="btn" href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">原文 ↗</a>
            </div>
          </div>
          ${evidenceHtml}
        </div>
        ${childrenHtml}
      </li>`;
    }).join("") + `</ul>`;
  }

  function renderLineageView() {
    renderFamilySwitcher("lineage-family-switcher", state.lineageFamily, (fid) => {
      state.lineageFamily = fid;
      syncHash();
      renderLineageView();
    });

    const fam = state.familiesById.get(state.lineageFamily) || state.data.families[0];
    if (!fam) return;
    const w = fam.rollout_windows || {};
    const anchor = state.byId.get(fam.anchor_id);
    const lc = fam.level_counts || {};
    const c30 = w.d30 || 0;
    const c90 = c30 + (w.d90 || 0);
    const c180 = c90 + (w.d180 || 0);

    const container = document.getElementById("lineage-content");
    container.innerHTML = `
      <div class="panel-card">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:12px;">
          <div>
            <h2 style="font-size:1.12rem;">${esc(fam.name)} · 四级落地链条追踪</h2>
            <p style="font-size:0.87rem;color:var(--muted);margin-top:3px;">
              总纲锚点 T0：<strong>${esc(w.t0 || "—")}</strong>
              ${anchor ? `— <button type="button" class="policy-title-btn" style="font-size:0.88rem;" data-open-id="${esc(anchor.id)}">${esc(anchor.title)}</button>` : ""}
            </p>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            ${levelBadge("central", `中央 ${lc.central || 0}`)}
            ${levelBadge("ministerial", `部委 ${lc.ministerial || 0}`)}
            ${levelBadge("fiscal", `财政口径 ${lc.fiscal || 0}`)}
            ${levelBadge("local", lc.local ? `地方 ${lc.local}` : "地方 0（待补录）")}
          </div>
        </div>

        <div class="velocity-grid">
          <div class="velocity-cell">
            <div class="velocity-num">${w.pre_anchor || 0}</div>
            <div class="velocity-cap">T0 前先导文件</div>
          </div>
          <div class="velocity-cell">
            <div class="velocity-num">${c30}</div>
            <div class="velocity-cap">T0 + 30 天内累计配套</div>
          </div>
          <div class="velocity-cell">
            <div class="velocity-num">${c90}</div>
            <div class="velocity-cap">T0 + 90 天内累计配套</div>
          </div>
          <div class="velocity-cell">
            <div class="velocity-num">${c180}</div>
            <div class="velocity-cap">T0 + 180 天内累计配套</div>
          </div>
          <div class="velocity-cell">
            <div class="velocity-num">${w.after_180 || 0}</div>
            <div class="velocity-cap">T0 + 180 天后持续配套</div>
          </div>
        </div>

        <p style="font-size:0.83rem;color:var(--muted);margin-bottom:12px;">
          说明：标注 <span class="badge badge-verbatim">原文明示上下位</span> 的节点均已在官方原文首段逐字核验到上位文件名或文号；
          标注 <span class="badge badge-analysis">归类判断（分析，非原文）</span> 的节点表示原网页正文未直接点名文号（如正文在附件中或仅写“贯彻落实党中央、国务院决策部署”），按主题与时序归入。
        </p>

        ${renderTreeNodes(fam.tree_roots || [], null)}
      </div>
    `;
  }

  // ── View 4: Clause Comparator ──────────────────────────────────────────
  function initCompareView() {
    const presetEl = document.getElementById("compare-presets");
    presetEl.innerHTML = `<span style="font-size:0.82rem;color:var(--muted);align-self:center;">一键对比样本：</span>` +
      (state.data.preset_comparisons || []).map((pr) =>
        `<button type="button" class="chip-btn" data-preset="${esc(pr.left)}|${esc(pr.right)}" title="${esc(pr.highlight)}">${esc(pr.label)}</button>`
      ).join("");

    presetEl.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-preset]");
      if (!btn) return;
      const [l, r] = btn.getAttribute("data-preset").split("|");
      state.compareLeft = l;
      state.compareRight = r;
      syncCompareSelects();
      syncHash();
      renderCompareResult();
    });

    // Populate dropdowns (structured first, pending grouped separately)
    const structured = state.data.entries.filter((e) => e.status === "structured")
      .sort((a, b) => (a.date || "").localeCompare(b.date || ""));
    const pending = state.data.entries.filter((e) => e.status !== "structured");

    for (const selId of ["compare-left", "compare-right"]) {
      const sel = document.getElementById(selId);
      const grpS = document.createElement("optgroup");
      grpS.label = `已结构化条目（可做条款级对比，共 ${structured.length} 条）`;
      for (const e of structured) {
        const opt = document.createElement("option");
        opt.value = e.id;
        opt.textContent = `${e.date}｜${e.title}${e.doc_number ? " (" + e.doc_number + ")" : ""}`;
        grpS.appendChild(opt);
      }
      sel.appendChild(grpS);

      const grpP = document.createElement("optgroup");
      grpP.label = `待补录 stub（status:pending，仅元数据，共 ${pending.length} 条）`;
      for (const e of pending) {
        const opt = document.createElement("option");
        opt.value = e.id;
        opt.textContent = `[pending] ${e.date}｜${e.title}`;
        grpP.appendChild(opt);
      }
      sel.appendChild(grpP);

      sel.addEventListener("change", () => {
        state.compareLeft = document.getElementById("compare-left").value;
        state.compareRight = document.getElementById("compare-right").value;
        syncHash();
        renderCompareResult();
      });
    }

    document.getElementById("compare-swap-btn").addEventListener("click", () => {
      const tmp = state.compareLeft;
      state.compareLeft = state.compareRight;
      state.compareRight = tmp;
      syncCompareSelects();
      syncHash();
      renderCompareResult();
    });

    document.getElementById("compare-diff-only").addEventListener("change", (ev) => {
      state.compareDiffOnly = ev.target.checked;
      renderCompareResult();
    });

    document.getElementById("compare-show-analysis").addEventListener("change", (ev) => {
      state.showAnalysisInCompare = ev.target.checked;
      renderCompareResult();
    });

    syncCompareSelects();
  }

  function syncCompareSelects() {
    const lSel = document.getElementById("compare-left");
    const rSel = document.getElementById("compare-right");
    if (state.byId.has(state.compareLeft)) lSel.value = state.compareLeft;
    if (state.byId.has(state.compareRight)) rSel.value = state.compareRight;
    document.querySelectorAll("#compare-presets [data-preset]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-preset") === `${state.compareLeft}|${state.compareRight}`);
    });
  }

  function renderCompareResult() {
    const polA = state.byId.get(state.compareLeft);
    const polB = state.byId.get(state.compareRight);
    const out = document.getElementById("compare-output");
    if (!polA || !polB) {
      out.innerHTML = `<div class="panel-card">请选择两条政策进行对比。</div>`;
      return;
    }

    const metaBanner = `<div class="panel-card" style="margin-top:14px;">
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
        <div>
          <div style="font-size:0.78rem;color:var(--muted);font-weight:600;">基准政策 A（旧版 / 上位）</div>
          <div style="margin:4px 0;">${levelBadge(polA.level, polA.level_label)} ${statusBadge(polA.status, (polA.clauses || []).length)}</div>
          <strong>${esc(polA.title)}</strong>
          <div style="font-size:0.83rem;color:var(--muted);margin-top:4px;">
            ${esc(polA.date)} · ${esc(polA.doc_number || "无文号")} · <a href="${esc(polA.primary_url)}" target="_blank" rel="noopener noreferrer">官方原文 ↗</a>
          </div>
        </div>
        <div>
          <div style="font-size:0.78rem;color:var(--muted);font-weight:600;">对照政策 B（新版 / 下位专项）</div>
          <div style="margin:4px 0;">${levelBadge(polB.level, polB.level_label)} ${statusBadge(polB.status, (polB.clauses || []).length)}</div>
          <strong>${esc(polB.title)}</strong>
          <div style="font-size:0.83rem;color:var(--muted);margin-top:4px;">
            ${esc(polB.date)} · ${esc(polB.doc_number || "无文号")} · <a href="${esc(polB.primary_url)}" target="_blank" rel="noopener noreferrer">官方原文 ↗</a>
          </div>
          ${polB.supersedes === polA.id ? `<div style="margin-top:6px;"><span class="badge badge-verbatim">原文明示迭代 / 覆盖不一致规定 (supersedes)</span></div>` : ""}
        </div>
      </div>
      ${polB.diff_notes ? `<div class="analysis-box"><span class="badge badge-analysis" style="margin-right:6px;">版本差异摘要（分析，非原文）</span>${esc(polB.diff_notes)}</div>` : ""}
    </div>`;

    const res = comparePoliciesClient(polA, polB);
    if (!res.available) {
      out.innerHTML = metaBanner + `<div class="analysis-box" style="margin-top:14px;font-size:0.93rem;">
        <strong>⚠️ 条款级对比不可用（遵守 AGENTS.md 五-B 铁律）</strong><br>${esc(res.reason)}
      </div>`;
      return;
    }

    const targetsHtml = ((polA.targets && polA.targets.length) || (polB.targets && polB.targets.length))
      ? `<div class="diff-pair-card" style="margin-top:14px;">
          <div class="diff-pair-header">
            <span>量化目标与施行节点对比（原文抽取）</span>
            <span class="badge badge-verbatim">原文表格</span>
          </div>
          <div class="diff-cols">
            <div class="diff-col">
              ${(polA.targets && polA.targets.length)
                ? polA.targets.map((t) => `<p><strong>${esc(t.when)}</strong>：${esc(t.text)}</p>`).join("")
                : `<span style="color:var(--muted);">（本条目未单列量化目标表）</span>`}
            </div>
            <div class="diff-col">
              ${(polB.targets && polB.targets.length)
                ? polB.targets.map((t) => `<p><strong>${esc(t.when)}</strong>：${esc(t.text)}</p>`).join("")
                : `<span style="color:var(--muted);">（本条目未单列量化目标表）</span>`}
            </div>
          </div>
        </div>`
      : "";

    const visiblePairs = state.compareDiffOnly
      ? res.pairs.filter((p) => p.kind !== "unchanged")
      : res.pairs;

    const pairsHtml = visiblePairs.map((p) => {
      if (p.kind === "modified" || p.kind === "unchanged") {
        const badge = p.kind === "modified"
          ? `<span class="badge" style="background:#fff1f0;color:#a8071a;border:1px solid #ffa39e;">条款对齐修订 · 相似度 ${p.sim.toFixed(2)}</span>`
          : `<span class="badge badge-status-structured">原文一致 · 相似度 ${p.sim.toFixed(2)}</span>`;
        const numInfo = (p.numDelta && (p.numDelta.removed.length || p.numDelta.added.length))
          ? `<span style="font-size:0.8rem;color:var(--ink-secondary);">参数变化：<code>${esc(p.numDelta.removed.join(" / ") || "—")}</code> → <code>${esc(p.numDelta.added.join(" / ") || "—")}</code></span>`
          : "";
        return `<div class="diff-pair-card">
          <div class="diff-pair-header">
            <div>${badge} <span style="margin-left:8px;">A「${esc((p.left.no || "") + p.left.heading)}」 ↔ B「${esc((p.right.no || "") + p.right.heading)}」</span></div>
            ${numInfo}
          </div>
          <div class="diff-cols">
            <div class="diff-col">
              <div class="diff-col-heading"><span class="badge badge-verbatim">A 原文</span> ${esc((p.left.no || "") + p.left.heading)}</div>
              <div>${p.diffHtml.leftHtml}</div>
              ${state.showAnalysisInCompare && p.left.relevance ? `<div class="analysis-box"><span class="badge badge-analysis">分析（非原文）</span> ${esc(p.left.relevance)}</div>` : ""}
            </div>
            <div class="diff-col">
              <div class="diff-col-heading"><span class="badge badge-verbatim">B 原文</span> ${esc((p.right.no || "") + p.right.heading)}</div>
              <div>${p.diffHtml.rightHtml}</div>
              ${state.showAnalysisInCompare && p.right.relevance ? `<div class="analysis-box"><span class="badge badge-analysis">分析（非原文）</span> ${esc(p.right.relevance)}</div>` : ""}
            </div>
          </div>
        </div>`;
      }
      if (p.kind === "added") {
        return `<div class="diff-pair-card">
          <div class="diff-pair-header">
            <span class="badge" style="background:var(--diff-ins-bg);color:var(--diff-ins-fg);">B 独有 / 新增重点条款</span>
            <span>${esc((p.right.no || "") + p.right.heading)}</span>
          </div>
          <div class="diff-cols">
            <div class="diff-col" style="color:var(--muted);background:var(--paper);">（基准 A 已摘录重点条款中无直接对应项）</div>
            <div class="diff-col">
              <div class="diff-col-heading"><span class="badge badge-verbatim">B 原文</span> ${esc((p.right.no || "") + p.right.heading)}</div>
              <div>${esc(p.right.excerpt)}</div>
              ${state.showAnalysisInCompare && p.right.relevance ? `<div class="analysis-box"><span class="badge badge-analysis">分析（非原文）</span> ${esc(p.right.relevance)}</div>` : ""}
            </div>
          </div>
        </div>`;
      }
      return `<div class="diff-pair-card">
        <div class="diff-pair-header">
          <span class="badge" style="background:var(--diff-del-bg);color:var(--diff-del-fg);">仅 A 摘录条款</span>
          <span>${esc((p.left.no || "") + p.left.heading)}</span>
        </div>
        <div class="diff-cols">
          <div class="diff-col">
            <div class="diff-col-heading"><span class="badge badge-verbatim">A 原文</span> ${esc((p.left.no || "") + p.left.heading)}</div>
            <div>${esc(p.left.excerpt)}</div>
            ${state.showAnalysisInCompare && p.left.relevance ? `<div class="analysis-box"><span class="badge badge-analysis">分析（非原文）</span> ${esc(p.left.relevance)}</div>` : ""}
          </div>
          <div class="diff-col" style="color:var(--muted);background:var(--paper);">（对照 B 已摘录重点条款中无直接对应项）</div>
        </div>
      </div>`;
    }).join("");

    out.innerHTML = metaBanner +
      `<div class="diff-summary-bar">
        <div>
          <strong>条款对齐统计（基于已补录重点条款摘录）</strong>：
          对齐修订 <strong>${res.counts.modified}</strong> 组 ·
          原文一致 <strong>${res.counts.unchanged}</strong> 组 ·
          B 新增/独有 <strong>${res.counts.added}</strong> 条 ·
          仅 A 摘录 <strong>${res.counts.removed}</strong> 条
        </div>
        <span style="font-size:0.8rem;color:var(--muted);">删除线 = 仅 A 出现 · 绿色高亮 = B 新增表述</span>
      </div>` +
      targetsHtml +
      pairsHtml;
  }

  // ── Policy Inspector Modal ─────────────────────────────────────────────
  function openPolicyModal(policyId) {
    const e = state.byId.get(policyId);
    if (!e) return;
    const modal = document.getElementById("policy-modal");
    const titleEl = document.getElementById("modal-title");
    const bodyEl = document.getElementById("modal-body");

    titleEl.innerHTML = `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:6px;">
      ${levelBadge(e.level, e.level_label)}
      ${statusBadge(e.status, (e.clauses || []).length)}
      ${e.policy_family ? `<span class="badge badge-family">${esc(familyName(e.policy_family))} · ${esc(e.family_role || "")}</span>` : ""}
    </div>
    <div style="font-size:1.22rem;font-weight:700;">${esc(e.title)}</div>`;

    const parentObj = e.parent_id ? state.byId.get(e.parent_id) : null;
    const childrenObjs = (e.children_ids || []).map((cid) => state.byId.get(cid)).filter(Boolean);

    const lineageHtml = (parentObj || childrenObjs.length)
      ? `<div class="panel-card" style="margin:14px 0;background:var(--paper);">
          <strong style="font-size:0.9rem;">L3 上下位落地关系</strong>
          ${parentObj ? `<div style="margin-top:6px;font-size:0.87rem;">
            ↑ 上位文件：<button type="button" class="policy-title-btn" style="font-size:0.88rem;" data-open-id="${esc(parentObj.id)}">${esc(parentObj.title)}</button>
            ${e.parent_basis === "explicit"
              ? `<span class="badge badge-verbatim">原文明示</span>`
              : `<span class="badge badge-analysis">归类判断（分析，非原文）</span>`}
            ${e.parent_evidence ? `<div class="tree-evidence">原文引述：「${esc(e.parent_evidence)}」</div>` : ""}
          </div>` : ""}
          ${childrenObjs.length ? `<div style="margin-top:8px;font-size:0.87rem;">
            ↓ 下位配套文件（${childrenObjs.length} 份）：
            <ul style="margin:4px 0 0 18px;">
              ${childrenObjs.map((ch) => `<li>${esc(ch.date)} <button type="button" class="policy-title-btn" style="font-size:0.86rem;" data-open-id="${esc(ch.id)}">${esc(ch.title)}</button> ${statusBadge(ch.status)}</li>`).join("")}
            </ul>
          </div>` : ""}
        </div>`
      : "";

    let clausesSection = "";
    if (e.status === "pending") {
      clausesSection = `<div class="analysis-box" style="margin-top:16px;font-size:0.92rem;">
        <strong>⚠️ status: pending（待补录 stub）</strong><br>
        本条目目前仅收录核验后的清单级元数据与官方一手链接，<strong>正文条款摘录尚未补录</strong>。
        根据 <code>AGENTS.md</code> 第五-B 节纪律，引用本条时请仅引用标题、机关、日期、文号与官方链接，不得作任何条款内容表述。
      </div>`;
    } else {
      clausesSection = `<h3 style="font-size:1.02rem;margin:18px 0 10px;">重点条款原文摘录（共 ${(e.clauses || []).length} 条）</h3>` +
        (e.clauses || []).map((c) => `<div class="panel-card" style="margin-bottom:10px;">
          <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <strong>${esc((c.no || "") + (c.heading || ""))}</strong>
            <span class="badge badge-verbatim">原文摘录（可逐字核对）</span>
          </div>
          <div class="verbatim-quote">${esc(c.excerpt)}</div>
          ${c.relevance ? `<div class="analysis-box"><span class="badge badge-analysis" style="margin-right:6px;">分析（非原文 · 不可作官方口径）</span>${esc(c.relevance)}</div>` : ""}
        </div>`).join("");
    }

    const targetsSection = (e.targets && e.targets.length)
      ? `<h3 style="font-size:1.02rem;margin:18px 0 8px;">量化目标（原文抽取）</h3>
        <div class="data-table-wrap"><table class="data-table">
          <thead><tr><th style="width:150px;">时点</th><th>原文表述</th></tr></thead>
          <tbody>${e.targets.map((t) => `<tr><td><strong>${esc(t.when)}</strong></td><td>${esc(t.text)}</td></tr>`).join("")}</tbody>
        </table></div>`
      : "";

    const compareActions = e.status === "structured"
      ? `<button type="button" class="btn" data-modal-compare-left="${esc(e.id)}">设为对比基准 A</button>
         <button type="button" class="btn" data-modal-compare-right="${esc(e.id)}">设为对比对照 B</button>`
      : "";

    bodyEl.innerHTML = `
      <div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;margin-bottom:12px;">
        <div style="font-size:0.86rem;color:var(--ink-secondary);">
          ID：<code>${esc(e.id)}</code> · 成文/印发日期：<strong>${esc(e.date)}</strong> ·
          文号：<strong>${esc(e.doc_number || "无")}</strong> ·
          机关：<strong>${esc((e.issuer || []).join("、") || "见官方原文")}</strong>
        </div>
        <div class="item-actions">
          ${compareActions}
          <a class="btn btn-primary" href="${esc(e.primary_url)}" target="_blank" rel="noopener noreferrer">打开官方原文 ↗</a>
          <a class="btn" href="${esc(state.data.repo_url + "/blob/master/" + e.path)}" target="_blank" rel="noopener noreferrer">仓库源文件 ↗</a>
        </div>
      </div>

      <div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
          <span style="font-size:0.8rem;color:var(--muted);font-weight:600;">建议规范引用格式（AGENTS.md 第四节）</span>
          <button type="button" class="btn" id="copy-citation-btn">复制规范引用</button>
        </div>
        <div class="citation-box" id="modal-citation-text">${esc(e.citation)}</div>
      </div>

      ${lineageHtml}
      ${clausesSection}
      ${targetsSection}
    `;

    document.getElementById("copy-citation-btn").onclick = () => {
      navigator.clipboard.writeText(e.citation).then(() => {
        document.getElementById("copy-citation-btn").textContent = "已复制 ✓";
      }).catch(() => {});
    };

    modal.classList.add("open");
  }

  function closePolicyModal() {
    document.getElementById("policy-modal").classList.remove("open");
  }

  // ── Navigation & URL Hash Sync ─────────────────────────────────────────
  function switchTab(tabName, skipHash) {
    state.tab = tabName;
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.getAttribute("data-tab") === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".view-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `view-${tabName}`);
    });
    if (tabName === "search") renderSearchResults();
    if (tabName === "timeline") renderTimelineView();
    if (tabName === "lineage") renderLineageView();
    if (tabName === "compare") {
      syncCompareSelects();
      renderCompareResult();
    }
    if (!skipHash) syncHash();
  }

  function syncHash() {
    const params = new URLSearchParams();
    params.set("tab", state.tab);
    if (state.tab === "timeline") params.set("family", state.timelineFamily);
    if (state.tab === "lineage") params.set("family", state.lineageFamily);
    if (state.tab === "compare") {
      params.set("left", state.compareLeft);
      params.set("right", state.compareRight);
    }
    history.replaceState(null, "", "#" + params.toString());
  }

  function loadFromHash() {
    if (!location.hash || location.hash.length < 2) return;
    const params = new URLSearchParams(location.hash.slice(1));
    const tab = params.get("tab");
    const fam = params.get("family");
    if (fam && state.familiesById.has(fam)) {
      state.timelineFamily = fam;
      state.lineageFamily = fam;
    }
    if (params.get("left") && state.byId.has(params.get("left"))) state.compareLeft = params.get("left");
    if (params.get("right") && state.byId.has(params.get("right"))) state.compareRight = params.get("right");
    if (tab && ["search", "timeline", "lineage", "compare"].includes(tab)) {
      state.tab = tab;
    }
  }

  // ── Global Event Delegation & Bootstrap ────────────────────────────────
  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
    });

    document.getElementById("search-input").addEventListener("input", (ev) => {
      state.query = ev.target.value;
      renderSearchResults();
    });
    document.getElementById("filter-family").addEventListener("change", (ev) => {
      state.familyFilter = ev.target.value;
      renderSearchResults();
    });
    document.getElementById("filter-level").addEventListener("change", (ev) => {
      state.levelFilter = ev.target.value;
      renderSearchResults();
    });
    document.getElementById("filter-region").addEventListener("change", (ev) => {
      state.regionFilter = ev.target.value;
      renderSearchResults();
    });
    document.getElementById("filter-status").addEventListener("change", (ev) => {
      state.statusFilter = ev.target.value;
      renderSearchResults();
    });
    document.getElementById("filter-year").addEventListener("change", (ev) => {
      state.yearFilter = ev.target.value;
      renderSearchResults();
    });
    document.getElementById("reset-filters-btn").addEventListener("click", () => {
      state.query = "";
      state.familyFilter = "";
      state.levelFilter = "";
      state.regionFilter = "";
      state.statusFilter = "";
      state.yearFilter = "";
      state.tagFilter = "";
      document.getElementById("search-input").value = "";
      document.getElementById("filter-family").value = "";
      document.getElementById("filter-level").value = "";
      document.getElementById("filter-region").value = "";
      document.getElementById("filter-status").value = "";
      document.getElementById("filter-year").value = "";
      document.querySelectorAll("#tag-chips [data-tag]").forEach((el) => el.classList.remove("active"));
      renderSearchResults();
    });

    document.body.addEventListener("click", (ev) => {
      const openBtn = ev.target.closest("[data-open-id]");
      if (openBtn) {
        ev.preventDefault();
        openPolicyModal(openBtn.getAttribute("data-open-id"));
        return;
      }
      const setCmp = ev.target.closest("[data-set-compare]");
      if (setCmp) {
        const id = setCmp.getAttribute("data-set-compare");
        if (state.compareLeft !== id) {
          state.compareRight = id;
        }
        switchTab("compare");
        return;
      }
      const pairBtn = ev.target.closest("[data-compare-pair]");
      if (pairBtn) {
        const [l, r] = pairBtn.getAttribute("data-compare-pair").split("|");
        state.compareLeft = l;
        state.compareRight = r;
        switchTab("compare");
        return;
      }
      const mLeft = ev.target.closest("[data-modal-compare-left]");
      if (mLeft) {
        state.compareLeft = mLeft.getAttribute("data-modal-compare-left");
        closePolicyModal();
        switchTab("compare");
        return;
      }
      const mRight = ev.target.closest("[data-modal-compare-right]");
      if (mRight) {
        state.compareRight = mRight.getAttribute("data-modal-compare-right");
        closePolicyModal();
        switchTab("compare");
        return;
      }
    });

    document.getElementById("modal-close-btn").addEventListener("click", closePolicyModal);
    document.getElementById("policy-modal").addEventListener("click", (ev) => {
      if (ev.target.id === "policy-modal") closePolicyModal();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") closePolicyModal();
    });
  }

  async function init() {
    try {
      const resp = await fetch("./data/radar-data.json");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      state.data = data;
      for (const e of data.entries || []) state.byId.set(e.id, e);
      for (const f of data.families || []) state.familiesById.set(f.id, f);

      renderHeaderStats();
      populateFilterControls();
      initCompareView();
      bindEvents();
      loadFromHash();
      switchTab(state.tab, true);
    } catch (err) {
      document.getElementById("policy-list").innerHTML = `<div class="panel-card" style="color:var(--accent);">
        加载 <code>./data/radar-data.json</code> 失败：${esc(err.message)}。请确认已运行 <code>python3 scripts/build_index.py</code> 并通过 HTTP 服务访问。
      </div>`;
    }
  }

  init();
})();

const $ = (id) => document.getElementById(id);

const TAB_META = {
  campaign: { eyebrow: "助手 01 · 营销活动实战策划", title: "说一句话，帮你翻同行案例出落地方案" },
  content: { eyebrow: "助手 02 · 真人感爆款文案助手", title: "说一句话，一次出小红书 + 抖音 + 英文文案" },
  roi: { eyebrow: "助手 03 · 上线前算账防亏钱", title: "先算明白每单净赚多少钱，再决定投不投流" },
  intel: { eyebrow: "智库 04 · 商业案例策略智库 (RAG)", title: "按行业查同行标杆打法，随时一键拿去策划" },
};

let PRESETS = {};
let QUICK_EXAMPLES = [];
let CONTENT_EXAMPLES = [];
let ROI_PRESETS = [];
let LLM_CONFIGURED = false;
let lastCampaign = null;
let lastContent = null;
let pinnedCampaignRef = null;
let agentDockMinimized = false;
let preparedCampaignCache = null;
let preparedContentCache = null;

async function apiGet(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}
async function apiPost(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}
async function apiDelete(url) {
  const res = await fetch(url, { method: "DELETE" });
  return res.json();
}

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function isLlmEnabled() {
  return LLM_CONFIGURED && $("globalUseLlm").checked;
}

function switchTab(tab) {
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  $("pageEyebrow").textContent = TAB_META[tab].eyebrow;
  $("pageTitle").textContent = TAB_META[tab].title;
  closeAllPopovers();
}

function flashFields(ids) {
  ids.forEach((id) => {
    const el = $(id);
    if (!el) return;
    el.classList.remove("field-flash");
    void el.offsetWidth;
    el.classList.add("field-flash");
  });
}

function autoResizeTextarea(ta) {
  if (!ta) return;
  ta.style.height = "auto";
  ta.style.height = `${Math.max(118, Math.min(300, ta.scrollHeight))}px`;
}

function syncComposerState(taId, clearBtnId, charHintId) {
  const ta = $(taId);
  const clearBtn = $(clearBtnId);
  const hint = $(charHintId);
  if (!ta) return;
  autoResizeTextarea(ta);
  const len = ta.value.trim().length;
  if (clearBtn) clearBtn.style.display = len > 0 ? "inline-flex" : "none";
  if (hint) hint.textContent = len > 0 ? `${len} 字` : "";
}

function closeAllPopovers() {
  document.querySelectorAll(".popover-menu.open").forEach((m) => m.classList.remove("open"));
}

function loadingHtml(title, detail) {
  return `
    <div class="loading-box">
      <div class="spinner"></div>
      <div>
        <strong>${esc(title)}</strong>
        <p>${esc(detail)}</p>
      </div>
    </div>
  `;
}

function modeStripHtml(mode, label, meta, extraButtonsHtml = "") {
  const cls = mode === "llm_live" ? "llm_live" : "local_engine";
  const latency = meta && meta.latency_ms ? ` · 耗时 ${(meta.latency_ms / 1000).toFixed(1)}s` : "";
  const icon = mode === "llm_live" ? "✨ " : "⚡ ";
  return `
    <div class="mode-strip ${cls}">
      <span>${icon}${esc(label || mode)}${latency}</span>
      <div class="mode-actions">${extraButtonsHtml}</div>
    </div>
  `;
}

function copyText(text, btn, defaultLabel) {
  if (!text) return;
  navigator.clipboard.writeText(text).then(() => {
    btn.textContent = "已复制 ✓";
    setTimeout(() => { btn.textContent = defaultLabel; }, 1600);
  });
}

function inlineRagStripHtml(refs, label = "RAG 引用案例（点击看原文）：") {
  if (!refs || !refs.length) return "";
  return `
    <div class="inline-rag-strip">
      <span class="inline-rag-label">📚 ${esc(label)}</span>
      ${refs.map((r) => `<button class="rag-pill-btn" data-case-id="${esc(r.id)}" title="${esc(r.abstract || r.title)}"><b>${esc(r.id)}</b>${esc(r.title)}</button>`).join("")}
    </div>
  `;
}

function wireResultSubtabs(rootEl) {
  const tabs = rootEl.querySelectorAll(".r-tab");
  const panes = rootEl.querySelectorAll(".r-pane");
  tabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.rtab;
      tabs.forEach((t) => t.classList.toggle("active", t === btn));
      if (target === "all") {
        panes.forEach((p) => p.classList.add("active"));
      } else {
        panes.forEach((p) => p.classList.toggle("active", p.dataset.rpane === target));
      }
    });
  });
}

/* ==================== INDEPENDENT DOCKABLE AGENT + RAG FLOW ==================== */
function setAgentDockMinimized(min) {
  agentDockMinimized = Boolean(min);
  const dock = $("agentFlowDock");
  if (!dock) return;
  dock.classList.toggle("minimized", agentDockMinimized);
  const btn = $("toggleAgentDockBtn");
  if (btn) btn.textContent = agentDockMinimized ? "展开流程 ▾" : "最小化 ▴";
}

function showAgentDock(stepsState, autoMinimize = false) {
  const dock = $("agentFlowDock");
  const badge = $("agentDockBadge");
  const summary = $("agentDockSummary");
  const body = $("agentDockBody");
  if (!dock) return;

  dock.style.display = "block";
  const allDone = stepsState.step3 && stepsState.step3.status === "done";
  badge.textContent = allDone ? "✓ Agent 流程完成" : "🤖 Agent 正在执行";
  badge.classList.toggle("done", allDone);

  const refCount = (stepsState.refs || []).length;
  const targetName = stepsState.brief ? (stepsState.isContent ? stepsState.brief.product : stepsState.brief.brand) : "";
  if (allDone) {
    summary.textContent = `${targetName ? `「${targetName}」` : ""}拆解需求 (${stepsState.step1.badge}) → RAG 检索 ${refCount} 篇案例 → 生成完成 (${stepsState.step3.badge})`;
  } else if (stepsState.step2 && stepsState.step2.status === "done") {
    summary.textContent = `已拆解需求并命中 ${refCount} 篇行业案例，DeepSeek 正在融合案例写方案…`;
  } else {
    summary.textContent = "第 1 步：正在拆解大白话需求并去商业案例智库检索同行案例…";
  }

  renderLivePipeline(body, stepsState);
  setAgentDockMinimized(autoMinimize);
}

function renderLivePipeline(container, stepsState) {
  const { step1, step2, step3, brief, refs, isContent } = stepsState;
  const briefPills = brief
    ? (isContent
        ? `<div class="brief-pills">
            <span class="brief-pill"><b>产品：</b>${esc(brief.product)}</span>
            <span class="brief-pill"><b>卖点：</b>${esc((brief.features || "").slice(0, 44))}</span>
            <span class="brief-pill"><b>场景：</b>${esc((brief.scenario || "").slice(0, 34))}</span>
          </div>`
        : `<div class="brief-pills">
            <span class="brief-pill"><b>产品：</b>${esc(brief.brand)}</span>
            <span class="brief-pill"><b>预算：</b>¥${esc(brief.budget_wan)}万</span>
            <span class="brief-pill"><b>人群：</b>${esc((brief.audience || "").slice(0, 30))}</span>
            <span class="brief-pill"><b>卖点：</b>${esc((brief.usp || "").slice(0, 40))}</span>
          </div>`)
    : "";

  const ragListHtml = refs && refs.length
    ? `<div class="inline-rag-strip" style="margin:6px 0 0;background:#fff;">
        ${refs.map((r) => `<button class="rag-pill-btn" data-case-id="${esc(r.id)}" title="${esc(r.abstract || r.title)}"><b>${esc(r.id)}</b>${esc(r.title)}</button>`).join("")}
      </div>`
    : "";

  container.innerHTML = `
    <div class="pipeline-steps">
      <div class="p-step ${step1.status}">
        <div class="p-step-icon">${step1.status === "done" ? "✓" : "1"}</div>
        <div class="p-step-body">
          <div class="p-step-title"><span>第 1 步 · 理解你的大白话需求</span><span>${esc(step1.badge || "")}</span></div>
          <div class="p-step-desc">${esc(step1.desc)}</div>
          ${briefPills}
        </div>
      </div>
      <div class="p-step ${step2.status}">
        <div class="p-step-icon">${step2.status === "done" ? "✓" : "2"}</div>
        <div class="p-step-body">
          <div class="p-step-title"><span>第 2 步 · RAG 去商业案例智库翻对口品牌打法</span><span>${esc(step2.badge || "")}</span></div>
          <div class="p-step-desc">${esc(step2.desc)}</div>
          ${ragListHtml}
        </div>
      </div>
      <div class="p-step ${step3.status}">
        <div class="p-step-icon">${step3.status === "done" ? "✓" : "3"}</div>
        <div class="p-step-body">
          <div class="p-step-title"><span>第 3 步 · ${isContent ? "DeepSeek 结合案例切口写全平台文案" : "DeepSeek 融合上述案例写落地执行方案"}</span><span>${esc(step3.badge || "")}</span></div>
          <div class="p-step-desc">${esc(step3.desc)}</div>
        </div>
      </div>
    </div>
  `;

  container.querySelectorAll("[data-case-id]").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.stopPropagation();
      openCaseModal(el.dataset.caseId);
    });
  });
}

/* ==================== PINNED REFERENCE HANDOFF ==================== */
function setPinnedCampaignRef(refObj) {
  pinnedCampaignRef = refObj;
  const bar = $("campaignPinnedBar");
  if (!refObj) {
    bar.style.display = "none";
    bar.innerHTML = "";
    return;
  }
  bar.style.display = "flex";
  bar.innerHTML = `
    <div class="pinned-handoff-info">
      <span class="ph-tag">📌 已锁定你想借鉴的同行方向</span>
      <strong>${esc(refObj.headline || refObj.title || "指定策略方向")}</strong>
      <p>
        ${refObj.case_id ? `重点对标：<b>${esc(refObj.case_id)}</b> ${esc(refObj.inspired_by || "")} · ` : ""}
        出方案时会把这篇案例强制排进 RAG 第 1 位！改一下框里的产品和预算即可生成。
      </p>
    </div>
    <div class="pinned-handoff-actions">
      <button class="btn primary sm" id="runPinnedNowBtn">⚡ 立刻按此思路出方案</button>
      <button class="btn ghost sm" id="clearPinnedBtn">× 取消锁定</button>
    </div>
  `;
  $("runPinnedNowBtn").addEventListener("click", () => runCampaign(false));
  $("clearPinnedBtn").addEventListener("click", () => setPinnedCampaignRef(null));
}

/* ==================== HISTORY ==================== */
async function refreshHistory() {
  const data = await apiGet("/api/history");
  const list = $("historyList");
  if (!data.items || !data.items.length) {
    list.innerHTML = `<li class="muted">暂无运行记录</li>`;
    return;
  }
  const agentNames = { campaign: "策划", intel: "智库", content: "文案", roi: "算账" };
  list.innerHTML = data.items.slice(0, 10).map((it) => {
    const isAi = it.mode === "llm_live" || it.mode === "hybrid_llm";
    const cls = it.has_result ? "clickable" : "";
    return `
      <li class="${cls}" data-id="${it.id}" title="${it.has_result ? "点击恢复此方案" : "仅摘要"}">
        <div class="history-item-body">
          <strong>${esc(it.title)}</strong>
          <div class="history-item-meta">
            <span class="mode-dot-tag ${isAi ? "" : "local"}">${isAi ? "AI" : "本地"}</span>
            <span>${esc(agentNames[it.agent] || it.agent)} · ${esc(it.created_at.slice(5, 16))}</span>
          </div>
        </div>
        <button class="hist-del" data-del="${it.id}" title="删除">×</button>
      </li>
    `;
  }).join("");

  list.querySelectorAll("li.clickable").forEach((li) => {
    li.addEventListener("click", async (e) => {
      if (e.target.closest(".hist-del")) return;
      const item = await apiGet(`/api/history/${li.dataset.id}`);
      restoreHistoryItem(item);
    });
  });
  list.querySelectorAll(".hist-del").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      await apiDelete(`/api/history/${btn.dataset.del}`);
      refreshHistory();
    });
  });
}

function restoreHistoryItem(item) {
  if (!item || !item.result) return;
  const p = item.payload || {};
  if (item.agent === "campaign") {
    switchTab("campaign");
    if (p.raw_prompt) {
      $("c-prompt").value = p.raw_prompt;
      syncComposerState("c-prompt", "c-clear-btn", "c-char-hint");
    }
    clearCampaignAdvFields();
    renderCampaign(item.result);
  } else if (item.agent === "content") {
    switchTab("content");
    if (p.raw_prompt) {
      $("ct-prompt").value = p.raw_prompt;
      syncComposerState("ct-prompt", "ct-clear-btn", "ct-char-hint");
    }
    clearContentAdvFields();
    renderContent(item.result);
  } else if (item.agent === "roi") {
    switchTab("roi");
    if (p.product_context) $("r-product").value = p.product_context;
    if (p.price != null) $("r-price").value = p.price;
    if (p.cogs != null) $("r-cogs").value = p.cogs;
    if (p.fulfillment != null) $("r-fulfill").value = p.fulfillment;
    if (p.platform_rate != null) $("r-platform").value = p.platform_rate;
    if (p.refund_rate != null) $("r-refund").value = p.refund_rate;
    if (p.cac != null) $("r-cac").value = p.cac;
    if (p.fixed_cost != null) $("r-fixed").value = p.fixed_cost;
    if (p.ad_budget != null) $("r-budget").value = p.ad_budget;
    renderRoi(item.result);
  } else if (item.agent === "intel") {
    switchTab("intel");
    if (p.q != null) $("i-query").value = p.q;
    if (p.sector && $("i-sector")) $("i-sector").value = p.sector;
    renderIntel(item.result);
  }
}

function clearCampaignAdvFields() {
  ["c-brand", "c-category", "c-audience", "c-budget", "c-usp", "c-goal", "c-tone"].forEach((id) => {
    if ($(id)) $(id).value = "";
  });
  preparedCampaignCache = null;
  if ($("confirmCampaignBtn")) $("confirmCampaignBtn").style.display = "none";
  if ($("c-adv-note")) {
    $("c-adv-note").classList.remove("ready");
    $("c-adv-note").textContent = "以上全部选填，默认留空即可；点「先识别需求」会自动帮你填好供核对修改。";
  }
}

function fillCampaignAdvFields(b) {
  if (!b) return;
  if (b.brand != null) $("c-brand").value = b.brand;
  if (b.category != null) $("c-category").value = b.category;
  if (b.audience != null) $("c-audience").value = b.audience;
  if (b.budget_wan != null) $("c-budget").value = b.budget_wan;
  if (b.usp != null) $("c-usp").value = b.usp;
  if (b.goal != null) $("c-goal").value = b.goal;
  if (b.tone != null) $("c-tone").value = b.tone;
}

function setCampaignAdvOpen(open) {
  const p = $("campaignAdvPanel");
  if (!p) return;
  p.style.display = open ? "block" : "none";
  $("c-adv-toggle").classList.toggle("active", open);
  $("c-adv-toggle").textContent = open ? "⚙️ 收起详细参数 ▴" : "⚙️ 微调详细参数 ▾";
}

function clearContentAdvFields() {
  ["ct-product", "ct-features", "ct-scenario", "ct-tone"].forEach((id) => {
    if ($(id)) $(id).value = "";
  });
  preparedContentCache = null;
  if ($("confirmContentBtn")) $("confirmContentBtn").style.display = "none";
  if ($("ct-adv-note")) {
    $("ct-adv-note").classList.remove("ready");
    $("ct-adv-note").textContent = "以上全部选填，默认留空即可；点「先识别卖点」会自动帮你填好供核对修改。";
  }
}

function fillContentAdvFields(b) {
  if (!b) return;
  if (b.product != null) $("ct-product").value = b.product;
  if (b.features != null) $("ct-features").value = b.features;
  if (b.scenario != null) $("ct-scenario").value = b.scenario;
  if (b.tone != null) $("ct-tone").value = b.tone;
}

function setContentAdvOpen(open) {
  const p = $("contentAdvPanel");
  if (!p) return;
  p.style.display = open ? "block" : "none";
  $("ct-adv-toggle").classList.toggle("active", open);
  $("ct-adv-toggle").textContent = open ? "⚙️ 收起详细参数 ▴" : "⚙️ 微调详细参数 ▾";
}

function renderCampaign(d) {
  lastCampaign = d;
  const handoffBtns = `
    <button class="btn ghost sm" id="copyCampaignMdResult">复制 Markdown</button>
    <button class="btn cobalt sm" id="toContentBtn">一键去写推广文案 →</button>
    <button class="btn ghost sm" id="toRoiBtn">去算账看赚不赚 →</button>
  `;
  const refs = d.referenced_samples || [];
  const apps = d.case_applications || [];
  const risks = d.risks || [];

  const caseAppsHtml = apps.length
    ? `
      <div class="section-h" style="margin-top:0;"><span class="section-h-title">本次方案具体借鉴了哪些同行打法</span></div>
      <div class="case-app-list">
        ${apps.map((a) => `
          <div class="case-app-card">
            <div class="case-app-left" ${a.case_id ? `data-case-id="${esc(a.case_id)}"` : ""}>
              <span>参考案例 · ${esc(a.case_id || "智库标杆")}（点看原文）</span>
              <strong>${esc(a.case_title || "行业案例")}</strong>
              <small>学人家的招：${esc(a.borrowed)}</small>
            </div>
            <div class="case-app-arrow">→</div>
            <div class="case-app-right">
              <span>落地用到你这单</span>
              <div>${esc(a.applied_to_you)}</div>
            </div>
          </div>
        `).join("")}
      </div>
    `
    : "";

  $("campaignOutput").innerHTML = `
    ${modeStripHtml(d.mode, d.mode_label, d.llm_meta, handoffBtns)}
    <div class="big-idea-banner">
      <div class="eyebrow">一句话核心打法</div>
      <h3>${esc(d.big_idea)}</h3>
      <p>${esc(d.insight)}</p>
    </div>
    ${inlineRagStripHtml(refs, `参考的 ${refs.length} 篇案例（点开看全文）：`)}

    <div class="result-subtabs">
      <button class="r-tab active" data-rtab="play">① 核心打法与口号</button>
      <button class="r-tab" data-rtab="plan">② 排期与预算 (¥${esc(d.budget_wan)}万)</button>
      <button class="r-tab" data-rtab="refs">③ 案例借鉴(${apps.length}) &amp; 止损(${risks.length})</button>
      <button class="r-tab" data-rtab="all">展开全部</button>
    </div>

    <div class="r-pane active" data-rpane="play">
      <div class="slogan-grid">
        ${(d.slogans || []).map((s) => `<div class="slogan-card"><span>${esc(s.style)}</span><p>${esc(s.copy)}</p></div>`).join("")}
      </div>
      <div class="section-h"><span class="section-h-title">怎么把货卖出去（3 个核心打法）</span></div>
      <div class="mech-grid">
        ${(d.o2o_mechanics || []).map((m) => `<div class="mech-card"><strong>${esc(m.touchpoint)}</strong><p>${esc(m.action)}</p><span class="mech-kpi">验收指标：${esc(m.kpi)}</span></div>`).join("")}
      </div>
    </div>

    <div class="r-pane" data-rpane="plan">
      <div class="section-h" style="margin-top:0;"><span class="section-h-title">分阶段照着干（执行排期）</span></div>
      <div class="timeline-grid">
        ${(d.timeline || []).map((t) => `<div class="phase-card"><strong>${esc(t.phase)}</strong><em>${esc(t.focus)}</em><ul>${(t.actions || []).map((a) => `<li>${esc(a)}</li>`).join("")}</ul></div>`).join("")}
      </div>
      <div class="section-h"><span class="section-h-title">钱怎么花最不亏（总预算 ¥${esc(d.budget_wan)} 万）</span></div>
      <table class="budget-table">
        <thead><tr><th>花钱去向</th><th>占比</th><th>金额</th><th>具体怎么花（单价 / 量级）</th></tr></thead>
        <tbody>
          ${(d.budget_rows || []).map((b) => `<tr><td><strong>${esc(b.item)}</strong></td><td class="num">${esc(b.ratio_pct)}%</td><td class="num">¥${esc(b.amount_wan)}万</td><td>${esc(b.note)}</td></tr>`).join("")}
        </tbody>
      </table>
    </div>

    <div class="r-pane" data-rpane="refs">
      ${caseAppsHtml}
      ${risks.length ? `
        <div class="section-h"><span class="section-h-title">防亏钱止损红线</span></div>
        <div class="risk-list">${risks.map((r) => `<div class="risk-item">${esc(r)}</div>`).join("")}</div>
      ` : ""}
    </div>
  `;

  wireResultSubtabs($("campaignOutput"));
  $("campaignOutput").querySelectorAll("[data-case-id]").forEach((el) => {
    el.addEventListener("click", () => openCaseModal(el.dataset.caseId));
  });
  $("copyCampaignMdResult").addEventListener("click", (e) => copyText(lastCampaign?.markdown || "", e.target, "复制 Markdown"));

  $("toContentBtn").addEventListener("click", () => {
    $("ct-prompt").value = `帮我给「${d.brand}」写推广文案，核心卖点是：${d.usp || ""}，主要给「${d.audience}」看，核心打法是「${d.big_idea}」，风格要：${d.tone || "真诚接地气"}。`;
    syncComposerState("ct-prompt", "ct-clear-btn", "ct-char-hint");
    clearContentAdvFields();
    const bar = $("contentHandoffBar");
    bar.style.display = "flex";
    bar.innerHTML = `
      <div class="pinned-handoff-info">
        <span class="ph-tag">✓ 已把刚做的活动方案带过来了</span>
        <strong>${esc(d.brand || "")}</strong>
        <p>产品、卖点、人群和核心打法已经自动帮你填进上方大框，直接点右侧按钮即可出全套文案。</p>
      </div>
      <div class="pinned-handoff-actions">
        <button class="btn primary sm" id="runContentNowBtn">⚡ 立刻生成全套文案</button>
        <button class="btn ghost sm" id="closeContentHandoff">关闭</button>
      </div>
    `;
    $("runContentNowBtn").addEventListener("click", () => runContent(false));
    $("closeContentHandoff").addEventListener("click", () => { bar.style.display = "none"; });
    switchTab("content");
    flashFields(["ct-prompt"]);
  });

  $("toRoiBtn").addEventListener("click", () => {
    $("r-product").value = d.brand || "";
    if (d.budget_wan) $("r-budget").value = Math.round(d.budget_wan * 10000 * 0.4);
    switchTab("roi");
    flashFields(["r-product", "r-budget"]);
  });
}

function getCampaignPayload(useLlm) {
  return {
    raw_prompt: ($("c-prompt").value || "").trim(),
    brand: $("c-brand").value.trim(),
    category: $("c-category").value.trim(),
    audience: $("c-audience").value.trim(),
    budget_wan: $("c-budget").value ? parseFloat($("c-budget").value) : null,
    usp: $("c-usp").value.trim(),
    goal: $("c-goal").value.trim(),
    tone: $("c-tone").value.trim(),
    pinned_reference: pinnedCampaignRef,
    use_llm: useLlm,
  };
}

async function prepareCampaignOnly() {
  const rawPrompt = ($("c-prompt").value || "").trim();
  if (!rawPrompt && !$("c-brand").value.trim()) {
    flashFields(["c-prompt"]);
    $("c-prompt").focus();
    return;
  }
  const btn = $("prepareCampaignBtn");
  const useLlm = isLlmEnabled();
  btn.disabled = true;
  btn.textContent = "识别中…";
  const t0 = performance.now();

  showAgentDock({
    step1: { status: "running", badge: "识别中…", desc: "正在把你的大白话拆解为结构化参数…" },
    step2: { status: "pending", badge: "等待中", desc: "准备从商业案例智库匹配最对口的 5 篇品牌案例…" },
    step3: { status: "pending", badge: "等待确认", desc: "等你核对完自动识别的参数后，点「确认无误，按此生成全案」。" },
  }, false);

  try {
    const prep = await apiPost("/api/campaign/prepare", getCampaignPayload(useLlm));
    const tPrep = ((performance.now() - t0) / 1000).toFixed(1);
    preparedCampaignCache = prep;

    // Auto-fill the 7 detail inputs and expand panel for user review & editing!
    fillCampaignAdvFields(prep.brief);
    setCampaignAdvOpen(true);
    $("confirmCampaignBtn").style.display = "inline-flex";
    $("c-adv-note").classList.add("ready");
    $("c-adv-note").textContent = "✓ AI 已根据你的话自动识别并填好上面参数，可直接修改任意一项，确认后点右侧按钮生成全案！";
    flashFields(["c-brand", "c-category", "c-audience", "c-budget", "c-usp", "c-goal", "c-tone"]);

    showAgentDock({
      brief: prep.brief,
      refs: prep.referenced_samples || [],
      step1: { status: "done", badge: `${tPrep}s`, desc: "已自动拆解并回填到下方参数框，你可以自由微调：" },
      step2: { status: "done", badge: `命中 ${(prep.referenced_samples || []).length} 篇`, desc: "已提前从商业案例智库为你翻出对口品牌案例（点胶囊可先看）：" },
      step3: { status: "pending", badge: "等你确认", desc: "核对下方参数无误后，点击「✅ 确认无误，按此生成全案 →」即可开始写方案。" },
    }, false);
  } catch (err) {
    $("campaignOutput").innerHTML = `<div class="risk-item">需求识别失败：${esc(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "✨ 先识别需求（确认再出案）";
  }
}

async function runCampaign(fromConfirm = false) {
  const rawPrompt = ($("c-prompt").value || "").trim();
  if (!rawPrompt && !$("c-brand").value.trim()) {
    flashFields(["c-prompt"]);
    $("c-prompt").focus();
    return;
  }

  const btn = $("runCampaignBtn");
  const confirmBtn = $("confirmCampaignBtn");
  const useLlm = isLlmEnabled();
  btn.disabled = true;
  if (confirmBtn) confirmBtn.disabled = true;
  btn.textContent = "正在翻案例策划…";
  const out = $("campaignOutput");
  const basePayload = getCampaignPayload(useLlm);

  const t0 = performance.now();
  try {
    let prep;
    let tPrep;
    if (fromConfirm && preparedCampaignCache) {
      // User already reviewed/edited the 7 fields: build confirmed brief from current inputs
      const confirmedBrief = {
        ...preparedCampaignCache.brief,
        brand: basePayload.brand || preparedCampaignCache.brief.brand,
        category: basePayload.category || preparedCampaignCache.brief.category,
        audience: basePayload.audience || preparedCampaignCache.brief.audience,
        budget_wan: basePayload.budget_wan || preparedCampaignCache.brief.budget_wan,
        usp: basePayload.usp || preparedCampaignCache.brief.usp,
        goal: basePayload.goal || preparedCampaignCache.brief.goal,
        tone: basePayload.tone || preparedCampaignCache.brief.tone,
      };
      // Re-run quick RAG retrieval in case user edited brand/category/goal (use_llm=false so instant!)
      prep = await apiPost("/api/campaign/prepare", { ...confirmedBrief, raw_prompt: "", pinned_reference: pinnedCampaignRef, use_llm: false });
      prep.brief = confirmedBrief;
      tPrep = "已确认";
    } else {
      showAgentDock({
        step1: { status: "running", badge: "进行中…", desc: "正在把你的大白话拆成产品、预算、买单人群和卖点…" },
        step2: { status: "pending", badge: "等待中", desc: "准备从商业案例智库里检索最对口的品牌打法…" },
        step3: { status: "pending", badge: "等待中", desc: "等待检索出案例后，由 DeepSeek 结合案例定制方案…" },
      }, false);
      out.innerHTML = loadingHtml("上方流程栏正在实时展示 Agent 思考步骤…", "第 1–2 步会自动识别并补全参数，同时亮出翻出的 5 篇同行案例。");
      prep = await apiPost("/api/campaign/prepare", basePayload);
      tPrep = `${((performance.now() - t0) / 1000).toFixed(1)}s`;
      // Auto-populate the 7 fields so user can see what AI recognized and tweak anytime
      fillCampaignAdvFields(prep.brief);
      $("c-adv-note").classList.add("ready");
      $("c-adv-note").textContent = "✓ 以上为 AI 刚才自动识别的参数，改完任意一项可直接重新生成。";
    }

    const pipeState = {
      brief: prep.brief,
      refs: prep.referenced_samples || [],
      step1: { status: "done", badge: tPrep, desc: "已确认/自动补全完整 Brief（点「⚙️ 微调详细参数」可随时查看或修改）：" },
      step2: { status: "done", badge: `命中 ${(prep.referenced_samples || []).length} 篇`, desc: "已从商业案例智库翻出最对口的品牌案例（点任意胶囊可看原拆解）：" },
      step3: { status: "running", badge: "思考中…", desc: useLlm ? "DeepSeek 正在吸收上面 5 篇同行案例，为你定制说人话的执行打法与精准预算…" : "正在运行本地规则引擎…" },
    };
    showAgentDock(pipeState, false);
    out.innerHTML = loadingHtml("DeepSeek 正在结合上述 5 篇同行案例写方案…", "大约需要 10–18 秒，期间可点击上方流程栏里的案例胶囊先看拆解。");

    const d = await apiPost("/api/campaign", {
      ...basePayload,
      prepared_brief: prep.brief,
      prepared_refs: prep.referenced_samples,
    });
    const tGen = d.llm_meta && d.llm_meta.latency_ms ? `${(d.llm_meta.latency_ms / 1000).toFixed(1)}s` : "完成";
    pipeState.step3 = { status: "done", badge: tGen, desc: "方案已生成并自动最小化流程栏，随时可点右上角「展开流程」复看。" };

    preparedCampaignCache = null;
    $("confirmCampaignBtn").style.display = "none";
    setCampaignAdvOpen(false);
    showAgentDock(pipeState, true);
    renderCampaign(d);
    refreshHistory();
  } catch (err) {
    out.innerHTML = `<div class="risk-item">策划生成失败：${esc(err.message)}，请检查本地服务是否正常运行。</div>`;
  } finally {
    btn.disabled = false;
    if (confirmBtn) confirmBtn.disabled = false;
    btn.textContent = "🚀 直接生成";
  }
}

/* ==================== AGENT 04: INTEL (BRAND CASE KB) ==================== */
function renderIntel(d) {
  if ($("datasetCharsHint")) {
    const trHint = d.transcribed_dataset ? `，含 ${d.transcribed_dataset} 篇完整分析全文` : "";
    $("datasetCharsHint").textContent = d.total_dataset
      ? `已归档 ${d.rich_dataset}/${d.total_dataset} 篇结构化品牌拆解案例${trHint}`
      : "按 7 大行业赛道归档，01 / 02 / 03 每次生成都会自动从这里检索对口品牌案例";
  }

  if ($("i-sector") && $("i-sector").options.length <= 1 && d.sectors) {
    d.sectors.forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.name;
      opt.textContent = `${s.name} (${s.count} 篇)`;
      $("i-sector").appendChild(opt);
    });
  }

  $("intelKpis").innerHTML = `
    <div class="kpi-box"><span>商业案例总储量</span><strong>${d.total_dataset} 篇</strong><small>PulseMKT 内部策略智库</small></div>
    <div class="kpi-box"><span>深度拆解案例</span><strong>${d.rich_dataset} 篇</strong><small>结构化模块 + 策略全文</small></div>
    <div class="kpi-box"><span>覆盖行业赛道</span><strong>${(d.sectors || []).length} 大赛道</strong><small>美妆 / 咖啡茶饮 / 运动服饰 / 餐饮等</small></div>
    <div class="kpi-box"><span>当前命中案例</span><strong>${d.matched_count} 篇</strong><small>常见结构：${esc((d.top_hooks[0] || {}).name || "—")}</small></div>
  `;
  $("hookBars").innerHTML = (d.top_hooks || []).map((h) => `
    <div class="bar-item"><div class="bar-top"><span>${esc(h.name)}</span><span>${h.count} 篇 · ${h.ratio}%</span></div>
    <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, h.ratio)}%"></div></div></div>
  `).join("");

  $("tagCloud").innerHTML = (d.top_tags || []).map((t) => `<button class="t-pill" data-tag="${esc(t.tag)}">#${esc(t.tag)}<b>${t.count}</b></button>`).join("");
  $("tagCloud").querySelectorAll(".t-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      $("i-query").value = pill.dataset.tag;
      $("i-query-clear").style.display = "grid";
      runIntel(false);
    });
  });

  $("intelIdeaBadge").textContent = d.mode === "llm_live" ? "✨ DEEPSEEK 已提炼" : "本地概览（未调 AI）";
  $("intelSynthesis").textContent = d.synthesis || "";

  $("intelIdeas").innerHTML = (d.recommended_ideas || []).map((id, idx) => `
    <div class="idea-card">
      <div class="idea-card-top">
        <span>${esc(id.angle)} · ${esc(id.format)}</span>
        <button class="btn cobalt sm" data-idea-idx="${idx}">以此方向策划 →</button>
      </div>
      <strong>${esc(id.headline)}</strong>
      <small>${esc(id.why)}</small>
      ${id.inspired_by ? `<div class="idea-ref">关联案例：${esc(id.inspired_by)}</div>` : ""}
    </div>
  `).join("");

  $("intelIdeas").querySelectorAll("[data-idea-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idea = d.recommended_ideas[parseInt(btn.dataset.ideaIdx, 10)];
      if (!idea) return;
      const kw = ($("i-query").value || "").trim();
      const sector = ($("i-sector") ? $("i-sector").value : "ALL");
      const topic = kw || (sector !== "ALL" ? sector : "消费品");
      $("c-prompt").value = `我想借鉴「${idea.headline}」这个思路来推广我的【${topic}产品】（这里改成你的产品名和预算，比如预算 5 万），请帮我出一套接地气的落地方案。`;
      syncComposerState("c-prompt", "c-clear-btn", "c-char-hint");
      clearCampaignAdvFields();
      setPinnedCampaignRef({
        angle: idea.angle,
        headline: idea.headline,
        why: idea.why,
        inspired_by: idea.inspired_by,
        case_id: idea.case_id || "",
      });
      switchTab("campaign");
      flashFields(["c-prompt"]);
      $("c-prompt").focus();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  });

  $("sampleCountTag").textContent = `SHOWING ${(d.samples || []).length} / ${d.matched_count}`;
  $("sampleList").innerHTML = (d.samples || []).map((s) => {
    const richTag = s.has_rich_content
      ? `<span class="rich-pill">${s.chapters_count ? `${s.chapters_count} 策略模块` : "完整拆解"}</span>`
      : `<span class="rich-pill light">待补全</span>`;
    return `
      <div class="sample-card" data-case-id="${esc(s.id)}">
        <div class="sample-meta">
          <span><strong>${esc(s.sector)}</strong> · ${esc(s.id)}</span>
          ${richTag}
        </div>
        <strong>${esc(s.title)}</strong>
        ${s.abstract ? `<p class="sample-abs">${esc(s.abstract)}</p>` : `<p class="sample-abs">暂无详细拆解正文。</p>`}
        <div class="sample-stats-row">
          <span>${esc(s.quality_tier)} · 指数 ${s.ref_score}</span>
          <span>${s.has_transcript ? "已含完整拆解 ✓" : esc(s.date)}</span>
        </div>
        <div class="sample-hooks">${(s.hooks || []).slice(0, 3).map((h) => `<span>${esc(h)}</span>`).join("")}</div>
      </div>
    `;
  }).join("");

  $("sampleList").querySelectorAll("[data-case-id]").forEach((card) => {
    card.addEventListener("click", () => openCaseModal(card.dataset.caseId));
  });
}

async function runIntel(useLlm = false) {
  const q = encodeURIComponent($("i-query").value || "");
  const sector = encodeURIComponent($("i-sector") ? $("i-sector").value : "ALL");
  const sort = encodeURIComponent($("i-sort") ? $("i-sort").value : "score");
  const onlyRich = $("i-only-rich") && $("i-only-rich").checked ? 1 : 0;
  const aiBtn = $("runIntelAiBtn");
  const actualLlm = useLlm && isLlmEnabled();
  if (actualLlm) {
    aiBtn.disabled = true;
    aiBtn.textContent = "DeepSeek 总结中…";
    $("intelIdeas").innerHTML = loadingHtml("DeepSeek 正在研读命中的行业案例…", "正在把这批案例的共性打法提炼成 3 个可直接拿去策划的切入点。");
  }
  try {
    const d = await apiGet(`/api/intel?q=${q}&sector=${sector}&sort=${sort}&only_rich=${onlyRich}&limit=15&use_llm=${actualLlm ? 1 : 0}`);
    renderIntel(d);
    if (actualLlm) refreshHistory();
  } catch (err) {
    $("intelIdeas").innerHTML = `<div class="risk-item">洞察拆解失败：${esc(err.message)}</div>`;
  } finally {
    aiBtn.disabled = false;
    aiBtn.textContent = "✨ DeepSeek 总结共性打法";
  }
}

async function openCaseModal(caseId) {
  const modal = $("caseModal");
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
  $("modalTitle").textContent = "正在加载案例拆解…";
  $("modalBody").innerHTML = loadingHtml("读取内部案例智库详情…", "加载核心摘要、策略模块与分析全文…");

  try {
    const c = await apiGet(`/api/cases/${encodeURIComponent(caseId)}`);
    $("modalMeta").textContent = `${c.id} · ${c.sector} · ${c.quality_tier}（参考指数 ${c.ref_score}）`;
    $("modalTitle").textContent = c.title;

    const chaptersHtml = (c.chapters || []).length
      ? `
        <div class="section-h"><span class="section-h-title">核心策略模块拆解</span></div>
        <div class="chapter-list">
          ${c.chapters.map((ch, idx) => `
            <div class="chapter-card">
              <div class="chapter-head">
                <span class="ts-btn">0${idx + 1}</span>
                <strong>${esc(ch.title)}</strong>
              </div>
              ${ch.detail ? `<p class="chapter-detail">${esc(ch.detail)}</p>` : ""}
              ${(ch.points || []).length ? `
                <ul class="chapter-points">
                  ${ch.points.map((p) => `<li>${p.title ? `<b>${esc(p.title)}：</b>` : ""}${esc(p.detail)}</li>`).join("")}
                </ul>
              ` : ""}
            </div>
          `).join("")}
        </div>
      `
      : "";

    const transcriptHtml = c.transcript
      ? `
        <div class="section-h"><span class="section-h-title">深度案例分析全文</span></div>
        <div class="content-block"><div class="content-pre">${esc(c.transcript)}</div></div>
      `
      : "";

    $("modalBody").innerHTML = `
      <div class="modal-stat-bar">
        <div class="stat-badges">
          <span class="stat-badge">${esc(c.sector)}</span>
          <span class="stat-badge">${esc(c.quality_tier)}</span>
          <span class="stat-badge">参考指数 ${c.ref_score}/100</span>
          <span class="stat-badge">${c.chapters_count} 个拆解模块</span>
        </div>
        <div class="mode-actions">
          <button class="btn ghost sm" id="copyCaseTextBtn">复制完整案例</button>
          <button class="btn cobalt sm" id="useCaseForCampaignBtn">套用此案例思路去策划 →</button>
        </div>
      </div>
      ${c.abstract ? `<div class="synthesis-box"><strong>核心策略摘要：</strong>${esc(c.abstract)}</div>` : ""}
      ${chaptersHtml}
      ${transcriptHtml}
      ${(c.tags || []).length ? `<div class="tag-cloud" style="margin-top:14px;">${c.tags.map((t) => `<span class="t-pill">#${esc(t)}</span>`).join("")}</div>` : ""}
    `;

    $("copyCaseTextBtn").addEventListener("click", (e) => {
      copyText(`[${c.id} · ${c.sector}] ${c.title}\n\n${c.full_content || c.title}`, e.target, "复制完整案例");
    });

    $("useCaseForCampaignBtn").addEventListener("click", () => {
      closeCaseModal();
      $("c-prompt").value = `我想借鉴 [${c.id}]《${c.title}》里的核心打法，来推广我的【这里改成你的产品和预算，例如 99 元新品，预算 5 万】，帮我出一套落地方案。`;
      syncComposerState("c-prompt", "c-clear-btn", "c-char-hint");
      clearCampaignAdvFields();
      setPinnedCampaignRef({
        case_id: c.id,
        title: c.title,
        headline: `借鉴《${c.title}》核心打法进行落地策划`,
        why: (c.abstract || "").slice(0, 120),
        inspired_by: `《${c.title}》`,
        angle: c.sector,
      });
      switchTab("campaign");
      flashFields(["c-prompt"]);
      $("c-prompt").focus();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  } catch (err) {
    $("modalBody").innerHTML = `<div class="risk-item">加载案例详情失败：${esc(err.message)}</div>`;
  }
}

function closeCaseModal() {
  const modal = $("caseModal");
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
}

async function rescanDataDir() {
  const btn = $("rescanDataBtn");
  btn.disabled = true;
  btn.textContent = "正在同步…";
  try {
    const res = await apiPost("/api/intel/rescan", {});
    $("i-sector").innerHTML = `<option value="ALL">全部 7 大行业赛道</option>`;
    $("topIntelCount").textContent = `${res.total_cases} 篇`;
    $("datasetStat").textContent = res.total_cases ? `已挂载 ${res.total_cases} 篇品牌案例` : "案例智库待同步";
    if ($("navIntelSub")) $("navIntelSub").textContent = res.total_cases ? `${res.total_cases} 篇品牌案例 · RAG` : "商业品牌案例 · RAG";
    await runIntel(false);
    btn.textContent = `✓ 已同步 ${res.total_cases} 篇`;
    setTimeout(() => { btn.textContent = "🔄 刷新同步案例库"; }, 2200);
  } catch (err) {
    btn.textContent = "同步失败";
    setTimeout(() => { btn.textContent = "🔄 刷新同步案例库"; }, 2000);
  } finally {
    btn.disabled = false;
  }
}

/* ==================== AGENT 03: CONTENT FACTORY ==================== */
function renderContent(d) {
  lastContent = d;
  const xhsCopyText = `${(d.xiaohongshu.ab_titles || [])[0]?.title || ""}\n\n${d.xiaohongshu.body || ""}\n\n【置顶评论】\n${d.xiaohongshu.pinned_comment || ""}`;
  const enCopyText = `Amazon Bullets:\n${(d.global_english.amazon_bullets || []).map((b) => `- ${b}`).join("\n")}\n\nTikTok Hook:\n${d.global_english.tiktok_hook || ""}\n\nInstagram Caption:\n${d.global_english.instagram_caption || ""}`;
  const refs = d.referenced_samples || [];

  $("contentOutput").innerHTML = `
    ${modeStripHtml(d.mode, d.mode_label, d.llm_meta)}
    ${d.rag_takeaway ? `<div class="synthesis-box"><strong>💡 本次文案借鉴思路：</strong>${esc(d.rag_takeaway)}</div>` : ""}
    ${inlineRagStripHtml(refs, `参考的 ${refs.length} 篇案例：`)}

    <div class="result-subtabs">
      <button class="r-tab active" data-rtab="xhs">小红书笔记</button>
      <button class="r-tab" data-rtab="dy">抖音 20s 分镜</button>
      <button class="r-tab" data-rtab="en">出海英文文案</button>
      <button class="r-tab" data-rtab="trans">卖点人话翻译</button>
      <button class="r-tab" data-rtab="all">展开全部</button>
    </div>

    <div class="r-pane active" data-rpane="xhs">
      <div class="section-h" style="margin-top:0;">
        <span class="section-h-title">小红书 3 个备选标题 + 可直接发正文 + 置顶评论</span>
        <button class="btn ghost sm" id="copyXhsBtn">复制小红书全文</button>
      </div>
      <div class="slogan-grid">${(d.xiaohongshu.ab_titles || []).map((a) => `<div class="slogan-card"><span>${esc(a.variant)}</span><p>${esc(a.title)}</p></div>`).join("")}</div>
      <div class="content-block">
        <div class="content-pre">${esc(d.xiaohongshu.body)}</div>
        <div class="pinned-box"><strong>置顶评论（引导问链接）：</strong>${esc(d.xiaohongshu.pinned_comment)}</div>
      </div>
    </div>

    <div class="r-pane" data-rpane="dy">
      <div class="section-h" style="margin-top:0;"><span class="section-h-title">抖音 20 秒短视频分镜（照着拍就行）</span></div>
      <div class="mech-grid" style="grid-template-columns:repeat(2,1fr);">
        ${(d.douyin_storyboard || []).map((s) => `<div class="mech-card"><strong>${esc(s.time)}</strong><p>拍什么：${esc(s.visual)}</p><span class="mech-kpi">怎么说：${esc(s.copy)}</span></div>`).join("")}
      </div>
    </div>

    <div class="r-pane" data-rpane="en">
      <div class="section-h" style="margin-top:0;">
        <span class="section-h-title">出海英文文案（Amazon / TikTok / Instagram）</span>
        <button class="btn ghost sm" id="copyEnBtn">复制英文文案包</button>
      </div>
      <div class="content-block">
        <strong>Amazon Bullets:</strong>
        <ul style="margin:6px 0 12px;padding-left:18px;font-size:12.4px;">
          ${(d.global_english.amazon_bullets || []).map((b) => `<li style="margin-bottom:4px;">${esc(b)}</li>`).join("")}
        </ul>
        <div style="margin-bottom:10px;"><strong>TikTok Hook:</strong> <span style="font-size:12.5px;">${esc(d.global_english.tiktok_hook)}</span></div>
        <div><strong>Instagram Caption:</strong><div class="content-pre">${esc(d.global_english.instagram_caption)}</div></div>
      </div>
    </div>

    <div class="r-pane" data-rpane="trans">
      <div class="section-h" style="margin-top:0;"><span class="section-h-title">把干巴巴卖点翻译成消费者听得懂的人话</span></div>
      <table class="budget-table">
        <thead><tr><th>原始卖点</th><th>帮顾客解决什么烦心事</th><th>顺口好记金句</th></tr></thead>
        <tbody>${(d.translations || []).map((t) => `<tr><td><strong>${esc(t.spec)}</strong></td><td>${esc(t.scene_pain)}</td><td style="color:#ff5722;font-weight:700;">${esc(t.emotional_hook)}</td></tr>`).join("")}</tbody>
      </table>
    </div>
  `;

  wireResultSubtabs($("contentOutput"));
  $("copyXhsBtn").addEventListener("click", (e) => copyText(xhsCopyText, e.target, "复制小红书全文"));
  $("copyEnBtn").addEventListener("click", (e) => copyText(enCopyText, e.target, "复制英文文案包"));
  $("contentOutput").querySelectorAll("[data-case-id]").forEach((el) => {
    el.addEventListener("click", () => openCaseModal(el.dataset.caseId));
  });
}

function getContentPayload(useLlm) {
  return {
    raw_prompt: ($("ct-prompt").value || "").trim(),
    product: $("ct-product").value.trim(),
    features: $("ct-features").value.trim(),
    scenario: $("ct-scenario").value.trim(),
    tone: $("ct-tone").value.trim(),
    use_llm: useLlm,
  };
}

async function prepareContentOnly() {
  const rawPrompt = ($("ct-prompt").value || "").trim();
  if (!rawPrompt && !$("ct-product").value.trim()) {
    flashFields(["ct-prompt"]);
    $("ct-prompt").focus();
    return;
  }
  const btn = $("prepareContentBtn");
  const useLlm = isLlmEnabled();
  btn.disabled = true;
  btn.textContent = "识别中…";
  const t0 = performance.now();

  showAgentDock({
    isContent: true,
    step1: { status: "running", badge: "识别中…", desc: "正在拆解你的产品、卖点、场景和口吻…" },
    step2: { status: "pending", badge: "等待中", desc: "准备从商业案例智库找同行高共鸣表达切口…" },
    step3: { status: "pending", badge: "等待确认", desc: "等你核对完卖点与场景后，点击「确认无误，生成全平台文案」。" },
  }, false);

  try {
    const prep = await apiPost("/api/content/prepare", getContentPayload(useLlm));
    const tPrep = ((performance.now() - t0) / 1000).toFixed(1);
    preparedContentCache = prep;

    fillContentAdvFields(prep.brief);
    setContentAdvOpen(true);
    $("confirmContentBtn").style.display = "inline-flex";
    $("ct-adv-note").classList.add("ready");
    $("ct-adv-note").textContent = "✓ AI 已自动识别卖点与场景，可按需修改后点右侧按钮生成全平台文案！";
    flashFields(["ct-product", "ct-features", "ct-scenario", "ct-tone"]);

    showAgentDock({
      isContent: true,
      brief: prep.brief,
      refs: prep.referenced_samples || [],
      step1: { status: "done", badge: `${tPrep}s`, desc: "已拆解并回填到下方参数框，可自由修改：" },
      step2: { status: "done", badge: `参考 ${(prep.referenced_samples || []).length} 篇`, desc: "已提前翻出同行相关案例作为表达参考：" },
      step3: { status: "pending", badge: "等你确认", desc: "确认下方卖点和场景无误后，点「✅ 确认无误，生成全平台文案 →」。" },
    }, false);
  } catch (err) {
    $("contentOutput").innerHTML = `<div class="risk-item">卖点识别失败：${esc(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "✨ 先识别卖点（确认再写）";
  }
}

async function runContent(fromConfirm = false) {
  const rawPrompt = ($("ct-prompt").value || "").trim();
  if (!rawPrompt && !$("ct-product").value.trim()) {
    flashFields(["ct-prompt"]);
    $("ct-prompt").focus();
    return;
  }

  const btn = $("runContentBtn");
  const confirmBtn = $("confirmContentBtn");
  const useLlm = isLlmEnabled();
  btn.disabled = true;
  if (confirmBtn) confirmBtn.disabled = true;
  btn.textContent = "正在翻案例写文案…";
  const out = $("contentOutput");
  const basePayload = getContentPayload(useLlm);

  const t0 = performance.now();
  try {
    let prep;
    let tPrep;
    if (fromConfirm && preparedContentCache) {
      const confirmedBrief = {
        ...preparedContentCache.brief,
        product: basePayload.product || preparedContentCache.brief.product,
        features: basePayload.features || preparedContentCache.brief.features,
        scenario: basePayload.scenario || preparedContentCache.brief.scenario,
        tone: basePayload.tone || preparedContentCache.brief.tone,
      };
      prep = await apiPost("/api/content/prepare", { ...confirmedBrief, raw_prompt: "", use_llm: false });
      prep.brief = confirmedBrief;
      tPrep = "已确认";
    } else {
      showAgentDock({
        isContent: true,
        step1: { status: "running", badge: "进行中…", desc: "正在拆解你的产品、卖点和真实使用场景…" },
        step2: { status: "pending", badge: "等待中", desc: "准备从商业案例智库找同行高共鸣表达切口…" },
        step3: { status: "pending", badge: "等待中", desc: "等待生成小红书 + 抖音 + 英文全套文案…" },
      }, false);
      out.innerHTML = loadingHtml("上方流程栏正在实时展示 Agent 翻案例过程…", "第 1–2 步会自动识别卖点并亮出参考案例。");
      prep = await apiPost("/api/content/prepare", basePayload);
      tPrep = `${((performance.now() - t0) / 1000).toFixed(1)}s`;
      fillContentAdvFields(prep.brief);
      $("ct-adv-note").classList.add("ready");
      $("ct-adv-note").textContent = "✓ 以上为 AI 刚才自动识别的参数，改完任意一项可直接重新生成。";
    }

    const pipeState = {
      isContent: true,
      brief: prep.brief,
      refs: prep.referenced_samples || [],
      step1: { status: "done", badge: tPrep, desc: "已确认/自动补全文案核心要素：" },
      step2: { status: "done", badge: `参考 ${(prep.referenced_samples || []).length} 篇`, desc: "已翻出同行相关案例作为表达与卖点参考（点胶囊可看全文）：" },
      step3: { status: "running", badge: "写作中…", desc: "DeepSeek 正在用真人种草口吻写小红书、抖音 20s 脚本和英文卖点…" },
    };
    showAgentDock(pipeState, false);
    out.innerHTML = loadingHtml("DeepSeek 正在创作小红书 + 抖音 + 英文全套文案…", "大约需要 10–15 秒。");

    const d = await apiPost("/api/content", {
      ...basePayload,
      prepared_brief: prep.brief,
      prepared_refs: prep.referenced_samples,
    });
    const tGen = d.llm_meta && d.llm_meta.latency_ms ? `${(d.llm_meta.latency_ms / 1000).toFixed(1)}s` : "完成";
    pipeState.step3 = { status: "done", badge: tGen, desc: "全平台双语内容包已写好，流程栏已自动最小化。" };

    preparedContentCache = null;
    $("confirmContentBtn").style.display = "none";
    setContentAdvOpen(false);
    showAgentDock(pipeState, true);
    renderContent(d);
    refreshHistory();
  } catch (err) {
    out.innerHTML = `<div class="risk-item">内容生成失败：${esc(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    if (confirmBtn) confirmBtn.disabled = false;
    btn.textContent = "🚀 直接生成";
  }
}

/* ==================== AGENT 04: ROI / UE ==================== */
function applyRoiPreset(p) {
  $("r-product").value = p.product_context;
  $("r-price").value = p.price;
  $("r-cogs").value = p.cogs;
  $("r-fulfill").value = p.fulfillment;
  $("r-platform").value = p.platform_rate;
  $("r-refund").value = p.refund_rate;
  $("r-cac").value = p.cac;
  $("r-fixed").value = p.fixed_cost;
  $("r-budget").value = p.ad_budget;
  closeAllPopovers();
  flashFields(["r-product", "r-price", "r-cogs", "r-cac"]);
}

function renderRoi(d) {
  const m = d.metrics;
  const plan = d.action_plan || [];
  const refs = d.referenced_samples || [];
  $("roiOutput").innerHTML = `
    ${modeStripHtml(d.mode, d.mode_label, d.llm_meta)}
    <div class="verdict-banner ${esc(d.verdict_level)}">
      <div><div style="font-size:11px;font-weight:700;letter-spacing:.08em;">盈亏体检结论</div><strong>${esc(d.verdict)}</strong></div>
      <div style="text-align:right;"><div style="font-size:11px;">每卖 1 单实际净赚</div><strong style="font-size:24px;">¥${m.unit_contribution} (${m.contribution_margin_pct}%)</strong></div>
    </div>
    ${inlineRagStripHtml(refs, "本次参考的同行定价/复购案例（点击查看）：")}
    <div class="kpi-grid">
      <div class="kpi-box"><span>买客广告费安全上限</span><strong>¥${m.max_affordable_cac}</strong><small>超过这个数就容易亏</small></div>
      <div class="kpi-box"><span>卖多少单收回前期成本</span><strong>${m.breakeven_orders ?? "无法回本"}</strong><small>覆盖固定花销</small></div>
      <div class="kpi-box"><span>预估投产比 (ROAS)</span><strong>${m.est_roas}x</strong><small>做到 ${m.breakeven_roas}x 以上才保本</small></div>
      <div class="kpi-box"><span>这轮做完预计净赚</span><strong>¥${m.net_profit_est}</strong><small>约 ${m.est_orders} 单 · 流水 ¥${m.est_gmv}</small></div>
    </div>
    <div class="section-h"><span class="section-h-title">每卖 1 单钱都去哪了（成本瀑布）</span></div>
    <table class="budget-table">
      <thead><tr><th>钱的去向</th><th>金额 (¥)</th><th>占卖价比例</th></tr></thead>
      <tbody>${(d.breakdown || []).map((b) => `<tr><td><strong>${esc(b.label)}</strong></td><td class="num" style="color:${b.type === 'result' ? '#0d7a64' : b.value < 0 ? '#ff5722' : '#16181d'}">${b.value >= 0 ? '+' : ''}¥${b.value}</td><td class="num">${((Math.abs(b.value) / m.price) * 100).toFixed(1)}%</td></tr>`).join("")}</tbody>
    </table>
    <div class="section-h"><span class="section-h-title">红线提醒与赚钱杠杆测算</span></div>
    <div class="idea-list">${(d.diagnostics || []).map((g) => `<div class="idea-card"><strong>${esc(g)}</strong></div>`).join("")}</div>
    ${plan.length ? `
      <div class="section-h"><span class="section-h-title">DeepSeek 老板版调优建议（结合同行品牌案例）</span></div>
      ${d.ai_summary ? `<div class="synthesis-box">${esc(d.ai_summary)}</div>` : ""}
      <div class="ai-advice-grid">
        ${plan.map((p) => `<div class="advice-card"><span>${esc(p.lever)}</span><p>${esc(p.action)}</p><small>预期多赚/省下：${esc(p.expected_impact)}</small></div>`).join("")}
      </div>
    ` : ""}
  `;
  $("roiOutput").querySelectorAll("[data-case-id]").forEach((el) => {
    el.addEventListener("click", () => openCaseModal(el.dataset.caseId));
  });
}

async function runRoi(withAi = true) {
  const btn = $("runRoiBtn");
  const useLlm = withAi && isLlmEnabled();
  btn.disabled = true;
  if (useLlm) {
    btn.textContent = "算账 + 翻案例诊断中…";
    $("roiOutput").innerHTML = loadingHtml("正在精确算账并从商业案例智库检索同行提利打法…", "先用精确公式算出利润指标，再由 DeepSeek 结合同行定价/复购案例告诉你先改哪里最赚钱。");
  }
  try {
    const d = await apiPost("/api/roi", {
      product_context: $("r-product").value,
      price: parseFloat($("r-price").value),
      cogs: parseFloat($("r-cogs").value),
      fulfillment: parseFloat($("r-fulfill").value),
      platform_rate: parseFloat($("r-platform").value),
      refund_rate: parseFloat($("r-refund").value),
      cac: parseFloat($("r-cac").value),
      fixed_cost: parseFloat($("r-fixed").value),
      ad_budget: parseFloat($("r-budget").value),
      use_llm: useLlm,
    });
    renderRoi(d);
    refreshHistory();
  } catch (err) {
    $("roiOutput").innerHTML = `<div class="risk-item">测算失败：${esc(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "💰 精确算账 + 同行案例调优";
  }
}

/* ==================== BOOT ==================== */
function bindPopover(btnId, menuId) {
  const btn = $(btnId);
  const menu = $(menuId);
  if (!btn || !menu) return;
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const wasOpen = menu.classList.contains("open");
    closeAllPopovers();
    if (!wasOpen) menu.classList.add("open");
  });
}

async function boot() {
  document.addEventListener("click", closeAllPopovers);
  document.querySelectorAll(".nav-btn").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  $("jumpIntelPill").addEventListener("click", () => switchTab("intel"));

  // Agent Flow Dock controls
  $("toggleAgentDockBtn").addEventListener("click", (e) => {
    e.stopPropagation();
    setAgentDockMinimized(!agentDockMinimized);
  });
  $("agentDockBar").addEventListener("click", () => setAgentDockMinimized(!agentDockMinimized));
  $("closeAgentDockBtn").addEventListener("click", (e) => {
    e.stopPropagation();
    $("agentFlowDock").style.display = "none";
  });

  // History clear
  $("clearHistoryBtn").addEventListener("click", async () => {
    const btn = $("clearHistoryBtn");
    btn.disabled = true;
    try {
      await apiPost("/api/history/clear", {});
      await refreshHistory();
      btn.textContent = "已清空 ✓";
      setTimeout(() => { btn.textContent = "清空"; }, 1400);
    } catch (err) {
      btn.textContent = "失败";
      setTimeout(() => { btn.textContent = "清空"; }, 1600);
    } finally {
      btn.disabled = false;
    }
  });

  // Campaign composer ergonomics
  bindPopover("c-example-btn", "c-example-menu");
  $("c-adv-toggle").addEventListener("click", () => {
    setCampaignAdvOpen($("campaignAdvPanel").style.display === "none");
  });
  $("c-prompt").addEventListener("input", () => syncComposerState("c-prompt", "c-clear-btn", "c-char-hint"));
  $("c-prompt").addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); runCampaign(false); }
  });
  $("c-clear-btn").addEventListener("click", () => {
    $("c-prompt").value = "";
    clearCampaignAdvFields();
    syncComposerState("c-prompt", "c-clear-btn", "c-char-hint");
    $("c-prompt").focus();
  });
  $("prepareCampaignBtn").addEventListener("click", prepareCampaignOnly);
  $("confirmCampaignBtn").addEventListener("click", () => runCampaign(true));
  $("runCampaignBtn").addEventListener("click", () => runCampaign(false));

  // Content composer ergonomics
  bindPopover("ct-example-btn", "ct-example-menu");
  $("ct-adv-toggle").addEventListener("click", () => {
    setContentAdvOpen($("contentAdvPanel").style.display === "none");
  });
  $("ct-prompt").addEventListener("input", () => syncComposerState("ct-prompt", "ct-clear-btn", "ct-char-hint"));
  $("ct-prompt").addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); runContent(false); }
  });
  $("ct-clear-btn").addEventListener("click", () => {
    $("ct-prompt").value = "";
    clearContentAdvFields();
    syncComposerState("ct-prompt", "ct-clear-btn", "ct-char-hint");
    $("ct-prompt").focus();
  });
  $("prepareContentBtn").addEventListener("click", prepareContentOnly);
  $("confirmContentBtn").addEventListener("click", () => runContent(true));
  $("runContentBtn").addEventListener("click", () => runContent(false));

  // ROI presets & actions
  bindPopover("r-preset-btn", "r-preset-menu");
  $("runRoiBtn").addEventListener("click", () => runRoi(true));
  $("runRoiFastBtn").addEventListener("click", () => runRoi(false));

  // Intel controls
  $("filterIntelBtn").addEventListener("click", () => runIntel(false));
  $("runIntelAiBtn").addEventListener("click", () => runIntel(true));
  if ($("quickIntelAiBtn")) $("quickIntelAiBtn").addEventListener("click", () => runIntel(true));
  $("rescanDataBtn").addEventListener("click", rescanDataDir);
  $("i-query").addEventListener("input", () => {
    $("i-query-clear").style.display = $("i-query").value ? "grid" : "none";
  });
  $("i-query-clear").addEventListener("click", () => {
    $("i-query").value = "";
    $("i-query-clear").style.display = "none";
    runIntel(false);
  });
  $("i-query").addEventListener("keydown", (e) => { if (e.key === "Enter") runIntel(false); });
  $("i-sector").addEventListener("change", () => runIntel(false));
  $("i-sort").addEventListener("change", () => runIntel(false));
  $("i-only-rich").addEventListener("change", () => runIntel(false));

  // Case modal
  $("closeCaseModal").addEventListener("click", closeCaseModal);
  $("caseModal").addEventListener("click", (e) => { if (e.target === $("caseModal")) closeCaseModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeCaseModal(); closeAllPopovers(); } });

  const [health, presets] = await Promise.all([apiGet("/api/health"), apiGet("/api/presets")]);
  PRESETS = presets.presets || {};
  QUICK_EXAMPLES = presets.quick_examples || [];
  CONTENT_EXAMPLES = presets.content_examples || [];
  ROI_PRESETS = presets.roi_presets || [];

  // Populate compact popover example menus
  const cMenu = $("c-example-menu");
  QUICK_EXAMPLES.forEach((ex) => {
    const b = document.createElement("button");
    b.className = "popover-item";
    b.type = "button";
    b.innerHTML = `<strong>${esc(ex.label)}</strong><small>${esc(ex.prompt)}</small>`;
    b.addEventListener("click", () => {
      $("c-prompt").value = ex.prompt;
      clearCampaignAdvFields();
      syncComposerState("c-prompt", "c-clear-btn", "c-char-hint");
      closeAllPopovers();
      flashFields(["c-prompt"]);
      $("c-prompt").focus();
    });
    cMenu.appendChild(b);
  });

  const ctMenu = $("ct-example-menu");
  CONTENT_EXAMPLES.forEach((ex) => {
    const b = document.createElement("button");
    b.className = "popover-item";
    b.type = "button";
    b.innerHTML = `<strong>${esc(ex.label)}</strong><small>${esc(ex.prompt)}</small>`;
    b.addEventListener("click", () => {
      $("ct-prompt").value = ex.prompt;
      clearContentAdvFields();
      syncComposerState("ct-prompt", "ct-clear-btn", "ct-char-hint");
      closeAllPopovers();
      flashFields(["ct-prompt"]);
      $("ct-prompt").focus();
    });
    ctMenu.appendChild(b);
  });

  const rMenu = $("r-preset-menu");
  ROI_PRESETS.forEach((p) => {
    const b = document.createElement("button");
    b.className = "popover-item";
    b.type = "button";
    b.innerHTML = `<strong>${esc(p.label)}</strong><small>卖价 ¥${p.price} · 成本 ¥${p.cogs} · 买客广告 ¥${p.cac} · 退货 ${p.refund_rate}%</small>`;
    b.addEventListener("click", () => applyRoiPreset(p));
    rMenu.appendChild(b);
  });

  LLM_CONFIGURED = Boolean(health.llm && health.llm.configured);
  $("engineStatus").textContent = LLM_CONFIGURED ? `已直连 ${health.llm.provider} (${health.llm.model})` : "未配置 API Key（本地模式）";
  $("engineDot").classList.toggle("warn", !LLM_CONFIGURED);
  $("globalUseLlm").checked = LLM_CONFIGURED;
  $("globalUseLlm").disabled = !LLM_CONFIGURED;
  $("datasetStat").textContent = health.intel_records ? `已挂载 ${health.intel_records} 篇品牌案例` : "案例智库待同步";
  $("topIntelCount").textContent = health.intel_records ? `${health.intel_records} 篇` : "待同步";
  if ($("navIntelSub")) $("navIntelSub").textContent = health.intel_records ? `${health.intel_records} 篇品牌案例 · RAG` : "商业品牌案例 · RAG";
  $("topModeLabel").textContent = LLM_CONFIGURED ? `${health.llm.provider} Live` : "本地规则";

  const params = new URLSearchParams(location.search);
  const startTab = params.get("tab");
  if (startTab && TAB_META[startTab]) switchTab(startTab);

  await Promise.all([runIntel(false), refreshHistory()]);
}

boot();

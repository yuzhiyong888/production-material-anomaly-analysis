(function () {
  "use strict";

  const state = {
    scale: "demo",
    overview: null,
    activeView: "command",
    selectedOwner: "全部",
    issuePage: 1,
    issuePageSize: 50,
    issueTotalPages: 1,
    issueTotal: 0,
    facets: null,
    drawerIssueKey: "",
    drawerPage: 1,
  };

  const viewMeta = {
    command: ["风险指挥台", "将海量缺件记录压缩为可执行问题，按风险与责任分派"],
    issues: ["优先处理队列", "按风险、责任、交期和采购组筛选，只处理最值得处理的问题"],
    analytics: ["分布与根因", "用帕累托和热力图定位关键物料、集中周度与采购组"],
    data: ["数据与规则", "导入企业真实三表，配置订单组合与异常关键词"],
  };

  function $(id) { return document.getElementById(id); }
  function esc(value) {
    if (value === null || value === undefined) return "";
    return String(value).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function fmt(value) {
    const num = Number(value || 0);
    return Number.isInteger(num) ? num.toLocaleString("zh-CN") : num.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  }
  function status(message, type) {
    const el = $("globalStatus");
    el.textContent = message;
    el.className = "global-status " + (type || "info");
  }
  function hideStatus() { $("globalStatus").classList.add("hidden"); }

  function setBusy(isBusy, message) {
    $("btnRunDemo").disabled = isBusy;
    $("btnAnalyzeUpload").disabled = isBusy;
    document.querySelectorAll(".scale-btn").forEach(function (button) { button.disabled = isBusy; });
    if (isBusy) status(message || "正在分析，请稍候…", "info");
  }

  function switchView(viewName) {
    state.activeView = viewName;
    document.querySelectorAll(".view-section").forEach(function (section) {
      section.classList.toggle("active", section.id === "view" + viewName.charAt(0).toUpperCase() + viewName.slice(1));
    });
    document.querySelectorAll(".side-nav-item").forEach(function (button) {
      button.classList.toggle("active", button.getAttribute("data-view") === viewName);
    });
    $("viewTitle").textContent = viewMeta[viewName][0];
    $("viewSubtitle").textContent = viewMeta[viewName][1];
    if (viewName === "issues") fetchIssues(1);
    if (viewName === "command") renderCommandView();
    if (viewName === "analytics") renderAnalyticsView();
  }

  function analyze(useMock, scale, customFormData) {
    setBusy(true, scale === "enterprise" ? "正在生成并分析 5000 台车 / 5 万条缺件的企业级压力数据，首次生成约需数十秒…" : "正在执行三表关联、规则识别与问题聚合…");
    const body = customFormData || new FormData();
    if (useMock) {
      body.append("use_mock", "true");
      body.append("scale", scale);
    }
    fetch("/api/analyze", { method: "POST", body: body })
      .then(function (response) { return response.json(); })
      .then(function (payload) {
        setBusy(false);
        if (!payload.ok) { status(payload.error || "分析失败", "error"); return; }
        state.overview = payload.data;
        state.scale = payload.data.summary.data_scale || scale;
        renderAll();
        const summary = payload.data.summary || {};
        status(
          "分析完成：" + fmt(summary.raw_shortage_records) + " 条原始缺件 → " + fmt(summary.material_rows) +
          " 条物料记录 → " + fmt(summary.compressed_issue_count) + " 条聚合问题，耗时 " +
          fmt(summary.analysis_elapsed_ms) + " ms。",
          "success"
        );
        hideStatusAfter(6000);
      })
      .catch(function (error) {
        setBusy(false);
        status("请求异常：" + error.message, "error");
      });
  }

  let statusTimer = null;
  function hideStatusAfter(delay) {
    clearTimeout(statusTimer);
    statusTimer = setTimeout(hideStatus, delay);
  }

  function renderAll() {
    renderScaleUI();
    renderCommandView();
    renderAnalyticsView();
    populateFacets();
    fetchIssues(1);
  }

  function resetWorkspace(message) {
    state.overview = null;
    state.selectedOwner = "全部";
    state.issuePage = 1;
    state.issueTotal = 0;
    state.issueTotalPages = 1;
    state.facets = null;
    state.drawerIssueKey = "";
    closeDrawer();

    $("sideIssueCount").textContent = "0";
    $("sideMeta").textContent = "等待首次分析";
    $("heroIssueCount").textContent = "0";
    $("heroDesc").textContent = "由原始缺件记录压缩而来，点击队列开始处置";
    $("heroMetrics").innerHTML = "";
    $("kpiRow").innerHTML = "";
    $("priorityList").innerHTML = '<div class="empty-state">点击左下角「立即分析」载入数据</div>';
    $("ownerBars").innerHTML = '<div class="empty-state">暂无数据</div>';
    $("ownerNav").innerHTML = "";
    $("compressionVisual").innerHTML = '<div class="empty-state">暂无数据</div>';
    $("paretoChart").innerHTML = '<div class="empty-state">暂无数据</div>';
    $("riskDonut").innerHTML = '<div class="empty-state">暂无数据</div>';
    $("weekHeatmap").innerHTML = '<div class="empty-state">暂无数据</div>';
    $("groupHeatmap").innerHTML = '<div class="empty-state">暂无数据</div>';
    $("sourceList").innerHTML = '<div class="empty-state">尚未执行分析</div>';
    $("issueTableBody").innerHTML = '<tr><td colspan="8" class="empty-state">尚未分析数据</td></tr>';
    $("issueResultCount").textContent = "0 条问题";
    $("issuePageInfo").textContent = "第 1 / 1 页";
    $("btnPrevIssuePage").disabled = true;
    $("btnNextIssuePage").disabled = true;
    $("issueSearch").value = "";
    $("filterOwner").value = "全部";
    ["filterRisk", "filterIssueType", "filterWeek", "filterPurchaseGroup"].forEach(function (id) { $(id).value = "ALL"; });
    $("filterSort").value = "risk";
    ["filePlan", "filePo", "fileShortage"].forEach(function (id) { $(id).value = ""; });
    ["statusPlan", "statusPo", "statusShortage"].forEach(function (id) { $(id).textContent = "未选择"; });
    document.querySelectorAll(".upload-row").forEach(function (row) { row.classList.remove("selected"); });
    switchView("command");
    if (message) status(message, "info");
  }

  function renderScaleUI() {
    const isEnterprise = state.overview && state.overview.summary && state.overview.summary.data_scale === "enterprise";
    document.querySelectorAll(".scale-btn").forEach(function (button) {
      button.classList.toggle("active", button.getAttribute("data-scale") === state.scale);
    });
    $("scaleChip").textContent = isEnterprise ? "企业级压力数据 · 5000 台车" : (state.overview && state.overview.summary && state.overview.summary.data_scale === "upload" ? "用户上传数据" : "演示数据 · 100 台车");
    if (state.overview && state.overview.summary) {
      const summary = state.overview.summary;
      $("sideMeta").textContent = fmt(summary.raw_shortage_records) + " 原始缺件 · " + fmt(summary.compressed_issue_count) + " 问题 · " + fmt(summary.analysis_elapsed_ms) + " ms";
      $("sideIssueCount").textContent = fmt(summary.compressed_issue_count);
    }
    renderSourceList();
  }

  function renderSourceList() {
    if (!state.overview) return;
    const files = state.overview.source_filenames || {};
    const summary = state.overview.summary || {};
    $("sourceList").innerHTML = [
      ["① 生产作业计划表", files.plan || "-"],
      ["② 采购明细表", files.po || "-"],
      ["③ 缺件明细表", files.shortage || "-"],
      ["原始缺件行", fmt(summary.raw_shortage_records) + " 行"],
      ["展开采购明细行", fmt(summary.detail_rows) + " 行"],
      ["分析耗时", fmt(summary.analysis_elapsed_ms) + " ms"],
    ].map(function (item) {
      return '<div class="source-item"><span>' + esc(item[0]) + "</span><strong>" + esc(item[1]) + "</strong></div>";
    }).join("");
  }

  function renderCommandView() {
    if (!state.overview) return;
    const data = state.overview;
    const summary = data.summary || {};
    const stats = data.stats || {};
    const issues = data.top_issues || [];
    const p1 = summary.p1_count || 0;
    const p2 = summary.p2_count || 0;
    const p3 = summary.p3_count || 0;

    $("heroIssueCount").textContent = fmt(summary.compressed_issue_count);
    $("heroDesc").textContent = fmt(summary.raw_shortage_records) + " 条原始缺件经过防重、三表对齐、规则识别后，压缩为 " + fmt(summary.compressed_issue_count) + " 条可执行问题（压缩 " + fmt(summary.compression_rate) + "%）。";
    $("heroMetrics").innerHTML = [
      ["P1 · 当天处理", fmt(p1), "高严重度 + 交期临近 + 影响面广"],
      ["P2 · 本周处理", fmt(p2), "需责任岗位重点跟进"],
      ["P3 · 计划跟进", fmt(p3), "常规核查与闭环"],
      ["分析耗时", fmt(summary.analysis_elapsed_ms) + " ms", fmt(summary.detail_rows) + " 行采购明细已在后端处理"],
    ].map(function (item) {
      return '<div class="hero-metric"><span>' + esc(item[0]) + "</span><strong>" + esc(item[1]) + "</strong><small>" + esc(item[2]) + "</small></div>";
    }).join("");

    const kpis = [
      ["计划台车", summary.vehicle_count, "纳入本次分析", "#2563eb"],
      ["报缺物料记录", summary.material_rows, "去重后物料项", "#0891b2"],
      ["疑似异常", summary.exception_count, "需人工核查", "#dc2626"],
      ["聚合问题", summary.compressed_issue_count, "实际工作队列", "#7c3aed"],
      ["压缩率", Number(summary.compression_rate || 0), "减少无效浏览", "#16a34a"],
    ];
    $("kpiRow").innerHTML = kpis.map(function (item) {
      const value = item[0] === "压缩率" ? fmt(item[1]) + "%" : fmt(item[1]);
      return '<div class="kpi-card" style="--kpi-color:' + item[3] + '"><div class="kpi-label">' + esc(item[0]) + '</div><div class="kpi-value">' + esc(value) + '</div><div class="kpi-note">' + esc(item[2]) + "</div></div>";
    }).join("");

    $("priorityList").innerHTML = issues.length ? issues.map(function (issue) {
      return '<div class="priority-row" data-issue-key="' + esc(issue.issue_key) + '">' +
        '<div class="rank-badge rank-' + String(issue.risk_level || "P3").toLowerCase() + '">' + esc(issue.risk_level) + "</div>" +
        '<div><div class="priority-title">' + esc(issue.type_title) + " · " + esc(issue.material_code) + "</div>" +
        '<div class="priority-sub">' + esc(issue.material_desc) + " · " + esc(issue.plan_week) + " · " + esc(issue.purchase_group) + "</div></div>" +
        '<div class="priority-owner">' + esc(issue.owner) + " · 影响 " + fmt(issue.vehicle_count) + " 台</div>" +
        '<div class="priority-score">' + fmt(issue.risk_score) + "</div>" +
        '<div class="priority-arrow">›</div></div>';
    }).join("") : '<div class="empty-state">当前没有疑似异常问题</div>';

    const owners = (summary.owner_summary || []).filter(function (item) { return item.owner !== "全部"; });
    const maxOwner = Math.max.apply(null, owners.map(function (item) { return item.issue_count; }).concat([1]));
    const colors = { 仓库: "#dc2626", 采购: "#2563eb", 技术: "#7c3aed", 计划: "#d97706" };
    $("ownerBars").innerHTML = owners.map(function (item) {
      const pct = Math.max(5, Math.round(item.issue_count / maxOwner * 100));
      return '<div class="owner-bar-row" data-owner="' + esc(item.owner) + '"><div class="owner-bar-top"><span>' + esc(item.owner) + " 队列</span><strong>" + fmt(item.issue_count) + ' 条</strong></div><div class="owner-bar-track"><div class="owner-bar-fill" style="width:' + pct + "%;background:" + (colors[item.owner] || "#2563eb") + '"></div></div></div>';
    }).join("");
    $("ownerNav").innerHTML = (summary.owner_summary || []).map(function (item) {
      return '<button class="owner-nav-item' + (state.selectedOwner === item.owner ? " active" : "") + '" data-owner="' + esc(item.owner) + '" type="button"><span>' + esc(item.owner === "全部" ? "全部问题" : item.owner + " 队列") + "</span><strong>" + fmt(item.issue_count) + "</strong></button>";
    }).join("");

    $("compressionVisual").innerHTML =
      '<div class="compress-box"><strong>' + fmt(summary.raw_shortage_records) + "</strong><span>原始缺件行</span></div>" +
      '<div class="compress-arrow">→</div><div class="compress-box"><strong>' + fmt(summary.material_rows) + "</strong><span>对齐后物料项</span></div>" +
      '<div class="compress-arrow">→</div><div class="compress-box"><strong>' + fmt(summary.compressed_issue_count) + "</strong><span>可执行问题</span></div>" +
      '<div class="compress-rate">-' + fmt(summary.compression_rate) + "%</div>";
  }

  function populateFacets() {
    if (!state.facets) return;
    const map = [
      ["filterOwner", state.facets.owners, function (item) { return [item, item === "全部" ? "全部责任队列" : item + " 队列"]; }],
      ["filterRisk", state.facets.risk_levels, function (item) { return [item, item === "ALL" ? "全部风险等级" : item]; }],
      ["filterIssueType", state.facets.issue_types, function (item) { return [item, item === "ALL" ? "全部问题类型" : item]; }],
      ["filterWeek", state.facets.weeks, function (item) { return [item, item === "ALL" ? "全部计划周度" : item]; }],
      ["filterPurchaseGroup", state.facets.purchase_groups, function (item) { return [item, item === "ALL" ? "全部采购组" : item]; }],
    ];
    map.forEach(function (entry) {
      const select = $(entry[0]);
      const current = select.value;
      select.innerHTML = entry[1].map(function (item) {
        const pair = entry[2](item);
        return '<option value="' + esc(pair[0]) + '">' + esc(pair[1]) + "</option>";
      }).join("");
      if (entry[1].indexOf(current) !== -1) select.value = current;
    });
  }

  function fetchIssues(page) {
    if (!state.overview) return;
    state.issuePage = Math.max(1, page || state.issuePage);
    const params = new URLSearchParams({
      page: state.issuePage,
      page_size: state.issuePageSize,
      owner: $("filterOwner").value || "全部",
      risk_level: $("filterRisk").value || "ALL",
      issue_type: $("filterIssueType").value || "ALL",
      week: $("filterWeek").value || "ALL",
      purchase_group: $("filterPurchaseGroup").value || "ALL",
      search: $("issueSearch").value || "",
      sort_by: $("filterSort").value || "risk",
    });
    fetch("/api/issues?" + params.toString())
      .then(function (response) { return response.json(); })
      .then(function (payload) {
        if (!payload.ok) return;
        state.issueTotal = payload.total;
        state.issuePage = payload.page;
        state.issueTotalPages = payload.total_pages;
        state.facets = payload.facets;
        populateFacets();
        renderIssueRows(payload.rows);
        $("issueResultCount").textContent = fmt(payload.total) + " 条问题";
        $("issuePageInfo").textContent = "第 " + payload.page + " / " + payload.total_pages + " 页 · 共 " + fmt(payload.total) + " 条";
        $("btnPrevIssuePage").disabled = payload.page <= 1;
        $("btnNextIssuePage").disabled = payload.page >= payload.total_pages;
      });
  }

  function renderIssueRows(rows) {
    const tbody = $("issueTableBody");
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="empty-state">当前筛选条件下没有匹配问题</td></tr>';
      return;
    }
    tbody.innerHTML = rows.map(function (issue) {
      const tags = (issue.tags || []).slice(0, 2).map(function (tag) { return '<span class="mini-tag">' + esc(tag) + "</span>"; }).join("");
      const due = issue.days_left === null ? "-" : (issue.days_left <= 0 ? "已逾期 " + Math.abs(issue.days_left) + " 天" : "剩 " + issue.days_left + " 天");
      return '<tr data-issue-key="' + esc(issue.issue_key) + '">' +
        '<td><span class="risk-pill risk-' + String(issue.risk_level).toLowerCase() + '">' + esc(issue.risk_level) + " · " + fmt(issue.risk_score) + "</span></td>" +
        '<td><span class="issue-title">' + esc(issue.type_title) + " · " + esc(issue.material_code) + '</span><span class="issue-code">' + esc(issue.issue_key) + " · " + esc(issue.material_desc) + '</span><div class="tag-line">' + tags + "</div></td>" +
        '<td><span class="owner-pill">' + esc(issue.owner) + "</span><div class=\"issue-code\">" + esc(issue.owner_team) + "</div></td>" +
        '<td><span class="metric-strong">' + fmt(issue.vehicle_count) + "</span> 台车 / " + fmt(issue.record_count) + ' 项<div class="issue-code">缺 ' + fmt(issue.shortage_qty) + " · 收 " + fmt(issue.received_qty) + "</div></td>" +
        '<td class="due-cell">' + esc(issue.earliest_due) + '<div class="issue-code">' + esc(due) + "</div></td>" +
        '<td>' + esc(issue.plan_week) + '<div class="issue-code">' + esc(issue.purchase_group) + "</div></td>" +
        '<td class="action-cell">' + esc(issue.action) + "</td>" +
        '<td><button class="row-detail-btn" type="button">查看明细</button></td></tr>';
    }).join("");
  }

  function renderAnalyticsView() {
    if (!state.overview) return;
    const pareto = state.overview.pareto || [];
    const maxPareto = Math.max.apply(null, pareto.map(function (item) { return item.value; }).concat([1]));
    $("paretoChart").innerHTML = pareto.length ? pareto.slice(0, 12).map(function (item) {
      return '<div class="pareto-row"><span class="pareto-label">' + esc(item.name) + '</span><div class="pareto-track"><div class="pareto-fill" style="width:' + Math.max(4, Math.round(item.value / maxPareto * 100)) + '%"></div></div><span class="pareto-value">' + fmt(item.cumulative_pct) + "%</span></div>";
    }).join("") : '<div class="empty-state">暂无数据</div>';

    const summary = state.overview.summary || {};
    const p1 = summary.p1_count || 0;
    const p2 = summary.p2_count || 0;
    const p3 = summary.p3_count || 0;
    const total = Math.max(1, p1 + p2 + p3);
    const radius = 62;
    const circumference = 2 * Math.PI * radius;
    const p1Len = p1 / total * circumference;
    const p2Len = p2 / total * circumference;
    const p3Len = p3 / total * circumference;
    $("riskDonut").innerHTML =
      '<svg width="170" height="170" viewBox="0 0 170 170">' +
      '<circle cx="85" cy="85" r="' + radius + '" fill="none" stroke="#edf2f7" stroke-width="18"/>' +
      '<circle cx="85" cy="85" r="' + radius + '" fill="none" stroke="#dc2626" stroke-width="18" stroke-dasharray="' + p1Len.toFixed(1) + " " + (circumference - p1Len).toFixed(1) + '" transform="rotate(-90 85 85)"/>' +
      '<circle cx="85" cy="85" r="' + radius + '" fill="none" stroke="#f59e0b" stroke-width="18" stroke-dasharray="' + p2Len.toFixed(1) + " " + (circumference - p2Len).toFixed(1) + '" stroke-dashoffset="-' + p1Len.toFixed(1) + '" transform="rotate(-90 85 85)"/>' +
      '<circle cx="85" cy="85" r="' + radius + '" fill="none" stroke="#3b82f6" stroke-width="18" stroke-dasharray="' + p3Len.toFixed(1) + " " + (circumference - p3Len).toFixed(1) + '" stroke-dashoffset="-' + (p1Len + p2Len).toFixed(1) + '" transform="rotate(-90 85 85)"/>' +
      '<text x="85" y="80" text-anchor="middle" font-size="24" font-weight="800" fill="#0f172a">' + fmt(total) + '</text><text x="85" y="99" text-anchor="middle" font-size="10" fill="#64748b">聚合问题</text></svg>' +
      '<div class="risk-legend"><div><span>P1 当天</span><strong>' + fmt(p1) + '</strong></div><div><span>P2 本周</span><strong>' + fmt(p2) + '</strong></div><div><span>P3 跟进</span><strong>' + fmt(p3) + "</strong></div></div>";

    renderHeatmap("weekHeatmap", (state.overview.heatmap || {}).week_type || [], "week");
    renderHeatmap("groupHeatmap", (state.overview.heatmap || {}).group_type || [], "group");
  }

  function renderHeatmap(containerId, cells, kind) {
    if (!cells.length) { $(containerId).innerHTML = '<div class="empty-state">暂无数据</div>'; return; }
    const rows = Array.from(new Set(cells.map(function (cell) { return cell.row; }))).sort();
    const cols = Array.from(new Set(cells.map(function (cell) { return cell.col; }))).sort();
    const max = Math.max.apply(null, cells.map(function (cell) { return cell.value; }).concat([1]));
    const lookup = {};
    cells.forEach(function (cell) { lookup[cell.row + "||" + cell.col] = cell.value; });
    let html = '<table class="heatmap-table"><thead><tr><th class="row-head">' + (kind === "week" ? "计划周度" : "采购组") + "</th>";
    cols.forEach(function (col) { html += "<th>" + esc(col) + "</th>"; });
    html += "</tr></thead><tbody>";
    rows.forEach(function (row) {
      html += '<tr><th class="row-head">' + esc(row) + "</th>";
      cols.forEach(function (col) {
        const value = lookup[row + "||" + col] || 0;
        const ratio = value / max;
        const alpha = value === 0 ? 0 : (0.22 + ratio * 0.78);
        const background = value === 0 ? "#f1f5f9" : "rgba(220, 38, 38, " + alpha.toFixed(2) + ")";
        html += '<td class="heatmap-cell' + (value === 0 ? " heatmap-empty" : "") + '" style="background:' + background + '" data-heat-kind="' + kind + '" data-heat-row="' + esc(row) + '" data-heat-col="' + esc(col) + '" title="' + esc(row + " / " + col + "：" + value + " 项") + '">' + (value || "-") + "</td>";
      });
      html += "</tr>";
    });
    html += "</tbody></table>";
    $(containerId).innerHTML = html;
  }

  function openIssueDrawer(issueKey, page) {
    if (!issueKey) return;
    state.drawerIssueKey = issueKey;
    state.drawerPage = Math.max(1, page || 1);
    $("detailDrawerBackdrop").classList.remove("hidden");
    $("detailDrawer").classList.remove("hidden");
    $("drawerBody").innerHTML = '<div class="empty-state">正在加载问题明细…</div>';
    fetch("/api/issue-detail?issue_key=" + encodeURIComponent(issueKey) + "&page=" + state.drawerPage + "&page_size=20")
      .then(function (response) { return response.json(); })
      .then(function (payload) { renderIssueDrawer(payload); })
      .catch(function (error) { $("drawerBody").innerHTML = '<div class="empty-state">加载失败：' + esc(error.message) + "</div>"; });
  }

  function highlight(text) {
    let safe = esc(text || "-");
    ["设计变更", "图纸变更", "利用积压", "利库", "代用", "已收货", "删除", "取消"].forEach(function (keyword) {
      safe = safe.replace(new RegExp("(" + keyword + ")", "g"), '<span class="keyword-mark">$1</span>');
    });
    return safe;
  }

  function renderIssueDrawer(payload) {
    if (!payload.ok) { $("drawerBody").innerHTML = '<div class="empty-state">' + esc(payload.error || "加载失败") + "</div>"; return; }
    const issue = payload.issue || {};
    $("drawerTitle").textContent = issue.type_title + " · " + issue.issue_key;
    let html = '<div class="drawer-summary">' +
      '<div><span>风险等级</span><strong>' + esc(issue.risk_level) + " / " + fmt(issue.risk_score) + "</strong></div>" +
      '<div><span>影响台车</span><strong>' + fmt(issue.vehicle_count) + "</strong></div>" +
      '<div><span>责任队列</span><strong>' + esc(issue.owner) + "</strong></div></div>" +
      '<div class="drawer-note"><strong>建议动作：</strong>' + esc(issue.action) + "<br/><strong>最早交期：</strong>" + esc(issue.earliest_due) + " · " + esc(issue.plan_week) + "<br/><strong>物料：</strong>" + esc(issue.material_code) + " " + esc(issue.material_desc) + "</div>" +
      '<div class="drawer-section-title">关联原始采购明细（第 ' + payload.page + " / " + payload.total_pages + " 页，共 " + fmt(payload.total) + " 行）</div>";

    const rows = payload.rows || [];
    if (!rows.length) {
      html += '<div class="empty-state">无展开采购明细（可能为无对应采购单问题）</div>';
    } else {
      html += '<table class="detail-table"><thead><tr><th>销售订单</th><th>采购单/状态</th><th>缺/采/收</th><th>申请与备注</th><th>异常类型</th></tr></thead><tbody>';
      rows.forEach(function (row) {
        html += "<tr><td>" + esc(row["销售订单号"]) + "<br/><small>" + esc(row["计划交期"]) + "</small></td>" +
          "<td>" + esc(row["采购订单号"]) + "<br/><small>" + esc(row["采购订单状态"]) + " · " + esc(row["单行采购分类"]) + "</small></td>" +
          "<td>" + esc(row["缺件数量"]) + " / " + esc(row["采购数量"]) + " / " + esc(row["收货数量"]) + "</td>" +
          "<td>申请：" + highlight(row["采购申请文本"]) + "<br/>备注：" + highlight(row["采购订单备注"]) + "</td>" +
          "<td>" + esc(row["异常类型"]) + "</td></tr>";
      });
      html += "</tbody></table>";
    }
    html += '<div class="pagination" style="margin-top:12px;"><button class="btn btn-secondary" id="btnDrawerPrev" type="button"' + (payload.page <= 1 ? " disabled" : "") + ">上一页</button><span>第 " + payload.page + " / " + payload.total_pages + " 页</span><button class=\"btn btn-secondary\" id=\"btnDrawerNext\" type=\"button\"" + (payload.page >= payload.total_pages ? " disabled" : "") + ">下一页</button></div>";
    $("drawerBody").innerHTML = html;
    $("btnDrawerPrev").addEventListener("click", function () { openIssueDrawer(state.drawerIssueKey, state.drawerPage - 1); });
    $("btnDrawerNext").addEventListener("click", function () { openIssueDrawer(state.drawerIssueKey, state.drawerPage + 1); });
  }

  function closeDrawer() {
    $("detailDrawerBackdrop").classList.add("hidden");
    $("detailDrawer").classList.add("hidden");
  }

  function bindEvents() {
    document.querySelectorAll(".side-nav-item").forEach(function (button) {
      button.addEventListener("click", function () { switchView(button.getAttribute("data-view")); });
    });
    document.querySelectorAll("[data-goto]").forEach(function (button) {
      button.addEventListener("click", function () { switchView(button.getAttribute("data-goto")); });
    });
    document.querySelectorAll(".scale-btn").forEach(function (button) {
      button.addEventListener("click", function () {
        state.scale = button.getAttribute("data-scale");
        document.querySelectorAll(".scale-btn").forEach(function (item) { item.classList.toggle("active", item === button); });
        status(state.scale === "enterprise" ? "已切换到企业级压力数据，点击「立即分析」验证 5 万行规模。" : "已切换到演示数据，点击「立即分析」重新验证。", "info");
      });
    });
    $("btnRunDemo").addEventListener("click", function () { analyze(true, state.scale); });
    $("btnOpenData").addEventListener("click", function () { switchView("data"); });
    $("btnOpenConfig").addEventListener("click", openConfigModal);
    $("btnExportIssues").addEventListener("click", function () {
      if (!state.overview) { status("请先执行一次分析", "error"); return; }
      window.location.href = "/api/export-issues";
    });
    $("btnDownloadMock").addEventListener("click", function () { window.location.href = "/api/download-mock?table=all"; });
    $("btnExportFull").addEventListener("click", function () {
      if (!state.overview) { status("请先执行一次分析", "error"); return; }
      window.location.href = "/api/export";
    });
    $("btnClearData").addEventListener("click", function () {
      fetch("/api/clear", { method: "POST" }).then(function () {
        resetWorkspace("已清空分析结果，可重新选择数据规模并分析。");
      });
    });

    [["filePlan", "statusPlan"], ["filePo", "statusPo"], ["fileShortage", "statusShortage"]].forEach(function (pair) {
      $(pair[0]).addEventListener("change", function () {
        const input = $(pair[0]);
        const file = input.files && input.files[0];
        $(pair[1]).textContent = file ? file.name : "未选择";
        input.closest(".upload-row").classList.toggle("selected", Boolean(file));
      });
    });
    $("btnAnalyzeUpload").addEventListener("click", function () {
      const formData = new FormData();
      const plan = $("filePlan").files[0];
      const po = $("filePo").files[0];
      const shortage = $("fileShortage").files[0];
      if (!plan || !po || !shortage) { status("请先选择完整的三张 Excel 表。", "error"); return; }
      formData.append("plan_file", plan);
      formData.append("po_file", po);
      formData.append("shortage_file", shortage);
      analyze(false, "upload", formData);
    });

    ["issueSearch", "filterOwner", "filterRisk", "filterIssueType", "filterWeek", "filterPurchaseGroup", "filterSort"].forEach(function (id) {
      const element = $(id);
      const eventName = element.tagName === "INPUT" ? "input" : "change";
      element.addEventListener(eventName, function () { fetchIssues(1); });
    });
    $("btnResetIssueFilter").addEventListener("click", function () {
      $("issueSearch").value = "";
      $("filterOwner").value = "全部";
      $("filterRisk").value = "ALL";
      $("filterIssueType").value = "ALL";
      $("filterWeek").value = "ALL";
      $("filterPurchaseGroup").value = "ALL";
      $("filterSort").value = "risk";
      fetchIssues(1);
    });
    $("btnPrevIssuePage").addEventListener("click", function () { fetchIssues(state.issuePage - 1); });
    $("btnNextIssuePage").addEventListener("click", function () { fetchIssues(state.issuePage + 1); });

    document.body.addEventListener("click", function (event) {
      const ownerNavItem = event.target.closest(".owner-nav-item, .owner-bar-row");
      if (ownerNavItem) {
        state.selectedOwner = ownerNavItem.getAttribute("data-owner") || "全部";
        $("filterOwner").value = state.selectedOwner;
        document.querySelectorAll(".owner-nav-item").forEach(function (item) {
          item.classList.toggle("active", item.getAttribute("data-owner") === state.selectedOwner);
        });
        switchView("issues");
        fetchIssues(1);
        return;
      }
      const priorityRow = event.target.closest(".priority-row, #issueTableBody tr[data-issue-key]");
      if (priorityRow && priorityRow.getAttribute("data-issue-key")) {
        openIssueDrawer(priorityRow.getAttribute("data-issue-key"), 1);
        return;
      }
      const heatCell = event.target.closest(".heatmap-cell[data-heat-col]");
      if (heatCell) {
        const kind = heatCell.getAttribute("data-heat-kind");
        const col = heatCell.getAttribute("data-heat-col");
        $("filterIssueType").value = col;
        if (kind === "week") $("filterWeek").value = heatCell.getAttribute("data-heat-row");
        else $("filterPurchaseGroup").value = heatCell.getAttribute("data-heat-row");
        switchView("issues");
        fetchIssues(1);
      }
    });

    $("btnCloseDrawer").addEventListener("click", closeDrawer);
    $("detailDrawerBackdrop").addEventListener("click", closeDrawer);
    $("btnCloseConfigModal").addEventListener("click", closeConfigModal);
    $("btnCancelConfig").addEventListener("click", closeConfigModal);
    $("configModal").addEventListener("click", function (event) { if (event.target === $("configModal")) closeConfigModal(); });
    $("btnSaveConfig").addEventListener("click", saveConfig);
  }

  function openConfigModal() {
    fetch("/api/config").then(function (response) { return response.json(); }).then(function (payload) {
      if (!payload.ok) return;
      const cfg = payload.config || {};
      const order = cfg.order_combination || {};
      const duplicate = cfg.duplicate_shortage_policy || {};
      const keywords = cfg.remark_keywords || {};
      $("cfgSeparator").value = order.separator || "-";
      $("cfgTemplate").value = order.template || "{sales_order}{sep}{sales_item}";
      $("cfgAllowLeadingZeroFallback").checked = order.allow_item_leading_zero_fallback !== false;
      $("cfgDedupExactRows").checked = duplicate.deduplicate_exact_export_rows !== false;
      $("cfgDesignKeywords").value = (keywords.design_change || []).join(", ");
      $("cfgBacklogKeywords").value = (keywords.backlog_utilization || []).join(", ");
      $("cfgSubKeywords").value = (keywords.substitution || []).join(", ");
      $("configModal").classList.remove("hidden");
    });
  }

  function closeConfigModal() { $("configModal").classList.add("hidden"); }

  function saveConfig() {
    const split = function (id) { return $(id).value.split(/[,，]/).map(function (item) { return item.trim(); }).filter(Boolean); };
    const payload = {
      order_combination: {
        separator: $("cfgSeparator").value || "-",
        template: $("cfgTemplate").value || "{sales_order}{sep}{sales_item}",
        allow_item_leading_zero_fallback: $("cfgAllowLeadingZeroFallback").checked,
      },
      duplicate_shortage_policy: { deduplicate_exact_export_rows: $("cfgDedupExactRows").checked },
      remark_keywords: {
        design_change: split("cfgDesignKeywords"),
        backlog_utilization: split("cfgBacklogKeywords"),
        substitution: split("cfgSubKeywords"),
      },
    };
    fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(function (response) { return response.json(); }).then(function (result) {
      closeConfigModal();
      status(result.message || "规则配置已保存", "success");
      hideStatusAfter(4000);
    });
  }

  bindEvents();
  fetch("/api/overview")
    .then(function (response) { return response.json(); })
    .then(function (payload) {
      if (payload.ok && payload.data.summary && payload.data.summary.data_scale !== undefined) {
        state.overview = payload.data;
        state.scale = payload.data.summary.data_scale === "enterprise" ? "enterprise" : "demo";
        renderAll();
      } else {
        state.overview = payload.ok ? payload.data : null;
        state.scale = "demo";
        analyze(true, "demo");
      }
    })
    .catch(function () { analyze(true, "demo"); });
})();

const LOCALE = "zh-CN";
const POLL_INTERVAL_MS = 2500;

const state = {
  loading: false,
  refreshJobId: null,
  pollTimer: null,
  activeReasonMatchId: null,
  refreshStatus: {
    status: "idle",
    message: "等待刷新",
    progress: 0,
    updatedMatches: 0,
    totalMatches: 0,
  },
  data: {
    stats: null,
    matches: [],
    generatedAt: null,
    activeReason: null,
  },
};

document.addEventListener("DOMContentLoaded", async () => {
  bindEvents();
  await loadDashboard();
});

function bindEvents() {
  document.getElementById("refreshButton").addEventListener("click", async () => {
    await startRefresh();
  });
  document.getElementById("reasonCloseButton").addEventListener("click", closeReasonDrawer);
  document.getElementById("reasonDrawerBackdrop").addEventListener("click", closeReasonDrawer);
}

async function loadDashboard() {
  state.loading = true;
  renderHeader();
  try {
    const [stats, matches] = await Promise.all([
      fetchJson("/api/v1/simple/stats"),
      fetchJson("/api/v1/simple/matches"),
    ]);
    state.data.stats = stats;
    state.data.matches = matches.items || [];
    state.data.generatedAt = matches.generatedAt || null;
    renderAll();
  } catch (error) {
    showToast(`加载失败：${error.message}`, "error");
  } finally {
    state.loading = false;
    renderHeader();
  }
}

async function startRefresh() {
  if (state.refreshStatus.status === "running") return;
  try {
    const result = await fetchJson("/api/v1/simple/refresh", { method: "POST" });
    state.refreshJobId = result.refreshJobId;
    state.refreshStatus.status = result.status;
    state.refreshStatus.message = result.message;
    renderHeader();
    showToast(result.alreadyRunning ? "后台已在刷新" : "开始刷新", "info");
    startPolling();
  } catch (error) {
    showToast(`刷新启动失败：${error.message}`, "error");
  }
}

function startPolling() {
  stopPolling();
  pollRefresh().catch(() => null);
  state.pollTimer = window.setInterval(() => {
    pollRefresh().catch(() => null);
  }, POLL_INTERVAL_MS);
}

function stopPolling() {
  if (state.pollTimer) {
    window.clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

async function pollRefresh() {
  if (!state.refreshJobId) return;
  const [refreshStatus, stats, matches] = await Promise.all([
    fetchJson(`/api/v1/simple/refresh/${state.refreshJobId}`),
    fetchJson("/api/v1/simple/stats"),
    fetchJson("/api/v1/simple/matches"),
  ]);

  state.refreshStatus = refreshStatus;
  state.data.stats = stats;
  state.data.matches = matches.items || [];
  state.data.generatedAt = matches.generatedAt || null;
  renderAll();

  if (refreshStatus.status === "success") {
    stopPolling();
    showToast("刷新完成", "success");
  } else if (refreshStatus.status === "failed") {
    stopPolling();
    showToast(refreshStatus.message || "刷新失败", "error");
  }
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    throw new Error(`${response.status} ${url}`);
  }
  return response.json();
}

function renderAll() {
  renderHeader();
  renderMetrics();
  renderMatches();
}

function renderHeader() {
  const stats = state.data.stats;
  const pill = document.getElementById("refreshStatusPill");
  const button = document.getElementById("refreshButton");
  pill.className = `status-pill ${statusClass(state.refreshStatus.status)}`;
  pill.textContent = labelRefreshStatus(state.refreshStatus.status);

  document.getElementById("summaryText").textContent = state.refreshStatus.message || "只保留未来比赛比分预测和历史成功率。";
  document.getElementById("lastRefreshAt").textContent = stats?.lastRefreshAt ? formatDateTime(stats.lastRefreshAt) : "--";
  document.getElementById("lastEvaluatedAt").textContent = stats?.lastEvaluatedAt ? formatDateTime(stats.lastEvaluatedAt) : "--";
  document.getElementById("refreshProgressText").textContent = `${Math.round((state.refreshStatus.progress || 0) * 100)}%`;
  document.getElementById("updatedMatchesText").textContent = `${formatInteger(state.refreshStatus.updatedMatches || 0)} / ${formatInteger(state.refreshStatus.totalMatches || 0)}`;

  button.disabled = state.loading || state.refreshStatus.status === "running";
  button.textContent = state.refreshStatus.status === "running" ? "刷新中..." : "刷新全部";
}

function renderMetrics() {
  const stats = state.data.stats || {};
  document.getElementById("metrics").innerHTML = [
    metricTile("精确比分命中率", formatPercent(stats.exactHitRate, 1), "第一预测"),
    metricTile("前三比分命中率", formatPercent(stats.top3HitRate, 1), "前三候选比分"),
    metricTile("胜平负命中率", formatPercent(stats.outcomeHitRate, 1), "主胜 / 平 / 客胜"),
    metricTile("历史评估样本", formatInteger(stats.matchesEvaluated || 0), "世界杯历史完赛"),
  ].join("");
}

function renderMatches() {
  const root = document.getElementById("matchesPanel");
  const items = state.data.matches || [];
  if (!items.length) {
    root.innerHTML = `<div class="empty-state">暂无未来世界杯比赛。</div>`;
    return;
  }

  root.innerHTML = `
    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>开赛时间</th>
            <th>比赛</th>
            <th>阶段</th>
            <th>预测比分</th>
            <th>预测时间</th>
            <th>状态</th>
            <th>预测理由</th>
          </tr>
        </thead>
        <tbody>
          ${items.map((item) => renderMatchRow(item)).join("")}
        </tbody>
      </table>
    </div>
  `;
}

function renderMatchRow(item) {
  return `
    <tr>
      <td><div class="cell-main">${formatDateTime(item.kickoffAt)}</div></td>
      <td>
        <div class="cell-main">${escapeHtml(item.homeTeam.name)} 对阵 ${escapeHtml(item.awayTeam.name)}</div>
        <div class="cell-sub">${escapeHtml(item.homeTeam.fifaCode || "--")} / ${escapeHtml(item.awayTeam.fifaCode || "--")}</div>
      </td>
      <td>${escapeHtml(labelStage(item.stage, item.groupName))}</td>
      <td><div class="cell-main">${escapeHtml(item.predictedScore || "--")}</div></td>
      <td>${item.predictedAt ? formatDateTime(item.predictedAt) : "--"}</td>
      <td>${statusTag(item.predictionStatus === "ready" ? "ready" : "warning", item.predictionStatus === "ready" ? "已更新" : "待生成")}</td>
      <td>
        ${
          item.hasReason
            ? `<button type="button" class="action-button" onclick="openReasonDrawer(${item.matchId})">查看理由</button>`
            : `<span class="muted">暂无</span>`
        }
      </td>
    </tr>
  `;
}

function metricTile(label, value, note) {
  return `
    <article class="metric-tile">
      <div class="metric-label">${escapeHtml(label)}</div>
      <div class="metric-value">${escapeHtml(String(value ?? "--"))}</div>
      <div class="metric-note">${escapeHtml(note || "--")}</div>
    </article>
  `;
}

function labelRefreshStatus(status) {
  return {
    idle: "空闲",
    running: "刷新中",
    success: "成功",
    failed: "失败",
  }[status] || "空闲";
}

function labelStage(stage, groupName) {
  const labels = {
    group: "小组赛",
    round_of_32: "三十二强",
    round_of_16: "十六强",
    quarterfinal: "八强",
    semifinal: "半决赛",
    third_place: "季军赛",
    final: "决赛",
    second_group_stage: "第二小组赛",
  };
  const value = labels[stage] || stage || "--";
  return groupName ? `${value} / ${groupName}` : value;
}

function statusTag(status, label) {
  return `<span class="tag ${statusClass(status)}">${escapeHtml(label)}</span>`;
}

function statusClass(status) {
  if (["ready", "success", "pass"].includes(status)) return "ready";
  if (["warning", "warn", "running"].includes(status)) return "warning";
  if (["blocked", "failed", "fail"].includes(status)) return "blocked";
  return "neutral";
}

function formatDateTime(value) {
  if (!value) return "--";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "--";
  return date.toLocaleString(LOCALE, {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function formatPercent(value, digits = 1) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "--";
  return `${(number * 100).toFixed(digits)}%`;
}

function formatInteger(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "--";
  return new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 0 }).format(number);
}

function showToast(message, type = "info") {
  const toast = document.getElementById("toast");
  toast.className = `toast ${type} visible`;
  toast.textContent = message;
  window.setTimeout(() => {
    toast.className = "toast";
  }, 3200);
}

async function openReasonDrawer(matchId) {
  state.activeReasonMatchId = matchId;
  const drawer = document.getElementById("reasonDrawer");
  drawer.classList.add("open");
  drawer.setAttribute("aria-hidden", "false");
  document.getElementById("reasonTitle").textContent = "加载中...";
  document.getElementById("reasonSubtitle").textContent = "正在获取预测理由";
  document.getElementById("reasonBody").innerHTML = `<div class="empty-state">正在加载理由...</div>`;

  try {
    const reason = await fetchJson(`/api/v1/simple/matches/${matchId}/reason`);
    if (state.activeReasonMatchId !== matchId) return;
    state.data.activeReason = reason;
    renderReasonDrawer(reason);
  } catch (error) {
    document.getElementById("reasonBody").innerHTML = `<div class="empty-state">加载理由失败。</div>`;
    showToast(`理由加载失败：${error.message}`, "error");
  }
}

function closeReasonDrawer() {
  state.activeReasonMatchId = null;
  state.data.activeReason = null;
  const drawer = document.getElementById("reasonDrawer");
  drawer.classList.remove("open");
  drawer.setAttribute("aria-hidden", "true");
}

window.openReasonDrawer = openReasonDrawer;

function renderReasonDrawer(reason) {
  document.getElementById("reasonTitle").textContent = `${reason.homeTeam.name} 对阵 ${reason.awayTeam.name}`;
  document.getElementById("reasonSubtitle").textContent = `${formatDateTime(reason.kickoffAt)} / ${labelStage(reason.stage, reason.groupName)}`;

  document.getElementById("reasonBody").innerHTML = `
    <section class="reason-section">
      <div class="summary-grid reason-summary-grid">
        ${reasonSummaryTile("预测比分", reason.predictedScore || "--", reason.confidenceLabel || "--", "accent")}
        ${reasonSummaryTile("主队预期进球", formatDecimal(reason.homeExpectedGoals), reason.homeTeam.name, "default")}
        ${reasonSummaryTile("客队预期进球", formatDecimal(reason.awayExpectedGoals), reason.awayTeam.name, "default")}
        ${reasonSummaryTile("预测时间", reason.predictedAt ? formatDateTime(reason.predictedAt) : "--", "模型输出", "default")}
      </div>
    </section>
    <section class="reason-section">
      <div class="reason-section-head">
        <h4>胜平负概率</h4>
      </div>
      <div class="probability-grid">
        ${probabilityCard("主胜", reason.outcomeProbabilities.homeWin, "home")}
        ${probabilityCard("平局", reason.outcomeProbabilities.draw, "draw")}
        ${probabilityCard("客胜", reason.outcomeProbabilities.awayWin, "away")}
      </div>
    </section>
    <section class="reason-section">
      <div class="reason-section-head">
        <h4>最接近的比分分布</h4>
        <span class="section-note">看最高概率比分和次高比分差距</span>
      </div>
      <div class="scoreline-grid">
        ${(reason.topScorelines || []).map((item, index) => scorelineCard(item, index)).join("")}
      </div>
    </section>
    <section class="reason-section">
      <div class="reason-section-head">
        <h4>为什么是这个比分</h4>
      </div>
      <div class="reason-list">
        ${(reason.reasons || []).map((item) => reasonCard(item)).join("")}
      </div>
    </section>
    <section class="reason-section">
      <div class="reason-section-head">
        <h4>总结</h4>
      </div>
      <div class="reason-summary-text">${escapeHtml(reason.summary || "--")}</div>
    </section>
  `;
}

function reasonSummaryTile(label, value, note, tone = "default") {
  return `
    <article class="summary-item summary-item-${tone}">
      <div class="label">${escapeHtml(label)}</div>
      <div class="value">${escapeHtml(value)}</div>
      <div class="cell-sub">${escapeHtml(note)}</div>
    </article>
  `;
}

function probabilityCard(label, probability, tone) {
  const percentText = formatPercent(probability, 1);
  const width = Math.max(4, Math.min(100, Math.round(Number(probability || 0) * 100)));
  return `
    <article class="probability-card probability-card-${tone}">
      <div class="probability-label-row">
        <strong>${escapeHtml(label)}</strong>
        <span class="probability-value">${escapeHtml(percentText)}</span>
      </div>
      <div class="reason-bar wide">
        <div class="bar-track"><div class="bar-fill" style="width: ${width}%"></div></div>
      </div>
    </article>
  `;
}

function scorelineCard(item, index) {
  const percentText = formatPercent(item.probability, 1);
  const width = Math.max(6, Math.min(100, Math.round(Number(item.probability || 0) * 100)));
  return `
    <article class="scoreline-card ${index === 0 ? "is-primary" : ""}">
      <div class="scoreline-rank">#${index + 1}</div>
      <div class="scoreline-value">${escapeHtml(item.score || "--")}</div>
      <div class="scoreline-probability">${escapeHtml(percentText)}</div>
      <div class="bar-track compact"><div class="bar-fill" style="width: ${width}%"></div></div>
    </article>
  `;
}

function reasonCard(item) {
  return `
    <article class="reason-card reason-card-${item.direction || "neutral"}">
      <div class="reason-card-head">
        <div>
          <strong>${escapeHtml(item.title || "--")}</strong>
          <div class="meta">${escapeHtml(labelReasonDirection(item.direction))}</div>
        </div>
        <span class="reason-impact">${escapeHtml(formatPercent(item.impactScore, 0))}</span>
      </div>
      <div class="reason-detail">${escapeHtml(item.detail || "--")}</div>
    </article>
  `;
}

function labelReasonDirection(direction) {
  return {
    home: "偏向主队",
    away: "偏向客队",
    neutral: "中性因素",
  }[direction] || "中性因素";
}

function formatDecimal(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "--";
  return number.toFixed(2);
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

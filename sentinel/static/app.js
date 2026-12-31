(() => {
  "use strict";

  const API = {
    scenarios: "/api/scenarios",
    status: "/api/status",
    investigations: "/api/investigations",
    investigation: (id) => `/api/investigations/${encodeURIComponent(id)}`
  };

  const SVG_NS = "http://www.w3.org/2000/svg";

  const SCENARIO_ICONS = {
    batch: "icon-scenario-batch",
    api: "icon-scenario-api",
    latency: "icon-scenario-latency",
    infra: "icon-scenario-infra",
    cost: "icon-scenario-cost"
  };

  const POLL_ACTIVE_MS = 1250;
  const POLL_HISTORY_MS = 4000;
  const POLL_STATUS_MS = 6000;
  const MAX_POLL_FAILURES = 5;

  const state = {
    status: null,
    statusError: null,
    statusLoading: true,

    scenarios: [],
    scenariosError: null,
    scenariosLoading: true,
    selectedScenarioId: null,

    investigations: [],
    investigationsError: null,
    investigationsLoading: true,

    activeInvestigationId: null,
    activeReport: null,
    activeReportPollError: null,
    activePollFailures: 0,

    isSubmitting: false,
    historyFilter: "all", // "all" | "scenario"

    chartPrefs: {
      showThresholdZone: true,
      showMeanOverlay: true
    },
    chartHoverIndex: null,

    checkedActions: new Map(), // reportId -> Set<number>
    dismissedErrors: new Set(),

    // Render signatures to prevent DOM flicker during live polling
    sigs: {
      header: "",
      analysis: "",
      conclusion: "",
      actions: "",
      timeline: "",
      evidence: "",
      citations: "",
      history: ""
    }
  };

  const timers = {
    activePoll: null,
    historyPoll: null,
    statusPoll: null,
    elapsedTick: null
  };

  let detailRequestSeq = 0;
  let chartResizeObserver = null;
  let chartRenderState = null;

  /* ========================================================================
     DOM References
     ======================================================================== */

  const dom = {
    statusPill: document.getElementById("status-pill"),
    statusLabel: document.getElementById("status-label"),
    statusMeta: document.getElementById("status-meta"),
    btnRefreshStatus: document.getElementById("btn-refresh-status"),
    headerHistoryCount: document.getElementById("header-history-count"),

    bannerRegion: document.getElementById("banner-region"),
    scenariosGrid: document.getElementById("scenarios-grid"),
    scenariosCount: document.getElementById("scenarios-count"),

    telemetryScenarioIcon: document.getElementById("telemetry-scenario-icon"),
    telemetryTitle: document.getElementById("telemetry-title"),
    telemetryService: document.getElementById("telemetry-service"),
    telemetrySeverity: document.getElementById("telemetry-severity"),
    telemetrySummary: document.getElementById("telemetry-summary"),
    btnRun: document.getElementById("btn-run-investigation"),
    btnRunLabel: document.getElementById("btn-run-label"),
    runReadinessNote: document.getElementById("run-readiness-note"),

    chartMetricLegend: document.getElementById("chart-metric-legend"),
    chartThresholdLegend: document.getElementById("chart-threshold-legend"),
    chartMeanLegendItem: document.getElementById("chart-mean-legend-item"),
    chartMeanLegend: document.getElementById("chart-mean-legend"),
    toggleThresholdZone: document.getElementById("toggle-threshold-zone"),
    toggleMeanWrap: document.getElementById("toggle-mean-wrap"),
    toggleMeanOverlay: document.getElementById("toggle-mean-overlay"),
    chartStage: document.getElementById("telemetry-chart-stage"),
    chartTooltip: document.getElementById("telemetry-tooltip"),
    pointReadout: document.getElementById("telemetry-point-readout"),
    statsStrip: document.getElementById("telemetry-stats-strip"),

    standbyView: document.getElementById("investigation-standby"),
    standbyScenarioName: document.getElementById("standby-scenario-name"),
    standbyModelNote: document.getElementById("standby-model-note"),
    btnStandbyRun: document.getElementById("btn-standby-run"),

    reportView: document.getElementById("investigation-report"),
    reportStatusBadge: document.getElementById("report-status-badge"),
    reportElapsed: document.getElementById("report-elapsed"),
    reportIdText: document.getElementById("report-id-text"),
    btnCopyId: document.getElementById("btn-copy-id"),
    reportScenarioBadge: document.getElementById("report-scenario-badge"),
    reportCreated: document.getElementById("report-created"),
    reportModel: document.getElementById("report-model"),
    btnExportJson: document.getElementById("btn-export-json"),
    btnExportMd: document.getElementById("btn-export-md"),
    btnCopySummary: document.getElementById("btn-copy-summary"),

    reportPollBanner: document.getElementById("report-poll-banner"),
    reportPollError: document.getElementById("report-poll-error"),
    btnResumePoll: document.getElementById("btn-resume-poll"),
    reportErrorCallout: document.getElementById("report-error-callout"),
    reportErrorMessage: document.getElementById("report-error-message"),

    reportAnalysisGrid: document.getElementById("report-analysis-grid"),
    reportConclusionModel: document.getElementById("report-conclusion-model"),
    reportConclusionContent: document.getElementById("report-conclusion-content"),
    reportActionsCount: document.getElementById("report-actions-count"),
    reportActionsList: document.getElementById("report-actions-list"),
    reportStepsCount: document.getElementById("report-steps-count"),
    reportTimelineList: document.getElementById("report-timeline-list"),
    reportEvidenceCount: document.getElementById("report-evidence-count"),
    reportEvidenceList: document.getElementById("report-evidence-list"),
    reportCitationsCount: document.getElementById("report-citations-count"),
    reportCitationsList: document.getElementById("report-citations-list"),

    historyCount: document.getElementById("history-count"),
    historyRunningPill: document.getElementById("history-running-pill"),
    btnRefreshHistory: document.getElementById("btn-refresh-history"),
    filterHistoryAll: document.getElementById("filter-history-all"),
    filterHistoryScenario: document.getElementById("filter-history-scenario"),
    historyList: document.getElementById("history-list"),

    srAnnouncer: document.getElementById("sr-announcer"),
    toastRegion: document.getElementById("toast-region")
  };

  /* ========================================================================
     Safe DOM & Formatting Utilities
     ======================================================================== */

  function isFiniteNumber(value) {
    return typeof value === "number" && Number.isFinite(value);
  }

  function isNonEmptyString(value) {
    return typeof value === "string" && value.trim().length > 0;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [key, val] of Object.entries(attrs)) {
        if (val !== undefined && val !== null) {
          node.setAttribute(key, String(val));
        }
      }
    }
    return node;
  }

  function svgIcon(symbolId, size = 16, className = "icon") {
    const svg = svgEl("svg", {
      class: className,
      width: size,
      height: size,
      "aria-hidden": "true",
      focusable: "false"
    });
    const use = svgEl("use", { href: `#${symbolId}` });
    svg.appendChild(use);
    return svg;
  }

  function scenarioIconId(id) {
    if (typeof id === "string" && Object.prototype.hasOwnProperty.call(SCENARIO_ICONS, id)) {
      return SCENARIO_ICONS[id];
    }
    return "icon-scenario-default";
  }

  function classifySeverity(raw) {
    const val = String(raw || "").trim().toLowerCase();
    if (!val) return "unknown";
    if (val.includes("crit") || val === "p1" || val === "sev1" || val === "sev-1") return "critical";
    if (val.includes("high") || val === "p2" || val === "sev2" || val === "sev-2") return "high";
    if (val.includes("med") || val.includes("warn") || val === "p3" || val === "sev3") return "medium";
    if (val.includes("low") || val.includes("info") || val === "p4") return "low";
    return "medium";
  }

  function normalizeStatus(raw) {
    const val = String(raw || "").trim().toLowerCase();
    if (val === "running" || val === "complete" || val === "failed") return val;
    return "running";
  }

  function formatNumber(value, maxDecimals = 2) {
    if (!isFiniteNumber(value)) return "—";
    const abs = Math.abs(value);
    let decimals = maxDecimals;
    if (Number.isInteger(value)) {
      decimals = 0;
    } else if (abs >= 1000) {
      decimals = 1;
    } else if (abs < 1 && abs > 0) {
      decimals = 3;
    }
    return new Intl.NumberFormat(undefined, {
      maximumFractionDigits: decimals
    }).format(value);
  }

  function formatMetricValue(value, unit) {
    if (!isFiniteNumber(value)) return "—";
    const formatted = formatNumber(value);
    if (!isNonEmptyString(unit)) return formatted;
    const trimmed = unit.trim();
    if (trimmed === "%" || trimmed === "$") {
      return trimmed === "$" ? `$${formatted}` : `${formatted}%`;
    }
    return `${formatted} ${trimmed}`;
  }

  function parseIsoDate(iso) {
    if (!isNonEmptyString(iso)) return null;
    const time = Date.parse(iso);
    if (!Number.isFinite(time)) return null;
    return new Date(time);
  }

  function formatUtcTimestamp(iso) {
    const date = parseIsoDate(iso);
    if (!date) return "—";
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())} ${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}:${pad(date.getUTCSeconds())} UTC`;
  }

  function formatUtcTimeOnly(iso) {
    const date = parseIsoDate(iso);
    if (!date) return "—";
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}:${pad(date.getUTCSeconds())} UTC`;
  }

  function formatRelativeTime(iso) {
    const date = parseIsoDate(iso);
    if (!date) return "—";
    const diffSec = Math.round((Date.now() - date.getTime()) / 1000);
    if (diffSec < 0) return "just now";
    if (diffSec < 10) return "just now";
    if (diffSec < 60) return `${diffSec}s ago`;
    const mins = Math.floor(diffSec / 60);
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    const days = Math.floor(hrs / 24);
    return `${days}d ago`;
  }

  function formatElapsed(ms) {
    const totalSec = Math.max(0, Math.floor(ms / 1000));
    const mins = Math.floor(totalSec / 60);
    const secs = totalSec % 60;
    if (mins > 0) return `${mins}m ${String(secs).padStart(2, "0")}s`;
    return `${secs}s`;
  }

  function shortId(id) {
    if (!isNonEmptyString(id)) return "—";
    return id.length > 16 ? `${id.slice(0, 12)}…` : id;
  }

  function escapeRegex(str) {
    return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function sanitizeFilename(str) {
    return String(str || "report").replace(/[^a-zA-Z0-9_-]/g, "_");
  }

  function announce(message) {
    if (!dom.srAnnouncer) return;
    dom.srAnnouncer.textContent = "";
    window.requestAnimationFrame(() => {
      dom.srAnnouncer.textContent = message;
    });
  }

  function showToast(message, tone = "info") {
    const toast = el("div", "toast");
    toast.setAttribute("data-tone", tone);
    toast.appendChild(svgIcon(tone === "error" ? "icon-alert" : "icon-check", 15));
    toast.appendChild(el("span", "", message));
    dom.toastRegion.appendChild(toast);
    window.setTimeout(() => {
      toast.remove();
    }, 3200);
  }

  function getScenarioById(id) {
    return state.scenarios.find((item) => item && item.id === id) || null;
  }

  function getSelectedScenario() {
    return getScenarioById(state.selectedScenarioId);
  }

  function getSanitizedSeries(scenario) {
    if (!scenario || !Array.isArray(scenario.series)) return [];
    return scenario.series.filter((v) => isFiniteNumber(v));
  }

  /* ========================================================================
     Same-Origin API Client
     ======================================================================== */

  async function apiFetch(url, options = {}) {
    const controller = new AbortController();
    const timeoutMs = options.timeoutMs || 15000;
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);

    try {
      const response = await window.fetch(url, {
        method: options.method || "GET",
        headers: {
          Accept: "application/json",
          ...(options.body ? { "Content-Type": "application/json" } : {}),
          ...(options.headers || {})
        },
        body: options.body ? JSON.stringify(options.body) : undefined,
        cache: "no-store",
        signal: controller.signal
      });

      const contentType = response.headers.get("content-type") || "";
      let payload = null;
      let rawText = "";

      try {
        rawText = await response.text();
        if (rawText && (contentType.includes("json") || rawText.trim().startsWith("{") || rawText.trim().startsWith("["))) {
          payload = JSON.parse(rawText);
        }
      } catch (_parseErr) {
        payload = null;
      }

      if (!response.ok) {
        const detail =
          (payload && (payload.error || payload.detail || payload.message)) ||
          (rawText && rawText.length < 220 ? rawText.trim() : "") ||
          `HTTP ${response.status} ${response.statusText || "Error"}`;
        const err = new Error(String(detail));
        err.status = response.status;
        throw err;
      }

      if (payload === null) {
        throw new Error("Server returned an empty or non-JSON response.");
      }

      return payload;
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw new Error("Request timed out contacting SentinelOps API.");
      }
      throw err;
    } finally {
      window.clearTimeout(timer);
    }
  }

  /* ========================================================================
     Data Fetching & Polling Orchestration
     ======================================================================== */

  async function fetchStatus(manual = false) {
    if (manual) dom.btnRefreshStatus.classList.add("is-spinning");
    try {
      const data = await apiFetch(API.status);
      if (typeof data !== "object" || data === null || Array.isArray(data)) {
        throw new Error("Unexpected status payload.");
      }
      state.status = {
        model: isNonEmptyString(data.model) ? data.model.trim() : "",
        ready: Boolean(data.ready),
        region: isNonEmptyString(data.region) ? data.region.trim() : ""
      };
      state.statusError = null;
      state.dismissedErrors.delete("status");
    } catch (err) {
      state.statusError = err.message || "Unable to reach /api/status.";
      state.dismissedErrors.delete("status");
    } finally {
      state.statusLoading = false;
      dom.btnRefreshStatus.classList.remove("is-spinning");
      renderStatusHeader();
      renderRunControls();
      renderBanners();
      scheduleStatusPoll();
    }
  }

  async function fetchScenarios() {
    state.scenariosLoading = true;
    try {
      const data = await apiFetch(API.scenarios);
      if (!Array.isArray(data)) {
        throw new Error("Expected an array of scenarios from /api/scenarios.");
      }
      state.scenarios = data.filter((item) => item && isNonEmptyString(item.id));
      state.scenariosError = null;
      state.dismissedErrors.delete("scenarios");

      if (!state.selectedScenarioId || !getScenarioById(state.selectedScenarioId)) {
        state.selectedScenarioId = state.scenarios.length > 0 ? state.scenarios[0].id : null;
      }
    } catch (err) {
      state.scenariosError = err.message || "Unable to load incident scenarios.";
      state.dismissedErrors.delete("scenarios");
    } finally {
      state.scenariosLoading = false;
      renderScenarios();
      renderTelemetryPanel();
      renderBanners();
      renderHistorySidebar(true);
    }
  }

  async function fetchInvestigations(manual = false) {
    if (manual) dom.btnRefreshHistory.classList.add("is-spinning");
    try {
      const data = await apiFetch(API.investigations);
      if (!Array.isArray(data)) {
        throw new Error("Expected an array of investigations from /api/investigations.");
      }
      state.investigations = data.filter((item) => item && isNonEmptyString(item.id));
      state.investigationsError = null;
      state.dismissedErrors.delete("investigations");

      // Sync currently active report if present in list and newer/equal
      if (state.activeInvestigationId) {
        const match = state.investigations.find((r) => r.id === state.activeInvestigationId);
        if (match && (!state.activeReport || normalizeStatus(state.activeReport.status) !== "running")) {
          state.activeReport = match;
        }
      }
    } catch (err) {
      state.investigationsError = err.message || "Unable to load investigation history.";
      state.dismissedErrors.delete("investigations");
    } finally {
      state.investigationsLoading = false;
      dom.btnRefreshHistory.classList.remove("is-spinning");
      renderScenarios();
      renderHistorySidebar();
      renderBanners();
      scheduleHistoryPoll();
    }
  }

  function upsertInvestigationInHistory(report) {
    if (!report || !isNonEmptyString(report.id)) return;
    const idx = state.investigations.findIndex((r) => r.id === report.id);
    if (idx === -1) {
      state.investigations = [report, ...state.investigations];
    } else {
      state.investigations = state.investigations.map((r, i) => (i === idx ? report : r));
    }
  }

  async function fetchActiveInvestigationDetail(id, isPoll = false) {
    const seq = ++detailRequestSeq;
    try {
      const report = await apiFetch(API.investigation(id));
      if (seq !== detailRequestSeq || state.activeInvestigationId !== id) {
        return;
      }
      if (typeof report !== "object" || report === null || Array.isArray(report)) {
        throw new Error("Unexpected report payload.");
      }

      const prevStatus = state.activeReport ? normalizeStatus(state.activeReport.status) : null;
      const nextStatus = normalizeStatus(report.status);
      const prevStepCount = Array.isArray(state.activeReport?.steps) ? state.activeReport.steps.length : 0;
      const nextStepCount = Array.isArray(report.steps) ? report.steps.length : 0;

      state.activeReport = report;
      state.activeReportPollError = null;
      state.activePollFailures = 0;
      upsertInvestigationInHistory(report);

      renderInvestigationWorkspace();
      renderHistorySidebar();
      renderScenarios();
      updateChartMeanOverlay();

      if (isPoll && nextStepCount > prevStepCount) {
        const latest = report.steps[nextStepCount - 1];
        if (latest && isNonEmptyString(latest.label)) {
          announce(`Investigation step ${nextStepCount}: ${latest.label}`);
        }
      }

      if (nextStatus === "running") {
        scheduleActivePoll();
        ensureElapsedTimer();
      } else {
        stopActivePoll();
        stopElapsedTimer();
        if (prevStatus === "running") {
          announce(
            nextStatus === "complete"
              ? "Investigation completed."
              : "Investigation ended with an error."
          );
          fetchInvestigations(false);
        }
      }
    } catch (err) {
      if (seq !== detailRequestSeq || state.activeInvestigationId !== id) {
        return;
      }
      state.activePollFailures += 1;
      state.activeReportPollError = err.message || "Failed to fetch investigation status.";
      renderReportPollBanner();

      if (
        state.activeReport &&
        normalizeStatus(state.activeReport.status) === "running" &&
        state.activePollFailures < MAX_POLL_FAILURES
      ) {
        const backoffMs = Math.min(10000, POLL_ACTIVE_MS * Math.pow(1.6, state.activePollFailures));
        scheduleActivePoll(backoffMs);
      } else {
        stopActivePoll();
      }
    }
  }

  async function launchInvestigation() {
    const scenario = getSelectedScenario();
    if (!scenario || state.isSubmitting) return;

    state.isSubmitting = true;
    state.dismissedErrors.delete("launch");
    renderRunControls();

    try {
      const result = await apiFetch(API.investigations, {
        method: "POST",
        body: { scenario: scenario.id }
      });

      if (!result || !isNonEmptyString(result.id)) {
        throw new Error("API did not return an investigation ID.");
      }

      const newId = result.id.trim();
      resetReportRenderSigs();
      state.activeInvestigationId = newId;
      state.activeReport = {
        id: newId,
        scenario: scenario.id,
        status: "running"
      };
      state.activeReportPollError = null;
      state.activePollFailures = 0;

      upsertInvestigationInHistory(state.activeReport);
      renderInvestigationWorkspace();
      renderHistorySidebar();
      renderScenarios();
      showToast(`Started AI investigation for ${scenario.title || scenario.id}`);
      announce(`Started AI investigation ${newId} for ${scenario.title || scenario.id}`);

      await fetchActiveInvestigationDetail(newId, false);
      fetchInvestigations(false);
    } catch (err) {
      const message = err.message || "Could not start investigation.";
      state.launchError = message;
      state.dismissedErrors.delete("launch");
      renderBanners();
      showToast(message, "error");
    } finally {
      state.isSubmitting = false;
      renderRunControls();
    }
  }

  function scheduleActivePoll(delayMs = POLL_ACTIVE_MS) {
    stopActivePoll();
    if (!state.activeInvestigationId || document.hidden) return;
    if (state.activeReport && normalizeStatus(state.activeReport.status) !== "running") return;
    timers.activePoll = window.setTimeout(() => {
      if (state.activeInvestigationId) {
        fetchActiveInvestigationDetail(state.activeInvestigationId, true);
      }
    }, delayMs);
  }

  function stopActivePoll() {
    if (timers.activePoll !== null) {
      window.clearTimeout(timers.activePoll);
      timers.activePoll = null;
    }
  }

  function scheduleHistoryPoll() {
    if (timers.historyPoll !== null) {
      window.clearTimeout(timers.historyPoll);
      timers.historyPoll = null;
    }
    if (document.hidden) return;
    const hasRunning = state.investigations.some((r) => normalizeStatus(r.status) === "running");
    if (!hasRunning) return;
    timers.historyPoll = window.setTimeout(() => {
      fetchInvestigations(false);
    }, POLL_HISTORY_MS);
  }

  function scheduleStatusPoll() {
    if (timers.statusPoll !== null) {
      window.clearTimeout(timers.statusPoll);
      timers.statusPoll = null;
    }
    if (document.hidden) return;
    const needsWatch = !state.status || !state.status.ready || Boolean(state.statusError);
    if (!needsWatch) return;
    timers.statusPoll = window.setTimeout(() => {
      fetchStatus(false);
    }, POLL_STATUS_MS);
  }

  function ensureElapsedTimer() {
    if (timers.elapsedTick !== null) return;
    timers.elapsedTick = window.setInterval(updateElapsedChip, 1000);
    updateElapsedChip();
  }

  function stopElapsedTimer() {
    if (timers.elapsedTick !== null) {
      window.clearInterval(timers.elapsedTick);
      timers.elapsedTick = null;
    }
  }

  function updateElapsedChip() {
    const report = state.activeReport;
    if (!report || normalizeStatus(report.status) !== "running") {
      dom.reportElapsed.hidden = true;
      stopElapsedTimer();
      return;
    }
    const createdDate = parseIsoDate(report.created);
    if (!createdDate) {
      dom.reportElapsed.hidden = true;
      return;
    }
    dom.reportElapsed.hidden = false;
    dom.reportElapsed.textContent = `Elapsed ${formatElapsed(Date.now() - createdDate.getTime())}`;
  }

  /* ========================================================================
     Selection Handlers
     ======================================================================== */

  function resetReportRenderSigs() {
    state.sigs.header = "";
    state.sigs.analysis = "";
    state.sigs.conclusion = "";
    state.sigs.actions = "";
    state.sigs.timeline = "";
    state.sigs.evidence = "";
    state.sigs.citations = "";
  }

  function selectScenario(scenarioId) {
    if (!scenarioId || scenarioId === state.selectedScenarioId) return;
    state.selectedScenarioId = scenarioId;
    state.chartHoverIndex = null;

    // Pick the newest report for this scenario if one exists; otherwise show standby view
    const latestForScenario = state.investigations.find((r) => r.scenario === scenarioId) || null;
    if (latestForScenario) {
      selectInvestigation(latestForScenario.id, false);
    } else {
      stopActivePoll();
      stopElapsedTimer();
      detailRequestSeq += 1;
      resetReportRenderSigs();
      state.activeInvestigationId = null;
      state.activeReport = null;
      state.activeReportPollError = null;
      state.activePollFailures = 0;
      renderInvestigationWorkspace();
      renderHistorySidebar(true);
    }

    renderScenarios();
    renderTelemetryPanel();
  }

  function selectInvestigation(investigationId, syncScenario = true) {
    const found = state.investigations.find((r) => r.id === investigationId) || null;
    if (syncScenario && found && isNonEmptyString(found.scenario) && getScenarioById(found.scenario)) {
      if (state.selectedScenarioId !== found.scenario) {
        state.selectedScenarioId = found.scenario;
        state.chartHoverIndex = null;
        renderScenarios();
        renderTelemetryPanel();
      }
    }

    stopActivePoll();
    stopElapsedTimer();
    resetReportRenderSigs();

    state.activeInvestigationId = investigationId;
    state.activeReport = found;
    state.activeReportPollError = null;
    state.activePollFailures = 0;

    renderInvestigationWorkspace();
    renderHistorySidebar(true);
    updateChartMeanOverlay();

    fetchActiveInvestigationDetail(investigationId, false);
  }

  /* ========================================================================
     Header & Global Error Banners
     ======================================================================== */

  function renderStatusHeader() {
    if (state.statusLoading) {
      dom.statusPill.setAttribute("data-state", "loading");
      dom.statusLabel.textContent = "Checking Inference…";
      dom.statusMeta.textContent = "—";
      return;
    }

    if (state.statusError) {
      dom.statusPill.setAttribute("data-state", "error");
      dom.statusLabel.textContent = "API Unreachable";
      dom.statusMeta.textContent = "Check /api/status";
      return;
    }

    const { ready, model, region } = state.status || {};
    dom.statusPill.setAttribute("data-state", ready ? "ready" : "standby");
    dom.statusLabel.textContent = ready ? "Live AI Ready" : "Inference Not Ready";

    const parts = [];
    if (model) parts.push(model);
    if (region) parts.push(region);
    dom.statusMeta.textContent = parts.length > 0 ? parts.join(" · ") : "Model metadata unavailable";

    if (dom.standbyModelNote) {
      if (ready && model) {
        dom.standbyModelNote.textContent = `Live inference model: ${model}${region ? ` (${region})` : ""}. All incident signals are simulated with zero external actions.`;
      } else if (!ready) {
        dom.standbyModelNote.textContent = "Inference engine reports not ready. Simulation telemetry remains available to inspect.";
      } else {
        dom.standbyModelNote.textContent = "All incident signals are simulated; AI inference runs live without executing external actions.";
      }
    }
  }

  function renderRunControls() {
    const scenario = getSelectedScenario();
    const canRun = Boolean(scenario) && !state.isSubmitting;
    const isReady = Boolean(state.status && state.status.ready);

    dom.btnRun.disabled = !canRun;
    dom.btnStandbyRun.disabled = !canRun;
    dom.btnRun.classList.toggle("is-busy", state.isSubmitting);
    dom.btnRunLabel.textContent = state.isSubmitting ? "Launching Inference…" : "Run AI Investigation";

    if (state.statusError) {
      dom.runReadinessNote.textContent = "Status check failed — launching will attempt live inference directly.";
      dom.runReadinessNote.classList.add("is-warning");
    } else if (state.status && !isReady) {
      dom.runReadinessNote.textContent = "Inference backend currently reports not ready.";
      dom.runReadinessNote.classList.add("is-warning");
    } else if (state.status && state.status.model) {
      dom.runReadinessNote.textContent = `Live inference via ${state.status.model} · Simulated incident only.`;
      dom.runReadinessNote.classList.remove("is-warning");
    } else {
      dom.runReadinessNote.textContent = "Triggers live model inference on this simulated incident.";
      dom.runReadinessNote.classList.remove("is-warning");
    }
  }

  function renderBanners() {
    const items = [];
    if (state.scenariosError && !state.dismissedErrors.has("scenarios")) {
      items.push({
        key: "scenarios",
        tone: "danger",
        title: "Scenarios unavailable:",
        message: state.scenariosError,
        retry: () => fetchScenarios()
      });
    }
    if (state.statusError && !state.dismissedErrors.has("status")) {
      items.push({
        key: "status",
        tone: "warning",
        title: "Inference status error:",
        message: state.statusError,
        retry: () => fetchStatus(true)
      });
    }
    if (state.investigationsError && !state.dismissedErrors.has("investigations")) {
      items.push({
        key: "investigations",
        tone: "warning",
        title: "History unavailable:",
        message: state.investigationsError,
        retry: () => fetchInvestigations(true)
      });
    }
    if (state.launchError && !state.dismissedErrors.has("launch")) {
      items.push({
        key: "launch",
        tone: "danger",
        title: "Investigation launch failed:",
        message: state.launchError,
        retry: null
      });
    }

    const fragment = document.createDocumentFragment();
    for (const item of items) {
      const banner = el("div", "global-banner");
      banner.setAttribute("role", "alert");
      banner.setAttribute("data-tone", item.tone);
      banner.appendChild(svgIcon("icon-alert", 17));

      const body = el("div", "global-banner-body");
      body.appendChild(el("span", "global-banner-title", item.title));
      body.appendChild(el("span", "", item.message));
      banner.appendChild(body);

      const actions = el("div", "global-banner-actions");
      if (item.retry) {
        const retryBtn = el("button", "btn btn-secondary btn-xs", "Retry");
        retryBtn.type = "button";
        retryBtn.addEventListener("click", item.retry);
        actions.appendChild(retryBtn);
      }

      const dismissBtn = el("button", "icon-btn");
      dismissBtn.type = "button";
      dismissBtn.setAttribute("aria-label", "Dismiss error");
      dismissBtn.appendChild(svgIcon("icon-x", 14));
      dismissBtn.addEventListener("click", () => {
        state.dismissedErrors.add(item.key);
        if (item.key === "launch") state.launchError = null;
        renderBanners();
      });
      actions.appendChild(dismissBtn);

      banner.appendChild(actions);
      fragment.appendChild(banner);
    }

    dom.bannerRegion.replaceChildren(fragment);
  }

  /* ========================================================================
     5 Incident Scenarios Strip + Sparklines
     ======================================================================== */

  function buildSparklineSvg(series, threshold) {
    const svg = svgEl("svg", {
      class: "sparkline-svg",
      viewBox: "0 0 78 28",
      "aria-hidden": "true",
      focusable: "false"
    });

    if (series.length === 0) return svg;

    const vals = isFiniteNumber(threshold) ? [...series, threshold] : [...series];
    let min = Math.min(...vals);
    let max = Math.max(...vals);
    if (max === min) {
      min -= 1;
      max += 1;
    }

    const padX = 2;
    const padY = 3;
    const w = 78 - padX * 2;
    const h = 28 - padY * 2;

    const toY = (v) => padY + h - ((v - min) / (max - min)) * h;
    const toX = (i) => (series.length === 1 ? padX + w / 2 : padX + (i / (series.length - 1)) * w);

    if (isFiniteNumber(threshold)) {
      const ty = toY(threshold);
      svg.appendChild(
        svgEl("line", {
          x1: padX,
          y1: ty.toFixed(1),
          x2: 78 - padX,
          y2: ty.toFixed(1),
          stroke: "#fbbf24",
          "stroke-opacity": "0.65",
          "stroke-width": "1",
          "stroke-dasharray": "2.5 2.5"
        })
      );
    }

    if (series.length > 1) {
      const pts = series.map((v, i) => `${toX(i).toFixed(1)},${toY(v).toFixed(1)}`).join(" ");
      svg.appendChild(
        svgEl("polyline", {
          points: pts,
          fill: "none",
          stroke: "#22d3ee",
          "stroke-width": "1.6",
          "stroke-linejoin": "round",
          "stroke-linecap": "round"
        })
      );
    }

    const lastIdx = series.length - 1;
    const lastVal = series[lastIdx];
    const breaching = isFiniteNumber(threshold) && lastVal > threshold;
    svg.appendChild(
      svgEl("circle", {
        cx: toX(lastIdx).toFixed(1),
        cy: toY(lastVal).toFixed(1),
        r: "2.4",
        fill: breaching ? "#fbbf24" : "#22d3ee"
      })
    );

    return svg;
  }

  function renderScenarios() {
    if (state.scenariosLoading) {
      dom.scenariosCount.textContent = "Loading…";
      return;
    }

    if (state.scenarios.length === 0) {
      dom.scenariosCount.textContent = "0 scenarios";
      const empty = el("div", "scenario-empty-state");
      empty.appendChild(
        el(
          "p",
          "",
          state.scenariosError
            ? "Could not load simulated incident scenarios from /api/scenarios."
            : "No incident scenarios were returned by /api/scenarios."
        )
      );
      const retry = el("button", "btn btn-secondary btn-sm", "Reload Scenarios");
      retry.type = "button";
      retry.addEventListener("click", () => fetchScenarios());
      empty.appendChild(retry);
      dom.scenariosGrid.replaceChildren(empty);
      return;
    }

    dom.scenariosCount.textContent = `${state.scenarios.length} available`;

    const runningScenarioIds = new Set(
      state.investigations
        .filter((r) => normalizeStatus(r.status) === "running" && isNonEmptyString(r.scenario))
        .map((r) => r.scenario)
    );

    const fragment = document.createDocumentFragment();

    for (const scenario of state.scenarios) {
      const isSelected = scenario.id === state.selectedScenarioId;
      const series = getSanitizedSeries(scenario);
      const hasThreshold = isFiniteNumber(scenario.threshold);
      const peak = series.length > 0 ? Math.max(...series) : null;
      const hasBreach = hasThreshold && peak !== null && peak > scenario.threshold;

      const card = el("button", "scenario-card");
      card.type = "button";
      card.setAttribute("role", "listitem");
      card.setAttribute("aria-pressed", String(isSelected));
      card.addEventListener("click", () => selectScenario(scenario.id));

      const top = el("div", "scenario-card-top");
      const iconWrap = el("span", "scenario-icon-wrap");
      iconWrap.appendChild(svgIcon(scenarioIconId(scenario.id), 18));
      top.appendChild(iconWrap);

      const badges = el("div", "scenario-card-badges");
      if (runningScenarioIds.has(scenario.id)) {
        const liveDot = el("span", "scenario-live-dot");
        liveDot.title = "Live AI investigation running";
        liveDot.setAttribute("aria-label", "Investigation running");
        badges.appendChild(liveDot);
      }
      const sev = el("span", "severity-badge", isNonEmptyString(scenario.severity) ? scenario.severity : "INFO");
      sev.setAttribute("data-level", classifySeverity(scenario.severity));
      badges.appendChild(sev);
      top.appendChild(badges);
      card.appendChild(top);

      const body = el("div", "scenario-card-body");
      body.appendChild(el("h3", "scenario-card-title", scenario.title || scenario.id));
      body.appendChild(el("span", "scenario-card-service", scenario.service || scenario.id));
      card.appendChild(body);

      const foot = el("div", "scenario-card-foot");
      const metricBox = el("div", "scenario-metric-readout");
      metricBox.appendChild(el("span", "scenario-metric-name", scenario.metric || "Metric"));
      const valText = peak !== null ? `Peak ${formatMetricValue(peak, scenario.unit)}` : "No data";
      const valNode = el("span", `scenario-metric-val${hasBreach ? " is-breach" : ""}`, valText);
      metricBox.appendChild(valNode);
      foot.appendChild(metricBox);

      foot.appendChild(buildSparklineSvg(series, scenario.threshold));
      card.appendChild(foot);

      fragment.appendChild(card);
    }

    dom.scenariosGrid.replaceChildren(fragment);
  }

  /* ========================================================================
     Telemetry Panel & Interactive Responsive SVG Chart
     ======================================================================== */

  function getActiveReportMeanForScenario(scenario) {
    if (!scenario || !state.activeReport) return null;
    if (state.activeReport.scenario !== scenario.id) return null;
    const mean = state.activeReport.analysis && state.activeReport.analysis.mean;
    return isFiniteNumber(mean) ? mean : null;
  }

  function updateChartMeanOverlay() {
    const scenario = getSelectedScenario();
    const reportMean = getActiveReportMeanForScenario(scenario);
    const available = isFiniteNumber(reportMean);

    dom.toggleMeanWrap.hidden = !available;
    dom.chartMeanLegendItem.hidden = !available || !state.chartPrefs.showMeanOverlay;
    if (available) {
      dom.chartMeanLegend.textContent = `Reported Mean (${formatMetricValue(reportMean, scenario.unit)})`;
    }
    renderTelemetryChart();
  }

  function renderTelemetryPanel() {
    const scenario = getSelectedScenario();
    renderRunControls();

    if (!scenario) {
      dom.telemetryScenarioIcon.replaceChildren();
      dom.telemetryTitle.textContent = state.scenariosLoading
        ? "Loading Incident Scenarios…"
        : "No Scenario Selected";
      dom.telemetryService.textContent = "—";
      dom.telemetrySeverity.textContent = "—";
      dom.telemetrySeverity.setAttribute("data-level", "unknown");
      dom.telemetrySummary.textContent = state.scenariosError
        ? "Scenario data could not be retrieved from the backend."
        : "Select a simulated incident scenario above to inspect telemetry.";
      dom.chartMetricLegend.textContent = "Telemetry Series";
      dom.chartThresholdLegend.textContent = "Threshold";
      dom.standbyScenarioName.textContent = "—";
      dom.statsStrip.replaceChildren();
      renderTelemetryChart();
      return;
    }

    dom.telemetryScenarioIcon.replaceChildren(svgIcon(scenarioIconId(scenario.id), 18));
    dom.telemetryTitle.textContent = scenario.title || scenario.id;
    dom.telemetryService.textContent = scenario.service || scenario.id;
    dom.telemetrySeverity.textContent = isNonEmptyString(scenario.severity) ? scenario.severity : "UNKNOWN";
    dom.telemetrySeverity.setAttribute("data-level", classifySeverity(scenario.severity));
    dom.telemetrySummary.textContent = isNonEmptyString(scenario.summary)
      ? scenario.summary
      : "No scenario description provided.";
    dom.standbyScenarioName.textContent = `${scenario.title || scenario.id} (${scenario.service || scenario.id})`;

    dom.chartMetricLegend.textContent = isNonEmptyString(scenario.metric)
      ? `${scenario.metric}${isNonEmptyString(scenario.unit) ? ` (${scenario.unit})` : ""}`
      : "Telemetry Series";
    dom.chartThresholdLegend.textContent = isFiniteNumber(scenario.threshold)
      ? `Threshold (${formatMetricValue(scenario.threshold, scenario.unit)})`
      : "Threshold (Not set)";

    // Render honest simulated series summary strip
    const series = getSanitizedSeries(scenario);
    const hasThreshold = isFiniteNumber(scenario.threshold);
    const peak = series.length > 0 ? Math.max(...series) : null;
    const breaches = hasThreshold ? series.filter((v) => v > scenario.threshold).length : null;

    const statsFrag = document.createDocumentFragment();
    const addStat = (label, value, accentAmber = false) => {
      const wrap = el("span", "series-stat");
      wrap.appendChild(el("span", "series-stat-label", label));
      wrap.appendChild(el("span", `series-stat-val${accentAmber ? " is-amber" : ""}`, value));
      statsFrag.appendChild(wrap);
    };

    addStat("Samples", String(series.length));
    addStat("Threshold", hasThreshold ? formatMetricValue(scenario.threshold, scenario.unit) : "—");
    addStat("Series Peak", peak !== null ? formatMetricValue(peak, scenario.unit) : "—", hasThreshold && peak !== null && peak > scenario.threshold);
    addStat("Series Breaches", breaches !== null ? `${breaches}/${series.length}` : "—", breaches !== null && breaches > 0);
    dom.statsStrip.replaceChildren(statsFrag);

    updateChartMeanOverlay();
  }

  function computeNiceTicks(minVal, maxVal, desiredCount = 5) {
    let low = minVal;
    let high = maxVal;
    if (low === high) {
      const pad = low === 0 ? 1 : Math.abs(low) * 0.15;
      low -= pad;
      high += pad;
    } else {
      const range = high - low;
      low = low >= 0 ? Math.max(0, low - range * 0.1) : low - range * 0.1;
      high = high + range * 0.14;
    }

    const rawStep = (high - low) / Math.max(2, desiredCount - 1);
    const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
    const norm = rawStep / mag;
    let niceNorm = 1;
    if (norm <= 1) niceNorm = 1;
    else if (norm <= 2) niceNorm = 2;
    else if (norm <= 2.5) niceNorm = 2.5;
    else if (norm <= 5) niceNorm = 5;
    else niceNorm = 10;

    const step = niceNorm * mag;
    const niceMin = Math.floor(low / step) * step;
    const niceMax = Math.ceil(high / step) * step;
    const ticks = [];
    for (let v = niceMin; v <= niceMax + step * 0.001; v += step) {
      ticks.push(Number(v.toFixed(6)));
      if (ticks.length > 10) break;
    }
    return { min: niceMin, max: niceMax, ticks };
  }

  function renderTelemetryChart() {
    const scenario = getSelectedScenario();
    const series = getSanitizedSeries(scenario);
    chartRenderState = null;
    hideChartTooltip();

    if (!scenario || series.length === 0) {
      dom.chartStage.replaceChildren(
        el(
          "div",
          "chart-empty",
          scenario ? "No telemetry data points returned for this scenario." : "Telemetry chart will appear when a scenario is loaded."
        )
      );
      dom.pointReadout.textContent = "No telemetry points available to inspect.";
      return;
    }

    const rect = dom.chartStage.getBoundingClientRect();
    const width = Math.max(300, Math.round(rect.width || 760));
    const height = Math.max(210, Math.round(rect.height || 270));
    const pad = { top: 22, right: 20, bottom: 32, left: width < 480 ? 48 : 62 };
    const plotW = Math.max(60, width - pad.left - pad.right);
    const plotH = Math.max(60, height - pad.top - pad.bottom);

    const hasThreshold = isFiniteNumber(scenario.threshold);
    const reportMean = state.chartPrefs.showMeanOverlay ? getActiveReportMeanForScenario(scenario) : null;

    const domainValues = [...series];
    if (hasThreshold) domainValues.push(scenario.threshold);
    if (isFiniteNumber(reportMean)) domainValues.push(reportMean);

    const { min: yMin, max: yMax, ticks } = computeNiceTicks(Math.min(...domainValues), Math.max(...domainValues), 5);
    const ySpan = yMax - yMin || 1;

    const xAt = (idx) => (series.length === 1 ? pad.left + plotW / 2 : pad.left + (idx / (series.length - 1)) * plotW);
    const yAt = (val) => pad.top + plotH - ((val - yMin) / ySpan) * plotH;

    const svg = svgEl("svg", {
      viewBox: `0 0 ${width} ${height}`,
      width,
      height,
      role: "img",
      "aria-label": `${scenario.title || scenario.id} simulated telemetry chart with ${series.length} data points`
    });

    // Definitions
    const defs = svgEl("defs");

    const areaGrad = svgEl("linearGradient", { id: "sentinelAreaGrad", x1: "0", y1: "0", x2: "0", y2: "1" });
    areaGrad.appendChild(svgEl("stop", { offset: "0%", "stop-color": "#22d3ee", "stop-opacity": "0.28" }));
    areaGrad.appendChild(svgEl("stop", { offset: "100%", "stop-color": "#22d3ee", "stop-opacity": "0.01" }));
    defs.appendChild(areaGrad);

    const dangerGrad = svgEl("linearGradient", { id: "sentinelDangerGrad", x1: "0", y1: "0", x2: "0", y2: "1" });
    dangerGrad.appendChild(svgEl("stop", { offset: "0%", "stop-color": "#f43f5e", "stop-opacity": "0.14" }));
    dangerGrad.appendChild(svgEl("stop", { offset: "100%", "stop-color": "#f59e0b", "stop-opacity": "0.05" }));
    defs.appendChild(dangerGrad);

    svg.appendChild(defs);

    // Threshold danger zone fill
    if (hasThreshold && state.chartPrefs.showThresholdZone) {
      const ty = Math.max(pad.top, Math.min(pad.top + plotH, yAt(scenario.threshold)));
      const zoneHeight = Math.max(0, ty - pad.top);
      if (zoneHeight > 1) {
        svg.appendChild(
          svgEl("rect", {
            x: pad.left,
            y: pad.top,
            width: plotW,
            height: zoneHeight,
            fill: "url(#sentinelDangerGrad)"
          })
        );
      }
    }

    // Horizontal Y grid & labels
    for (const tickVal of ticks) {
      const y = yAt(tickVal);
      if (y < pad.top - 2 || y > pad.top + plotH + 2) continue;
      svg.appendChild(
        svgEl("line", {
          x1: pad.left,
          y1: y.toFixed(1),
          x2: pad.left + plotW,
          y2: y.toFixed(1),
          stroke: "rgba(148, 184, 232, 0.12)",
          "stroke-width": "1"
        })
      );
      const label = svgEl("text", {
        x: pad.left - 9,
        y: (y + 3.5).toFixed(1),
        "text-anchor": "end",
        class: "chart-axis-text"
      });
      label.textContent = formatNumber(tickVal, 1);
      svg.appendChild(label);
    }

    // X-axis baseline & sample index labels
    svg.appendChild(
      svgEl("line", {
        x1: pad.left,
        y1: pad.top + plotH,
        x2: pad.left + plotW,
        y2: pad.top + plotH,
        stroke: "rgba(148, 184, 232, 0.22)",
        "stroke-width": "1"
      })
    );

    const maxXLabels = width < 480 ? 5 : 8;
    const xStep = Math.max(1, Math.ceil((series.length - 1) / Math.max(1, maxXLabels - 1)));
    const xIndices = new Set([0, series.length - 1]);
    for (let i = 0; i < series.length; i += xStep) xIndices.add(i);

    for (const idx of Array.from(xIndices).sort((a, b) => a - b)) {
      const x = xAt(idx);
      const xLabel = svgEl("text", {
        x: x.toFixed(1),
        y: height - 10,
        "text-anchor": idx === 0 ? "start" : idx === series.length - 1 ? "end" : "middle",
        class: "chart-axis-text"
      });
      xLabel.textContent = `#${idx + 1}`;
      svg.appendChild(xLabel);
    }

    // Area fill + telemetry stroke
    const coords = series.map((val, i) => ({
      index: i,
      value: val,
      x: xAt(i),
      y: yAt(val),
      breach: hasThreshold && val > scenario.threshold
    }));

    if (coords.length > 1) {
      const linePath = coords.map((p, idx) => `${idx === 0 ? "M" : "L"}${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(" ");
      const baseY = (pad.top + plotH).toFixed(2);
      const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(2)},${baseY} L${coords[0].x.toFixed(2)},${baseY} Z`;

      svg.appendChild(svgEl("path", { d: areaPath, fill: "url(#sentinelAreaGrad)" }));
      svg.appendChild(
        svgEl("path", {
          d: linePath,
          fill: "none",
          stroke: "#22d3ee",
          "stroke-width": "2.4",
          "stroke-linejoin": "round",
          "stroke-linecap": "round"
        })
      );
    }

    // Reported Mean Overlay (when matching active report provides analysis.mean)
    if (isFiniteNumber(reportMean)) {
      const my = yAt(reportMean);
      svg.appendChild(
        svgEl("line", {
          x1: pad.left,
          y1: my.toFixed(1),
          x2: pad.left + plotW,
          y2: my.toFixed(1),
          stroke: "#34d399",
          "stroke-opacity": "0.85",
          "stroke-width": "1.4",
          "stroke-dasharray": "4 4"
        })
      );
      const meanText = `MEAN ${formatMetricValue(reportMean, scenario.unit)}`;
      const pillW = Math.min(165, meanText.length * 6.5 + 14);
      const pillY = Math.max(pad.top + 2, my - 18);
      svg.appendChild(
        svgEl("rect", {
          x: pad.left + 8,
          y: pillY,
          width: pillW,
          height: 16,
          rx: 4,
          fill: "rgba(6, 78, 59, 0.85)",
          stroke: "rgba(52, 211, 153, 0.55)",
          "stroke-width": "1"
        })
      );
      const meanLabel = svgEl("text", {
        x: pad.left + 15,
        y: pillY + 11.5,
        class: "chart-mean-tag"
      });
      meanLabel.textContent = meanText;
      svg.appendChild(meanLabel);
    }

    // Threshold Line + Badge
    if (hasThreshold) {
      const ty = yAt(scenario.threshold);
      svg.appendChild(
        svgEl("line", {
          x1: pad.left,
          y1: ty.toFixed(1),
          x2: pad.left + plotW,
          y2: ty.toFixed(1),
          stroke: "#fbbf24",
          "stroke-width": "1.7",
          "stroke-dasharray": "6 4"
        })
      );

      const tagStr = `THRESHOLD ${formatMetricValue(scenario.threshold, scenario.unit)}`;
      const tagW = Math.min(200, tagStr.length * 6.6 + 16);
      const tagX = pad.left + plotW - tagW - 6;
      const tagY = ty - 22 >= pad.top ? ty - 22 : ty + 6;
      svg.appendChild(
        svgEl("rect", {
          x: tagX,
          y: tagY,
          width: tagW,
          height: 18,
          rx: 4,
          fill: "rgba(120, 53, 15, 0.88)",
          stroke: "rgba(251, 191, 36, 0.65)",
          "stroke-width": "1"
        })
      );
      const tagText = svgEl("text", {
        x: tagX + 8,
        y: tagY + 12.5,
        class: "chart-threshold-tag"
      });
      tagText.textContent = tagStr;
      svg.appendChild(tagText);
    }

    // Data point dots
    const showNormalDots = coords.length <= 44;
    for (const pt of coords) {
      if (pt.breach) {
        svg.appendChild(
          svgEl("circle", {
            cx: pt.x.toFixed(2),
            cy: pt.y.toFixed(2),
            r: "6.5",
            fill: "rgba(251, 191, 36, 0.2)"
          })
        );
        svg.appendChild(
          svgEl("circle", {
            cx: pt.x.toFixed(2),
            cy: pt.y.toFixed(2),
            r: "3.4",
            fill: "#fbbf24",
            stroke: "#070e1c",
            "stroke-width": "1.4"
          })
        );
      } else if (showNormalDots) {
        svg.appendChild(
          svgEl("circle", {
            cx: pt.x.toFixed(2),
            cy: pt.y.toFixed(2),
            r: "2.5",
            fill: "#22d3ee",
            stroke: "#070e1c",
            "stroke-width": "1.2"
          })
        );
      }
    }

    // Interactive Crosshair & Hover Ring
    const crosshair = svgEl("line", {
      x1: 0,
      y1: pad.top,
      x2: 0,
      y2: pad.top + plotH,
      stroke: "rgba(34, 211, 238, 0.55)",
      "stroke-width": "1.2",
      "stroke-dasharray": "3 3",
      visibility: "hidden"
    });
    svg.appendChild(crosshair);

    const activeHalo = svgEl("circle", {
      cx: 0,
      cy: 0,
      r: "9",
      fill: "rgba(34, 211, 238, 0.22)",
      visibility: "hidden"
    });
    const activeDot = svgEl("circle", {
      cx: 0,
      cy: 0,
      r: "4.6",
      fill: "#67e8f9",
      stroke: "#050b16",
      "stroke-width": "2",
      visibility: "hidden"
    });
    svg.appendChild(activeHalo);
    svg.appendChild(activeDot);

    dom.chartStage.replaceChildren(svg);

    chartRenderState = {
      scenario,
      coords,
      width,
      height,
      pad,
      plotW,
      crosshair,
      activeHalo,
      activeDot
    };

    if (state.chartHoverIndex !== null && state.chartHoverIndex < coords.length) {
      highlightChartPoint(state.chartHoverIndex);
    } else {
      dom.pointReadout.textContent = `Showing ${series.length} simulated samples · Hover or focus and press ←/→ to inspect values.`;
    }
  }

  function highlightChartPoint(index) {
    if (!chartRenderState) return;
    const { scenario, coords, width, height, crosshair, activeHalo, activeDot } = chartRenderState;
    const clamped = Math.max(0, Math.min(coords.length - 1, index));
    const pt = coords[clamped];
    if (!pt) return;

    state.chartHoverIndex = clamped;

    crosshair.setAttribute("x1", pt.x.toFixed(2));
    crosshair.setAttribute("x2", pt.x.toFixed(2));
    crosshair.setAttribute("stroke", pt.breach ? "rgba(251, 191, 36, 0.72)" : "rgba(34, 211, 238, 0.6)");
    crosshair.setAttribute("visibility", "visible");

    activeHalo.setAttribute("cx", pt.x.toFixed(2));
    activeHalo.setAttribute("cy", pt.y.toFixed(2));
    activeHalo.setAttribute("fill", pt.breach ? "rgba(251, 191, 36, 0.28)" : "rgba(34, 211, 238, 0.24)");
    activeHalo.setAttribute("visibility", "visible");

    activeDot.setAttribute("cx", pt.x.toFixed(2));
    activeDot.setAttribute("cy", pt.y.toFixed(2));
    activeDot.setAttribute("fill", pt.breach ? "#fbbf24" : "#67e8f9");
    activeDot.setAttribute("visibility", "visible");

    const hasThreshold = isFiniteNumber(scenario.threshold);
    const delta = hasThreshold ? pt.value - scenario.threshold : null;
    const valStr = formatMetricValue(pt.value, scenario.unit);

    // Build tooltip safely via DOM API
    const frag = document.createDocumentFragment();
    const head = el("div", "tooltip-head");
    head.appendChild(el("span", "", `Sample #${pt.index + 1} of ${coords.length}`));
    head.appendChild(el("span", "", pt.breach ? "BREACH" : "WITHIN LIMIT"));
    frag.appendChild(head);
    frag.appendChild(el("div", "tooltip-val", valStr));

    if (delta !== null) {
      const sign = delta > 0 ? "+" : "";
      const deltaStr = `${sign}${formatMetricValue(delta, scenario.unit)} vs threshold`;
      frag.appendChild(el("div", `tooltip-delta ${pt.breach ? "is-breach" : "is-normal"}`, deltaStr));
    }

    dom.chartTooltip.setAttribute("data-breach", String(pt.breach));
    dom.chartTooltip.setAttribute("aria-hidden", "false");
    dom.chartTooltip.replaceChildren(frag);
    dom.chartTooltip.hidden = false;

    const tipW = dom.chartTooltip.offsetWidth || 180;
    const tipH = dom.chartTooltip.offsetHeight || 74;
    let left = pt.x + 14;
    if (left + tipW > width - 10) {
      left = Math.max(10, pt.x - tipW - 14);
    }
    let top = pt.y - tipH / 2;
    top = Math.max(10, Math.min(height - tipH - 10, top));
    dom.chartTooltip.style.left = `${Math.round(left)}px`;
    dom.chartTooltip.style.top = `${Math.round(top)}px`;

    const statusWord = hasThreshold ? (pt.breach ? "BREACH" : "normal") : "recorded";
    dom.pointReadout.textContent = `Sample #${pt.index + 1}/${coords.length}: ${valStr} (${statusWord})`;
  }

  function hideChartTooltip() {
    if (chartRenderState) {
      chartRenderState.crosshair.setAttribute("visibility", "hidden");
      chartRenderState.activeHalo.setAttribute("visibility", "hidden");
      chartRenderState.activeDot.setAttribute("visibility", "hidden");
    }
    dom.chartTooltip.hidden = true;
    dom.chartTooltip.setAttribute("aria-hidden", "true");
  }

  function handleChartPointer(clientX) {
    if (!chartRenderState) return;
    const rect = dom.chartStage.getBoundingClientRect();
    const relX = clientX - rect.left;
    let nearest = 0;
    let bestDist = Infinity;
    for (let i = 0; i < chartRenderState.coords.length; i += 1) {
      const dist = Math.abs(chartRenderState.coords[i].x - relX);
      if (dist < bestDist) {
        bestDist = dist;
        nearest = i;
      }
    }
    highlightChartPoint(nearest);
  }

  /* ========================================================================
     Investigation Workspace Rendering (Diffed to Avoid Flicker)
     ======================================================================== */

  function renderReportPollBanner() {
    if (state.activeReportPollError) {
      dom.reportPollError.textContent = state.activeReportPollError;
      dom.reportPollBanner.hidden = false;
    } else {
      dom.reportPollBanner.hidden = true;
    }
  }

  function renderInvestigationWorkspace() {
    const report = state.activeReport;
    if (!report) {
      dom.standbyView.hidden = false;
      dom.reportView.hidden = true;
      return;
    }

    dom.standbyView.hidden = true;
    dom.reportView.hidden = false;

    const status = normalizeStatus(report.status);
    const scenarioObj = getScenarioById(report.scenario);
    const unit = scenarioObj ? scenarioObj.unit : "";

    renderReportPollBanner();

    // 1. Header & Error Callout
    const headerSig = JSON.stringify([
      report.id,
      status,
      report.scenario,
      report.created,
      report.model,
      report.error,
      scenarioObj ? scenarioObj.title : ""
    ]);
    if (state.sigs.header !== headerSig) {
      state.sigs.header = headerSig;

      dom.reportStatusBadge.setAttribute("data-status", status);
      dom.reportStatusBadge.textContent =
        status === "running"
          ? "Live Inference Running"
          : status === "complete"
            ? "Investigation Complete"
            : "Investigation Failed";

      dom.reportIdText.textContent = report.id || "—";
      dom.reportScenarioBadge.textContent = scenarioObj
        ? `${scenarioObj.title} (${report.scenario})`
        : report.scenario || "—";
      dom.reportCreated.textContent = formatUtcTimestamp(report.created);
      dom.reportModel.textContent = isNonEmptyString(report.model)
        ? report.model
        : status === "running"
          ? "Pending…"
          : "Not reported";
      dom.reportConclusionModel.textContent = isNonEmptyString(report.model)
        ? report.model
        : "Live Inference";

      if (status === "failed" || isNonEmptyString(report.error)) {
        dom.reportErrorCallout.hidden = false;
        dom.reportErrorMessage.textContent = isNonEmptyString(report.error)
          ? report.error
          : "The investigation failed without returning an error detail.";
      } else {
        dom.reportErrorCallout.hidden = true;
        dom.reportErrorMessage.textContent = "";
      }
    }

    if (status === "running") {
      ensureElapsedTimer();
    } else {
      dom.reportElapsed.hidden = true;
      stopElapsedTimer();
    }

    // 2. Reported Analysis KPIs
    const analysisSig = JSON.stringify([status, report.analysis || null, unit]);
    if (state.sigs.analysis !== analysisSig) {
      state.sigs.analysis = analysisSig;
      renderAnalysisSection(report.analysis, status, unit);
    }

    // 3. Root-Cause Conclusion (with safe clickable evidence/citation refs)
    const refIds = collectReferenceIds(report);
    const conclusionSig = JSON.stringify([status, report.conclusion || "", refIds]);
    if (state.sigs.conclusion !== conclusionSig) {
      state.sigs.conclusion = conclusionSig;
      renderConclusionSection(report.conclusion, status, refIds);
    }

    // 4. Advisory Remediation Actions
    const actionsSig = JSON.stringify([report.id, status, Array.isArray(report.actions) ? report.actions : null]);
    if (state.sigs.actions !== actionsSig) {
      state.sigs.actions = actionsSig;
      renderActionsSection(report.id, report.actions, status);
    }

    // 5. Live Timeline Steps
    const timelineSig = JSON.stringify([status, report.created || "", Array.isArray(report.steps) ? report.steps : null]);
    if (state.sigs.timeline !== timelineSig) {
      state.sigs.timeline = timelineSig;
      renderTimelineSection(report.steps, status, report.created);
    }

    // 6. Evidence Cards
    const evidenceSig = JSON.stringify([status, Array.isArray(report.evidence) ? report.evidence : null]);
    if (state.sigs.evidence !== evidenceSig) {
      state.sigs.evidence = evidenceSig;
      renderEvidenceSection(report.evidence, status);
    }

    // 7. Knowledge Citations
    const citationsSig = JSON.stringify([status, Array.isArray(report.citations) ? report.citations : null]);
    if (state.sigs.citations !== citationsSig) {
      state.sigs.citations = citationsSig;
      renderCitationsSection(report.citations, status);
    }
  }

  function renderAnalysisSection(analysis, status, unit) {
    const hasAnalysisObj = analysis && typeof analysis === "object";
    const peak = hasAnalysisObj && isFiniteNumber(analysis.peak) ? analysis.peak : null;
    const mean = hasAnalysisObj && isFiniteNumber(analysis.mean) ? analysis.mean : null;
    const breaches = hasAnalysisObj && isFiniteNumber(analysis.breaches) ? analysis.breaches : null;

    const pendingLabel = status === "running" ? "Computing…" : "Not reported";
    const frag = document.createDocumentFragment();

    const makeTile = (label, valueText, subText, accent) => {
      const tile = el("div", "kpi-tile");
      if (accent) tile.setAttribute("data-accent", accent);
      tile.appendChild(el("span", "kpi-label", label));
      tile.appendChild(el("span", "kpi-value", valueText));
      tile.appendChild(el("span", "kpi-sub", subText));
      frag.appendChild(tile);
    };

    makeTile(
      "Reported Peak",
      peak !== null ? formatMetricValue(peak, unit) : "—",
      peak !== null ? "Maximum observed signal" : pendingLabel,
      peak !== null ? "cyan" : ""
    );

    makeTile(
      "Reported Mean",
      mean !== null ? formatMetricValue(mean, unit) : "—",
      mean !== null ? "Average across window" : pendingLabel,
      mean !== null ? "cyan" : ""
    );

    makeTile(
      "Threshold Breaches",
      breaches !== null ? formatNumber(breaches, 0) : "—",
      breaches !== null ? (breaches > 0 ? "Samples exceeding limit" : "No threshold breaches") : pendingLabel,
      breaches !== null && breaches > 0 ? "amber" : ""
    );

    dom.reportAnalysisGrid.replaceChildren(frag);
  }

  function collectReferenceIds(report) {
    const map = [];
    if (Array.isArray(report.evidence)) {
      for (const item of report.evidence) {
        if (item && isNonEmptyString(item.id)) {
          map.push({ id: item.id.trim(), kind: "evidence" });
        }
      }
    }
    if (Array.isArray(report.citations)) {
      for (const item of report.citations) {
        if (item && isNonEmptyString(item.id)) {
          map.push({ id: item.id.trim(), kind: "citation" });
        }
      }
    }
    // Sort longest first to avoid partial matches
    map.sort((a, b) => b.id.length - a.id.length);
    return map;
  }

  function appendParagraphWithRefs(pNode, text, refEntries) {
    if (!refEntries || refEntries.length === 0) {
      pNode.textContent = text;
      return;
    }

    const pattern = refEntries.map((r) => escapeRegex(r.id)).join("|");
    const regex = new RegExp(`(?<![A-Za-z0-9_-])(${pattern})(?![A-Za-z0-9_-])`, "g");
    const refLookup = new Map(refEntries.map((r) => [r.id, r.kind]));

    let lastIndex = 0;
    let match = regex.exec(text);
    while (match !== null) {
      if (match.index > lastIndex) {
        pNode.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
      }
      const matchedId = match[1];
      const kind = refLookup.get(matchedId) || "evidence";
      const chip = el("button", "inline-ref-chip", matchedId);
      chip.type = "button";
      chip.title = `Jump to ${kind} ${matchedId}`;
      chip.addEventListener("click", () => focusReferenceCard(kind, matchedId));
      pNode.appendChild(chip);

      lastIndex = regex.lastIndex;
      match = regex.exec(text);
    }

    if (lastIndex < text.length) {
      pNode.appendChild(document.createTextNode(text.slice(lastIndex)));
    }
  }

  function focusReferenceCard(kind, refId) {
    const selectorId = `ref-${kind}-${sanitizeFilename(refId)}`;
    const card = document.getElementById(selectorId);
    if (!card) return;
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    card.classList.remove("is-highlighted");
    void card.offsetWidth;
    card.classList.add("is-highlighted");
    window.setTimeout(() => card.classList.remove("is-highlighted"), 1600);
  }

  function renderConclusionSection(conclusion, status, refEntries) {
    if (!isNonEmptyString(conclusion)) {
      const placeholder = el("div", "section-placeholder");
      if (status === "running") {
        placeholder.appendChild(el("span", "pulse-bar"));
        placeholder.appendChild(el("span", "", "Synthesizing root-cause conclusion from simulated telemetry and evidence…"));
      } else {
        placeholder.appendChild(el("span", "", "No conclusion was included in this report."));
      }
      dom.reportConclusionContent.replaceChildren(placeholder);
      return;
    }

    const paragraphs = conclusion
      .trim()
      .split(/\n{2,}/)
      .map((s) => s.trim())
      .filter(Boolean);

    const frag = document.createDocumentFragment();
    for (const para of paragraphs) {
      const p = el("p");
      appendParagraphWithRefs(p, para, refEntries);
      frag.appendChild(p);
    }
    dom.reportConclusionContent.replaceChildren(frag);
  }

  function renderActionsSection(reportId, actions, status) {
    const validActions = Array.isArray(actions)
      ? actions.filter((a) => isNonEmptyString(a)).map((a) => a.trim())
      : [];

    dom.reportActionsCount.textContent = String(validActions.length);

    if (validActions.length === 0) {
      const li = el("li", "section-placeholder");
      if (status === "running") {
        li.appendChild(el("span", "pulse-bar"));
        li.appendChild(el("span", "", "Preparing advisory remediation playbook…"));
      } else {
        li.appendChild(el("span", "", "No remediation actions were reported."));
      }
      dom.reportActionsList.replaceChildren(li);
      return;
    }

    if (!state.checkedActions.has(reportId)) {
      state.checkedActions.set(reportId, new Set());
    }
    const checkedSet = state.checkedActions.get(reportId);

    const frag = document.createDocumentFragment();
    validActions.forEach((actionText, idx) => {
      const isChecked = checkedSet.has(idx);
      const li = el("li", `remediation-item${isChecked ? " is-checked" : ""}`);

      const checkboxId = `action-${sanitizeFilename(reportId)}-${idx}`;
      const checkbox = el("input", "remediation-checkbox");
      checkbox.type = "checkbox";
      checkbox.id = checkboxId;
      checkbox.checked = isChecked;
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) checkedSet.add(idx);
        else checkedSet.delete(idx);
        li.classList.toggle("is-checked", checkbox.checked);
      });

      const label = el("label", "remediation-label");
      label.htmlFor = checkboxId;
      label.appendChild(el("span", "remediation-step-num", `${String(idx + 1).padStart(2, "0")}.`));
      label.appendChild(document.createTextNode(actionText));

      const copyBtn = el("button", "icon-btn");
      copyBtn.type = "button";
      copyBtn.setAttribute("aria-label", `Copy remediation step ${idx + 1}`);
      copyBtn.title = "Copy action";
      copyBtn.appendChild(svgIcon("icon-copy", 13));
      copyBtn.addEventListener("click", () => copyToClipboard(actionText, "Remediation step copied"));

      li.appendChild(checkbox);
      li.appendChild(label);
      li.appendChild(copyBtn);
      frag.appendChild(li);
    });

    dom.reportActionsList.replaceChildren(frag);
  }

  function renderTimelineSection(steps, status, createdIso) {
    const validSteps = Array.isArray(steps)
      ? steps.filter((s) => s && (isNonEmptyString(s.label) || isNonEmptyString(s.detail)))
      : [];

    dom.reportStepsCount.textContent = `${validSteps.length} ${validSteps.length === 1 ? "step" : "steps"}`;

    if (validSteps.length === 0) {
      const li = el("li", "section-placeholder");
      if (status === "running") {
        li.appendChild(el("span", "pulse-bar"));
        li.appendChild(el("span", "", "Waiting for live investigation steps from the backend…"));
      } else {
        li.appendChild(el("span", "", "No investigation timeline steps recorded."));
      }
      dom.reportTimelineList.replaceChildren(li);
      return;
    }

    const createdDate = parseIsoDate(createdIso);
    const frag = document.createDocumentFragment();

    validSteps.forEach((step, idx) => {
      const isLast = idx === validSteps.length - 1;
      let itemClass = "timeline-item is-complete";
      if (isLast && status === "running") itemClass = "timeline-item is-active";
      else if (isLast && status === "failed") itemClass = "timeline-item is-failed";

      const li = el("li", itemClass);
      const node = el("div", "timeline-node");
      if (isLast && status === "failed") {
        node.appendChild(svgIcon("icon-alert", 13));
      } else if (!isLast || status === "complete") {
        node.appendChild(svgIcon("icon-check", 13));
      } else {
        node.textContent = String(idx + 1);
      }

      const content = el("div", "timeline-content");
      const head = el("div", "timeline-head");
      head.appendChild(el("span", "timeline-label", isNonEmptyString(step.label) ? step.label : `Step ${idx + 1}`));

      const stepDate = parseIsoDate(step.at);
      let timeText = stepDate ? formatUtcTimeOnly(step.at) : "—";
      if (stepDate && createdDate) {
        const deltaSec = Math.max(0, (stepDate.getTime() - createdDate.getTime()) / 1000);
        timeText = `${timeText} (+${deltaSec < 10 ? deltaSec.toFixed(1) : Math.round(deltaSec)}s)`;
      }
      head.appendChild(el("span", "timeline-time", timeText));
      content.appendChild(head);

      if (isNonEmptyString(step.detail)) {
        content.appendChild(el("p", "timeline-detail", step.detail));
      }

      li.appendChild(node);
      li.appendChild(content);
      frag.appendChild(li);
    });

    dom.reportTimelineList.replaceChildren(frag);
  }

  function renderEvidenceSection(evidence, status) {
    const items = Array.isArray(evidence)
      ? evidence.filter((e) => e && (isNonEmptyString(e.text) || isNonEmptyString(e.source) || isNonEmptyString(e.id)))
      : [];

    dom.reportEvidenceCount.textContent = String(items.length);

    if (items.length === 0) {
      const box = el("div", "section-placeholder");
      if (status === "running") {
        box.appendChild(el("span", "pulse-bar"));
        box.appendChild(el("span", "", "Collecting simulated log & telemetry evidence…"));
      } else {
        box.appendChild(el("span", "", "No evidence items recorded for this investigation."));
      }
      dom.reportEvidenceList.replaceChildren(box);
      return;
    }

    const frag = document.createDocumentFragment();
    items.forEach((item, idx) => {
      const card = el("article", "ref-card");
      const refId = isNonEmptyString(item.id) ? item.id.trim() : `EV-${idx + 1}`;
      card.id = `ref-evidence-${sanitizeFilename(refId)}`;

      const head = el("div", "ref-card-head");
      const idGroup = el("div", "ref-id-group");
      idGroup.appendChild(el("span", "ref-id-pill", refId));
      if (isNonEmptyString(item.source)) {
        idGroup.appendChild(el("span", "evidence-source", item.source.trim()));
      }
      head.appendChild(idGroup);

      const copyBtn = el("button", "icon-btn");
      copyBtn.type = "button";
      copyBtn.setAttribute("aria-label", `Copy evidence ${refId}`);
      copyBtn.title = "Copy evidence text";
      copyBtn.appendChild(svgIcon("icon-copy", 13));
      copyBtn.addEventListener("click", () => {
        const snippet = `[${refId}]${item.source ? ` (${item.source})` : ""} ${item.text || ""}`.trim();
        copyToClipboard(snippet, `Copied ${refId}`);
      });
      head.appendChild(copyBtn);
      card.appendChild(head);

      if (isNonEmptyString(item.text)) {
        card.appendChild(el("p", "ref-text evidence-text", item.text));
      }

      frag.appendChild(card);
    });

    dom.reportEvidenceList.replaceChildren(frag);
  }

  function renderCitationsSection(citations, status) {
    const items = Array.isArray(citations)
      ? citations.filter((c) => c && (isNonEmptyString(c.title) || isNonEmptyString(c.text) || isNonEmptyString(c.id)))
      : [];

    dom.reportCitationsCount.textContent = String(items.length);

    if (items.length === 0) {
      const box = el("div", "section-placeholder");
      if (status === "running") {
        box.appendChild(el("span", "pulse-bar"));
        box.appendChild(el("span", "", "Retrieving runbook & incident knowledge citations…"));
      } else {
        box.appendChild(el("span", "", "No knowledge citations recorded for this investigation."));
      }
      dom.reportCitationsList.replaceChildren(box);
      return;
    }

    const numericScores = items.map((c) => c.score).filter((s) => isFiniteNumber(s));
    const maxScore = numericScores.length > 0 ? Math.max(...numericScores) : 1;

    const frag = document.createDocumentFragment();
    items.forEach((item, idx) => {
      const card = el("article", "ref-card");
      const refId = isNonEmptyString(item.id) ? item.id.trim() : `CIT-${idx + 1}`;
      card.id = `ref-citation-${sanitizeFilename(refId)}`;

      const head = el("div", "ref-card-head");
      const idGroup = el("div", "ref-id-group");
      idGroup.appendChild(el("span", "ref-id-pill is-citation", refId));
      head.appendChild(idGroup);

      if (isFiniteNumber(item.score)) {
        const scoreBlock = el("div", "score-block");
        const isUnitInterval = item.score >= 0 && item.score <= 1 && maxScore <= 1;
        const pct = isUnitInterval
          ? Math.max(0, Math.min(100, item.score * 100))
          : maxScore > 0
            ? Math.max(0, Math.min(100, (item.score / maxScore) * 100))
            : 0;

        const track = el("div", "score-bar-track");
        track.setAttribute("aria-hidden", "true");
        const fill = el("div", "score-bar-fill");
        fill.style.width = `${pct.toFixed(1)}%`;
        track.appendChild(fill);

        const labelText = isUnitInterval
          ? `${item.score.toFixed(2)} (${Math.round(pct)}%)`
          : `Score ${formatNumber(item.score, 2)}`;

        scoreBlock.appendChild(track);
        scoreBlock.appendChild(el("span", "score-label", labelText));
        head.appendChild(scoreBlock);
      }

      card.appendChild(head);

      if (isNonEmptyString(item.title)) {
        card.appendChild(el("h4", "citation-title", item.title));
      }
      if (isNonEmptyString(item.text)) {
        card.appendChild(el("p", "ref-text", item.text));
      }

      frag.appendChild(card);
    });

    dom.reportCitationsList.replaceChildren(frag);
  }

  /* ========================================================================
     Investigation History Sidebar
     ======================================================================== */

  function renderHistorySidebar(force = false) {
    const total = state.investigations.length;
    dom.historyCount.textContent = String(total);
    dom.headerHistoryCount.textContent = String(total);

    const runningCount = state.investigations.filter((r) => normalizeStatus(r.status) === "running").length;
    dom.historyRunningPill.hidden = runningCount === 0;
    if (runningCount > 0) {
      dom.historyRunningPill.textContent = `${runningCount} running`;
    }

    dom.filterHistoryAll.setAttribute("aria-pressed", String(state.historyFilter === "all"));
    dom.filterHistoryScenario.setAttribute("aria-pressed", String(state.historyFilter === "scenario"));

    if (state.investigationsLoading) return;

    const filtered =
      state.historyFilter === "scenario" && state.selectedScenarioId
        ? state.investigations.filter((r) => r.scenario === state.selectedScenarioId)
        : state.investigations;

    const sig = JSON.stringify([
      state.historyFilter,
      state.selectedScenarioId,
      state.activeInvestigationId,
      state.scenarios.length,
      filtered.map((r) => [
        r.id,
        r.scenario,
        r.status,
        r.created,
        r.analysis ? r.analysis.breaches : null,
        r.error ? r.error.slice(0, 60) : "",
        r.conclusion ? r.conclusion.slice(0, 80) : ""
      ])
    ]);

    if (!force && state.sigs.history === sig) return;
    state.sigs.history = sig;

    if (filtered.length === 0) {
      const msg =
        state.historyFilter === "scenario"
          ? "No investigations yet for the selected scenario."
          : "No investigations recorded yet. Select a scenario and run an AI investigation.";
      dom.historyList.replaceChildren(el("div", "history-empty", msg));
      return;
    }

    const frag = document.createDocumentFragment();
    for (const report of filtered) {
      const isSelected = report.id === state.activeInvestigationId;
      const status = normalizeStatus(report.status);
      const scenarioObj = getScenarioById(report.scenario);

      const btn = el("button", "history-item");
      btn.type = "button";
      btn.setAttribute("role", "listitem");
      btn.setAttribute("aria-current", String(isSelected));
      btn.addEventListener("click", () => selectInvestigation(report.id, true));

      const top = el("div", "history-item-top");
      const scen = el("span", "history-scenario");
      scen.appendChild(svgIcon(scenarioIconId(report.scenario), 14));
      scen.appendChild(el("span", "history-scenario-name", scenarioObj ? scenarioObj.title : report.scenario || "Unknown"));
      top.appendChild(scen);

      const statusChip = el("span", "history-status", status);
      statusChip.setAttribute("data-status", status);
      top.appendChild(statusChip);
      btn.appendChild(top);

      const meta = el("div", "history-meta");
      meta.appendChild(el("span", "", shortId(report.id)));
      const timeLabel = formatRelativeTime(report.created);
      const timeEl = el("span", "", timeLabel);
      if (isNonEmptyString(report.created)) {
        timeEl.title = formatUtcTimestamp(report.created);
      }
      meta.appendChild(timeEl);
      btn.appendChild(meta);

      let snippet = "";
      if (status === "failed" && isNonEmptyString(report.error)) {
        snippet = `Error: ${report.error}`;
      } else if (isNonEmptyString(report.conclusion)) {
        snippet = report.conclusion;
      } else if (status === "running") {
        const stepsCount = Array.isArray(report.steps) ? report.steps.length : 0;
        const latestStep = stepsCount > 0 ? report.steps[stepsCount - 1] : null;
        snippet = latestStep && isNonEmptyString(latestStep.label)
          ? `Active step: ${latestStep.label}`
          : "Live AI inference in progress…";
      } else if (report.analysis && isFiniteNumber(report.analysis.breaches)) {
        snippet = `Reported breaches: ${formatNumber(report.analysis.breaches, 0)}`;
      }

      if (snippet) {
        btn.appendChild(el("p", "history-snippet", snippet));
      }

      frag.appendChild(btn);
    }

    dom.historyList.replaceChildren(frag);
  }

  /* ========================================================================
     Report Export & Clipboard Utilities
     ======================================================================== */

  function buildMarkdownReport(report) {
    const scenarioObj = getScenarioById(report.scenario);
    const unit = scenarioObj ? scenarioObj.unit : "";
    const status = normalizeStatus(report.status);
    const lines = [];

    lines.push("# SentinelOps AI — Simulated Incident Investigation Report");
    lines.push("");
    lines.push("> **Notice:** All events and telemetry signals in this report are controlled simulations. Remediation actions are advisory only; no external actions were executed.");
    lines.push("");
    lines.push("## Metadata");
    lines.push(`- **Investigation ID:** \`${report.id || "—"}\``);
    lines.push(`- **Status:** ${status.toUpperCase()}`);
    lines.push(`- **Scenario:** ${scenarioObj ? `${scenarioObj.title} (\`${report.scenario}\`)` : `\`${report.scenario || "—"}\``}`);
    if (scenarioObj && isNonEmptyString(scenarioObj.service)) {
      lines.push(`- **Service:** \`${scenarioObj.service}\``);
    }
    if (scenarioObj && isNonEmptyString(scenarioObj.severity)) {
      lines.push(`- **Severity:** ${scenarioObj.severity}`);
    }
    lines.push(`- **Created (UTC):** ${formatUtcTimestamp(report.created)}`);
    lines.push(`- **Inference Model:** ${isNonEmptyString(report.model) ? `\`${report.model}\`` : "Not reported"}`);
    lines.push("");

    if (isNonEmptyString(report.error)) {
      lines.push("## Error");
      lines.push(`> ${report.error}`);
      lines.push("");
    }

    lines.push("## Reported Telemetry Analysis");
    if (report.analysis && typeof report.analysis === "object") {
      const peak = isFiniteNumber(report.analysis.peak) ? formatMetricValue(report.analysis.peak, unit) : "Not reported";
      const mean = isFiniteNumber(report.analysis.mean) ? formatMetricValue(report.analysis.mean, unit) : "Not reported";
      const breaches = isFiniteNumber(report.analysis.breaches) ? formatNumber(report.analysis.breaches, 0) : "Not reported";
      lines.push(`- **Peak:** ${peak}`);
      lines.push(`- **Mean:** ${mean}`);
      lines.push(`- **Threshold Breaches:** ${breaches}`);
    } else {
      lines.push("_Analysis metrics not reported._");
    }
    lines.push("");

    lines.push("## AI Root-Cause Conclusion");
    lines.push(isNonEmptyString(report.conclusion) ? report.conclusion.trim() : "_No conclusion reported._");
    lines.push("");

    lines.push("## Advisory Remediation Actions (No External Actions Executed)");
    const actions = Array.isArray(report.actions) ? report.actions.filter((a) => isNonEmptyString(a)) : [];
    if (actions.length > 0) {
      actions.forEach((a, i) => lines.push(`${i + 1}. ${a.trim()}`));
    } else {
      lines.push("_No remediation actions reported._");
    }
    lines.push("");

    lines.push("## Investigation Timeline");
    const steps = Array.isArray(report.steps) ? report.steps : [];
    if (steps.length > 0) {
      steps.forEach((s, i) => {
        const at = isNonEmptyString(s.at) ? formatUtcTimestamp(s.at) : "—";
        const label = isNonEmptyString(s.label) ? s.label : `Step ${i + 1}`;
        const detail = isNonEmptyString(s.detail) ? ` — ${s.detail}` : "";
        lines.push(`${i + 1}. **[${at}] ${label}**${detail}`);
      });
    } else {
      lines.push("_No timeline steps reported._");
    }
    lines.push("");

    lines.push("## Collected Evidence");
    const evidence = Array.isArray(report.evidence) ? report.evidence : [];
    if (evidence.length > 0) {
      evidence.forEach((e, i) => {
        const id = isNonEmptyString(e.id) ? e.id : `EV-${i + 1}`;
        const src = isNonEmptyString(e.source) ? ` (${e.source})` : "";
        lines.push(`- **\`${id}\`${src}:** ${e.text || ""}`);
      });
    } else {
      lines.push("_No evidence items reported._");
    }
    lines.push("");

    lines.push("## Runbook & Knowledge Citations");
    const citations = Array.isArray(report.citations) ? report.citations : [];
    if (citations.length > 0) {
      citations.forEach((c, i) => {
        const id = isNonEmptyString(c.id) ? c.id : `CIT-${i + 1}`;
        const title = isNonEmptyString(c.title) ? c.title : "Untitled";
        const score = isFiniteNumber(c.score) ? ` [score: ${formatNumber(c.score, 3)}]` : "";
        lines.push(`- **\`${id}\` ${title}**${score}: ${c.text || ""}`);
      });
    } else {
      lines.push("_No citations reported._");
    }

    return lines.join("\n") + "\n";
  }

  function triggerDownload(filename, content, mimeType) {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function copyToClipboard(text, successMessage) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      showToast(successMessage);
    } catch (_err) {
      showToast("Clipboard copy was blocked by browser permissions.", "error");
    }
  }

  /* ========================================================================
     Event Binding & Initialization
     ======================================================================== */

  function bindEvents() {
    dom.btnRefreshStatus.addEventListener("click", () => fetchStatus(true));
    dom.btnRefreshHistory.addEventListener("click", () => fetchInvestigations(true));

    dom.btnRun.addEventListener("click", launchInvestigation);
    dom.btnStandbyRun.addEventListener("click", launchInvestigation);

    dom.btnResumePoll.addEventListener("click", () => {
      if (!state.activeInvestigationId) return;
      state.activePollFailures = 0;
      state.activeReportPollError = null;
      renderReportPollBanner();
      fetchActiveInvestigationDetail(state.activeInvestigationId, false);
    });

    dom.btnCopyId.addEventListener("click", () => {
      if (state.activeReport && isNonEmptyString(state.activeReport.id)) {
        copyToClipboard(state.activeReport.id, "Investigation ID copied");
      }
    });

    dom.btnExportJson.addEventListener("click", () => {
      if (!state.activeReport) return;
      const safeId = sanitizeFilename(state.activeReport.id || "report");
      triggerDownload(
        `sentinelops-report-${safeId}.json`,
        JSON.stringify(state.activeReport, null, 2) + "\n",
        "application/json;charset=utf-8"
      );
      showToast("Exported report JSON");
    });

    dom.btnExportMd.addEventListener("click", () => {
      if (!state.activeReport) return;
      const safeId = sanitizeFilename(state.activeReport.id || "report");
      triggerDownload(
        `sentinelops-report-${safeId}.md`,
        buildMarkdownReport(state.activeReport),
        "text/markdown;charset=utf-8"
      );
      showToast("Exported report Markdown");
    });

    dom.btnCopySummary.addEventListener("click", () => {
      if (!state.activeReport) return;
      copyToClipboard(buildMarkdownReport(state.activeReport), "Report brief copied");
    });

    dom.filterHistoryAll.addEventListener("click", () => {
      if (state.historyFilter !== "all") {
        state.historyFilter = "all";
        renderHistorySidebar(true);
      }
    });

    dom.filterHistoryScenario.addEventListener("click", () => {
      if (state.historyFilter !== "scenario") {
        state.historyFilter = "scenario";
        renderHistorySidebar(true);
      }
    });

    dom.toggleThresholdZone.addEventListener("change", () => {
      state.chartPrefs.showThresholdZone = dom.toggleThresholdZone.checked;
      renderTelemetryChart();
    });

    dom.toggleMeanOverlay.addEventListener("change", () => {
      state.chartPrefs.showMeanOverlay = dom.toggleMeanOverlay.checked;
      updateChartMeanOverlay();
    });

    // Interactive chart pointer, touch, and keyboard scrubbing
    dom.chartStage.addEventListener("pointermove", (e) => {
      handleChartPointer(e.clientX);
    });

    dom.chartStage.addEventListener("pointerdown", (e) => {
      handleChartPointer(e.clientX);
    });

    dom.chartStage.addEventListener("pointerleave", () => {
      state.chartHoverIndex = null;
      hideChartTooltip();
      const scenario = getSelectedScenario();
      const count = getSanitizedSeries(scenario).length;
      if (count > 0) {
        dom.pointReadout.textContent = `Showing ${count} simulated samples · Hover or focus and press ←/→ to inspect values.`;
      }
    });

    dom.chartStage.addEventListener("keydown", (e) => {
      if (!chartRenderState || chartRenderState.coords.length === 0) return;
      const maxIdx = chartRenderState.coords.length - 1;
      let nextIdx = state.chartHoverIndex;

      if (e.key === "ArrowRight") {
        nextIdx = nextIdx === null ? 0 : Math.min(maxIdx, nextIdx + 1);
      } else if (e.key === "ArrowLeft") {
        nextIdx = nextIdx === null ? maxIdx : Math.max(0, nextIdx - 1);
      } else if (e.key === "Home") {
        nextIdx = 0;
      } else if (e.key === "End") {
        nextIdx = maxIdx;
      } else if (e.key === "Escape") {
        state.chartHoverIndex = null;
        hideChartTooltip();
        return;
      } else {
        return;
      }

      e.preventDefault();
      highlightChartPoint(nextIdx);
    });

    dom.chartStage.addEventListener("blur", () => {
      state.chartHoverIndex = null;
      hideChartTooltip();
    });

    if (typeof ResizeObserver === "function") {
      let resizeRaf = null;
      chartResizeObserver = new ResizeObserver(() => {
        if (resizeRaf !== null) window.cancelAnimationFrame(resizeRaf);
        resizeRaf = window.requestAnimationFrame(() => {
          resizeRaf = null;
          renderTelemetryChart();
        });
      });
      chartResizeObserver.observe(dom.chartStage);
    } else {
      window.addEventListener("resize", () => renderTelemetryChart());
    }

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        stopActivePoll();
        if (timers.historyPoll !== null) {
          window.clearTimeout(timers.historyPoll);
          timers.historyPoll = null;
        }
        if (timers.statusPoll !== null) {
          window.clearTimeout(timers.statusPoll);
          timers.statusPoll = null;
        }
      } else {
        if (state.activeInvestigationId && state.activeReport && normalizeStatus(state.activeReport.status) === "running") {
          fetchActiveInvestigationDetail(state.activeInvestigationId, true);
        }
        if (state.investigations.some((r) => normalizeStatus(r.status) === "running")) {
          fetchInvestigations(false);
        }
        if (!state.status || !state.status.ready || state.statusError) {
          fetchStatus(false);
        }
      }
    });
  }

  async function init() {
    bindEvents();

    await Promise.allSettled([fetchStatus(false), fetchScenarios(), fetchInvestigations(false)]);

    // Resume newest running investigation automatically, or display newest investigation if present
    const runningReport = state.investigations.find((r) => normalizeStatus(r.status) === "running");
    if (runningReport) {
      selectInvestigation(runningReport.id, true);
    } else if (state.selectedScenarioId) {
      const latestForSelected = state.investigations.find((r) => r.scenario === state.selectedScenarioId);
      if (latestForSelected) {
        selectInvestigation(latestForSelected.id, false);
      } else if (state.investigations.length > 0) {
        selectInvestigation(state.investigations[0].id, true);
      } else {
        renderInvestigationWorkspace();
      }
    } else if (state.investigations.length > 0) {
      selectInvestigation(state.investigations[0].id, true);
    } else {
      renderInvestigationWorkspace();
    }
  }

  init();
})();

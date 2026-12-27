import { ApiError, createApiClient } from "./modules/api-client.js";
import { createChatUI } from "./modules/chat.js";
import { createAutomationUI } from "./modules/automation.js";
import { createLiveShieldUI } from "./modules/liveshield.js";

"use strict";

(() => {
  const API_URL = String(window.DEEPGUARD_API_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
  const API = Object.freeze({
    login: `${API_URL}/auth/login`,
    register: `${API_URL}/auth/register`,
    logout: `${API_URL}/auth/logout`,
    cases: `${API_URL}/api/cases`,
    reports: `${API_URL}/api/reports`,
    calibration: `${API_URL}/api/calibration/status`,
    image: `${API_URL}/api/analysis/upload`,
    video: `${API_URL}/api/video/upload`,
    audio: `${API_URL}/api/audio/upload`,
    url: `${API_URL}/api/url/analyze`,
    apk: `${API_URL}/api/apk/upload`,
    text: `${API_URL}/api/text/analyze`,
    provenance: `${API_URL}/api/provenance/analyze`,
    fusion: `${API_URL}/api/fusion/analyze`,
    forensic: `${API_URL}/api/forensics`,
  });
  const STORAGE = Object.freeze({
    token: "deepguard_token",
    analyst: "deepguard_analyst",
    activeCase: "deepguard_active_case",
  });
  const CASE_FUSION_URL = (caseId) =>
    `${API_URL}/api/fusion/case/${encodeURIComponent(caseId)}`;
  const requestedWorkspace = () =>
    new URLSearchParams(window.location.search).get("panel") === "liveShieldPanel" ? "liveShieldPanel" : "chatPanel";

  const MODES = Object.freeze({
    IMAGE: {
      title: "Image deepfake analysis",
      short: "Image",
      endpoint: API.image,
      accept: ".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp",
      extensions: ["jpg", "jpeg", "png", "webp"],
      maxBytes: 20 * 1024 * 1024,
      help: "JPEG, PNG or WebP · maximum 20 MB",
      loading: "ANALYZING IMAGE…",
    },
    VIDEO: {
      title: "Video deepfake analysis",
      short: "Video",
      endpoint: API.video,
      accept: ".mp4,.avi,.mov,.mkv,.webm,video/*",
      extensions: ["mp4", "avi", "mov", "mkv", "webm"],
      maxBytes: 200 * 1024 * 1024,
      help: "MP4, AVI, MOV, MKV or WebM · maximum 200 MB",
      loading: "RUNNING TEMPORAL FORENSICS…",
    },
    AUDIO: {
      title: "Audio / synthetic speech analysis",
      short: "Audio",
      endpoint: API.audio,
      accept: ".wav,.mp3,.m4a,.flac,.ogg,audio/*",
      extensions: ["wav", "mp3", "m4a", "flac", "ogg"],
      maxBytes: 100 * 1024 * 1024,
      help: "WAV, MP3, M4A, FLAC or OGG · maximum 100 MB",
      loading: "ANALYZING SYNTHETIC SPEECH…",
    },
    URL: {
      title: "URL scam and phishing analysis",
      short: "URL",
      endpoint: API.url,
      help: "Analyze URL structure and lexical indicators returned by the backend.",
      loading: "ANALYZING URL RISK…",
    },
    APK: {
      title: "APK static forensics",
      short: "APK",
      endpoint: API.apk,
      accept: ".apk,application/vnd.android.package-archive",
      extensions: ["apk"],
      maxBytes: 300 * 1024 * 1024,
      help: "Android APK · maximum 300 MB · uploaded for static analysis only",
      loading: "PERFORMING STATIC APK FORENSICS…",
    },
    TEXT: {
      title: "OCR / screenshot scam analysis",
      short: "OCR / Text",
      endpoint: API.text,
      accept: ".jpg,.jpeg,.png,.webp,.bmp,.tiff,image/*",
      extensions: ["jpg", "jpeg", "png", "webp", "bmp", "tiff"],
      maxBytes: 50 * 1024 * 1024,
      help: "Screenshot: JPEG, PNG, WebP, BMP or TIFF · maximum 50 MB",
      loading: "EXTRACTING OCR EVIDENCE…",
    },
    PROVENANCE: {
      title: "Content provenance and metadata",
      short: "Provenance",
      endpoint: API.provenance,
      accept: ".jpg,.jpeg,.png,.webp,.bmp,.tiff,image/*",
      extensions: ["jpg", "jpeg", "png", "webp", "bmp", "tiff"],
      maxBytes: 50 * 1024 * 1024,
      help: "Image metadata analysis: JPEG, PNG, WebP, BMP or TIFF · maximum 50 MB",
      loading: "ANALYZING CONTENT PROVENANCE…",
    },
  });
  const MODALITY_KEYS = Object.freeze(Object.keys(MODES));

  const state = {
    token: "",
    analyst: null,
    cases: [],
    showArchivedCases: false,
    activeCase: null,
    caseQuery: "",
    analysisMode: "IMAGE",
    selectedFile: null,
    previewURL: "",
    analysisBusy: false,
    authBusy: false,
    casesBusy: false,
    reportsBusy: false,
    caseRequestId: 0,
    reportsRequestId: 0,
    reportsLoadingCaseId: "",
    analysisRequestId: 0,
    fusionRequestId: 0,
    restoring: false,
    initialized: false,
    latestByMode: Object.create(null),
    calibrationStatus: null,
    calibrationStatusBusy: false,
    calibrationStatusRequestId: 0,
    calibrationStatusError: "",
    reports: [],
    forensicEvidence: [],
    custodyEvents: [],
    custodyVerification: null,
    findingReviews: [],
    findingReviewDisagreements: [],
    forensicReport: null,
    forensicReportCaseId: "",
    forensicBusy: false,
    fusionSession: Object.fromEntries(MODALITY_KEYS.map((key) => [key, null])),
    fusionReport: null,
    fusionRequestInProgress: false,
    lastAutoFusionKey: "",
    fusionMessage: "",
  };

  const { apiJSON, downloadProtectedFile } = createApiClient({
    apiUrl: API_URL,
    getToken: () => state.token,
    onUnauthorized: () => invalidateSession(),
  });

  const chatUI = createChatUI({
    apiUrl: API_URL,
    apiJSON,
    getToken: () => state.token,
    getActiveCase: () => state.activeCase,
    getCases: () => state.cases,
    onUnauthorized: () => invalidateSession(),
    onOpenWorkspace: (panelId) => switchWorkspace(panelId),
    onCaseChange: (caseId) => {
      if (caseId) void selectActiveCase(caseId);
      else clearActiveCaseSelection();
    },
  });

  const automationUI = createAutomationUI({
    apiUrl: API_URL,
    apiJSON,
    getToken: () => state.token,
    getCases: () => state.cases,
    getActiveCaseId: () => selectedCaseId(),
    onCasesUpdated: async () => {
      await loadCases().catch(() => {});
    },
    onOpenCaseReports: async (caseId) => {
      await loadCases().catch(() => {});
      await selectActiveCase(caseId, { openReports: true });
    },
  });

  const liveShieldUI = createLiveShieldUI({
    apiUrl: API_URL,
    apiJSON,
    getToken: () => state.token,
    getCases: () => state.cases,
    getActiveCaseId: () => selectedCaseId(),
    onUnauthorized: () => invalidateSession(),
  });
  window.DeepGuardLiveShield = Object.freeze({
    attachMediaStream: (stream) => liveShieldUI.attachMediaStream(stream),
    stop: () => liveShieldUI.stop(),
  });

  const reportLoads = new Map();
  const protectedArtifactURLs = new Map();
  const protectedArtifactLoads = new Map();
  let artifactSessionToken = "";
  let artifactCacheGeneration = 0;

  const byId = (id) => document.getElementById(id);

  // Safe DOM helpers: backend and uploaded content is always inserted as text.
  function element(tag, className = "", text = undefined) {
    const result = document.createElement(tag);
    if (className) result.className = className;
    if (text !== undefined && text !== null) result.textContent = String(text);
    return result;
  }

  function actionButton(label, className = "button button-quiet", onClick = null) {
    const button = element("button", className, label);
    button.type = "button";
    if (onClick) button.addEventListener("click", onClick);
    return button;
  }

  function showMessage(target, message, tone = "error") {
    if (!target) return;
    target.textContent = message || "";
    target.dataset.tone = tone;
    target.hidden = !message;
  }

  function readStorage(key) {
    try {
      return window.localStorage.getItem(key) || "";
    } catch {
      return "";
    }
  }

  function writeStorage(key, value) {
    try {
      window.localStorage.setItem(key, value);
      return true;
    } catch {
      return false;
    }
  }

  function removeStorage(key) {
    try {
      window.localStorage.removeItem(key);
    } catch {
      // The active page can continue with its in-memory state.
    }
  }

  function readStoredAnalyst() {
    try {
      const value = JSON.parse(readStorage(STORAGE.analyst));
      if (!value || typeof value !== "object" || Array.isArray(value)) return null;
      return {
        id: typeof value.id === "string" ? value.id : "",
        username: typeof value.username === "string" ? value.username : "",
        email: typeof value.email === "string" ? value.email : "",
        role: typeof value.role === "string" ? value.role : "",
      };
    } catch {
      return null;
    }
  }

  function setAuthView(name) {
    for (const id of ["checkingView", "loginView", "casesView"]) {
      const view = byId(id);
      if (view) view.hidden = id !== name;
    }
    const account = byId("accountArea");
    if (account) account.hidden = name !== "casesView";
  }

  function renderAccount() {
    const name = byId("accountName");
    const role = byId("accountRole");
    if (name) name.textContent = safeText(state.analyst?.username || state.analyst?.email, "Authenticated examiner");
    if (role) role.textContent = safeText(state.analyst?.role, "SESSION VERIFIED").toUpperCase();
  }

  function clearSession() {
    void liveShieldUI.stop({ silent: true });
    chatUI.reset();
    automationUI.stopLiveUpdates();
    state.caseRequestId += 1;
    state.reportsRequestId += 1;
    state.analysisRequestId += 1;
    state.fusionRequestId += 1;
    state.calibrationStatusRequestId += 1;
    state.token = "";
    reportLoads.clear();
    clearProtectedArtifactCache();
    state.analyst = null;
    state.cases = [];
    state.showArchivedCases = false;
    state.activeCase = null;
    state.casesBusy = false;
    state.reportsBusy = false;
    state.reportsLoadingCaseId = "";
    state.analysisBusy = false;
    state.fusionRequestInProgress = false;
    state.reports = [];
    state.forensicEvidence = [];
    state.custodyEvents = [];
    state.custodyVerification = null;
    state.findingReviews = [];
    state.findingReviewDisagreements = [];
    state.forensicReport = null;
    state.forensicReportCaseId = "";
    state.forensicBusy = false;
    state.latestByMode = Object.create(null);
    state.calibrationStatus = null;
    state.calibrationStatusBusy = false;
    state.calibrationStatusError = "";
    state.caseQuery = "";
    state.analysisMode = "IMAGE";
    resetFusionSession(false);
    clearSelectedFile();
    const urlInput = byId("urlAnalysisInput");
    if (urlInput) urlInput.value = "";
    removeStorage(STORAGE.token);
    removeStorage(STORAGE.analyst);
    removeStorage(STORAGE.activeCase);
    const search = byId("caseSearch");
    if (search) search.value = "";
    const archiveToggle = byId("showArchivedCases");
    if (archiveToggle) archiveToggle.checked = false;
    for (const id of ["loginPassword", "registerPassword", "registerUsername", "registerEmail"]) {
      const input = byId(id);
      if (input) input.value = "";
    }
    byId("caseEditor")?.remove();
    byId("caseTableBody")?.replaceChildren();
    byId("caseManagerMount")?.replaceChildren();
    byId("reportsMount")?.replaceChildren();
    byId("analysisResultMount")?.replaceChildren();
    byId("calibrationStatusMount")?.replaceChildren();
    const count = byId("caseCountValue");
    if (count) count.textContent = "0";
    const table = byId("caseTableWrap");
    if (table) table.hidden = true;
    const empty = byId("caseEmptyState");
    if (empty) empty.hidden = false;
    setCasesMessage("");
    showMessage(byId("analysisMessage"), "");
    showMessage(byId("reportsMessage"), "");
    updateProgress("");
    syncRefreshButtons();
  }

  function invalidateSession() {
    clearSession();
    setAuthView("loginView");
    showMessage(byId("loginMessage"), "Your analyst session expired. Sign in again to continue.", "error");
  }

  function safeText(value, fallback = "—") {
    if (value === null || value === undefined) return fallback;
    if (!["string", "number", "boolean"].includes(typeof value)) return fallback;
    const text = String(value).trim();
    return text || fallback;
  }

  function asRecord(value) {
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  }

  function getPath(source, path) {
    let value = source;
    for (const key of path.split(".")) {
      if (!value || typeof value !== "object") return undefined;
      value = value[key];
    }
    return value;
  }

  function firstValue(source, paths) {
    for (const path of paths) {
      const value = getPath(source, path);
      if (value !== undefined && value !== null && value !== "") return value;
    }
    return undefined;
  }

  function formatValue(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (typeof value === "boolean") return value ? "True" : "False";
    if (typeof value === "number") return Number.isFinite(value) ? String(value) : "—";
    if (typeof value === "string") return value;
    return "—";
  }

  function formatProbability(value) {
    if (typeof value !== "number" || !Number.isFinite(value)) return "—";
    const percent = value >= 0 && value <= 1 ? value * 100 : value;
    return `${percent.toFixed(1)}%`;
  }

  function formatScore(value) {
    if (typeof value !== "number" || !Number.isFinite(value)) return "—";
    return `${value.toFixed(2)} / 100`;
  }

  function formatDate(value) {
    if (typeof value !== "string" || !value) return "—";
    const date = new Date(value);
    return Number.isNaN(date.getTime())
      ? "—"
      : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes)) return "—";
    const units = ["B", "KB", "MB", "GB"];
    let size = bytes;
    let unit = 0;
    while (size >= 1024 && unit < units.length - 1) {
      size /= 1024;
      unit += 1;
    }
    return `${size.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
  }

  // Backend media paths must resolve against FastAPI, never the frontend origin.
  function resolveBackendURL(value) {
    if (typeof value !== "string" || !value.trim()) return null;
    const path = value.trim().replace(/\\/g, "/");
    if (/^https?:\/\//i.test(path)) {
      try {
        const url = new URL(path);
        const apiOrigin = new URL(API_URL).origin;
        return ["http:", "https:"].includes(url.protocol) && url.origin === apiOrigin ? url.href : null;
      } catch {
        return null;
      }
    }
    const storageIndex = path.toLowerCase().indexOf("/storage/");
    if (storageIndex >= 0) return `${API_URL}${path.slice(storageIndex)}`;
    if (path.toLowerCase().startsWith("storage/")) return `${API_URL}/${path}`;
    if (path.startsWith("/storage/")) return `${API_URL}${path}`;
    return null;
  }

  async function loadProtectedArtifact(resource, image, figure) {
    if (artifactSessionToken !== state.token) {
      clearProtectedArtifactCache();
      artifactSessionToken = state.token;
    }
    const requestToken = state.token;
    const generation = artifactCacheGeneration;
    const cachedURL = protectedArtifactURLs.get(resource);
    if (cachedURL) {
      image.src = cachedURL;
      return;
    }

    let request = protectedArtifactLoads.get(resource);
    if (!request) {
      const headers = new Headers({ Accept: "image/*" });
      if (requestToken) headers.set("Authorization", `Bearer ${requestToken}`);
      request = (async () => {
        const response = await fetch(resource, { headers, credentials: "omit" });
        if (!response.ok) {
          const error = new Error("Artifact access failed.");
          error.status = response.status;
          throw error;
        }
        const objectURL = URL.createObjectURL(await response.blob());
        if (generation !== artifactCacheGeneration || requestToken !== state.token) {
          URL.revokeObjectURL(objectURL);
          throw new Error("The analyst session changed while loading this artifact.");
        }
        protectedArtifactURLs.set(resource, objectURL);
        return objectURL;
      })();
      protectedArtifactLoads.set(resource, request);
    }

    try {
      const objectURL = await request;
      if (image.isConnected && generation === artifactCacheGeneration) image.src = objectURL;
    } catch (error) {
      if ((error.status === 401 || error.status === 403) && requestToken === state.token) invalidateSession();
      if (figure.isConnected) {
        figure.replaceChildren(element("figcaption", "", "Protected visualization could not be loaded for this case."));
      }
    } finally {
      if (protectedArtifactLoads.get(resource) === request) protectedArtifactLoads.delete(resource);
    }
  }

  function clearProtectedArtifactCache() {
    artifactCacheGeneration += 1;
    for (const objectURL of protectedArtifactURLs.values()) URL.revokeObjectURL(objectURL);
    protectedArtifactURLs.clear();
    protectedArtifactLoads.clear();
    artifactSessionToken = "";
  }

  function getCaseArray(payload) {
    const cases = Array.isArray(payload) ? payload : payload?.cases;
    if (!Array.isArray(cases)) throw new ApiError("The case endpoint returned an unexpected response.", 200);
    if (cases.some((item) => !item || typeof item !== "object" || Array.isArray(item) || typeof item.id !== "string" || !item.id)) {
      throw new ApiError("The case endpoint returned a malformed case record.", 200);
    }
    return cases;
  }

  function selectedCaseId() {
    return state.activeCase && typeof state.activeCase.id === "string" ? state.activeCase.id : "";
  }

  function canManageCase(caseRecord) {
    return Boolean(caseRecord && (caseRecord.owner_id === state.analyst?.id || state.analyst?.role === "admin"));
  }

  function canReviewFindings(caseRecord) {
    return Boolean(caseRecord && ["owner", "admin", "analyst"].includes(caseRecord.current_permission));
  }

  function updateActiveCaseOptions() {
    const select = byId("analysisCaseSelect");
    if (!select) return;
    const previous = selectedCaseId();
    select.replaceChildren();
    const empty = element("option", "", "Select an investigation case");
    empty.value = "";
    select.append(empty);
    for (const item of state.cases.filter((record) => !record.archived_at)) {
      const option = element("option", "", `${safeText(item.case_number)} · ${safeText(item.title)}`);
      option.value = safeText(item.id, "");
      select.append(option);
    }
    select.value = state.cases.some((item) => item.id === previous && !item.archived_at) ? previous : "";
    updateAnalyzeButton();
  }

  function renderCases() {
    const body = byId("caseTableBody");
    const table = byId("caseTableWrap");
    const empty = byId("caseEmptyState");
    const total = byId("caseCountValue");
    if (!body || !table || !empty || !total) return;
    body.replaceChildren();
    total.textContent = String(state.cases.length);
    const countLabel = byId("caseCountLabel");
    if (countLabel) countLabel.textContent = state.showArchivedCases ? "CASES INCLUDING ARCHIVED" : "CASES IN REGISTER";

    const query = state.caseQuery.trim().toLocaleLowerCase();
    const filtered = state.cases.filter((item) =>
      [item.case_number, item.title, item.archived_at ? "ARCHIVED" : item.status, item.priority]
        .some((value) => typeof value === "string" && value.toLocaleLowerCase().includes(query)),
    );

    if (!filtered.length) {
      table.hidden = true;
      empty.hidden = false;
      const heading = byId("emptyTitle");
      const description = byId("emptyDescription");
      if (heading) heading.textContent = query ? "No matching cases" : (state.showArchivedCases ? "No cases in this view" : "No cases in the register");
      if (description) description.textContent = query
        ? "Try a different case number, title, status or priority."
        : (state.showArchivedCases ? "No accessible cases were returned, including archived cases." : "Create an investigation case to begin organizing evidence.");
      updateActiveCaseOptions();
      renderCaseSummary();
      return;
    }

    table.hidden = false;
    empty.hidden = true;
    const fragment = document.createDocumentFragment();
    for (const item of filtered) {
      const row = element("tr", item.id === selectedCaseId() ? "is-active-case" : "");
      row.append(
        cell(safeText(item.case_number), "case-number"),
        cell(safeText(item.title), "case-title"),
        cellPill(item.archived_at ? "ARCHIVED" : safeText(item.status), "status"),
        cellPill(safeText(item.priority), "priority"),
        cell(item.analysis_count ?? "—", "analysis-count"),
        cell(formatDate(item.created_at), "created-date"),
      );
      const actionCell = element("td", "case-actions-cell");
      if (item.archived_at) {
        if (canManageCase(item)) {
          actionCell.append(actionButton("Restore", "button button-quiet button-small", (event) => restoreCase(item, event.currentTarget)));
        } else {
          actionCell.append(element("small", "muted-text", "Archived"));
        }
      } else {
        const setActive = actionButton(
          item.id === selectedCaseId() ? "Active" : "Set active",
          item.id === selectedCaseId() ? "button button-primary button-small" : "button button-quiet button-small",
          () => selectActiveCase(item.id),
        );
        setActive.disabled = item.id === selectedCaseId();
        actionCell.append(setActive);
        if (canManageCase(item)) {
          actionCell.append(actionButton("Edit", "button button-quiet button-small", () => showCaseEditor(item)));
          actionCell.append(actionButton("Archive", "button button-danger button-small", (event) => archiveCase(item, event.currentTarget)));
        }
      }
      row.append(actionCell);
      fragment.append(row);
    }
    body.append(fragment);
    updateActiveCaseOptions();
    renderCaseSummary();
  }

  function cell(value, className = "") {
    const td = element("td", className, safeText(value));
    return td;
  }

  function cellPill(value, category) {
    const td = element("td");
    const pill = element("span", `pill ${safeClass(value)}`, value);
    pill.setAttribute("aria-label", `${category}: ${value}`);
    td.append(pill);
    return td;
  }

  function safeClass(value) {
    const slug = String(value).toLocaleLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    const allowed = ["open", "closed", "in-progress", "completed", "archived", "low", "medium", "moderate", "high", "critical"];
    return allowed.includes(slug) ? `pill-${slug}` : "";
  }

  function renderCaseSummary() {
    const mount = byId("caseManagerMount");
    if (!mount) return;
    const editor = byId("caseEditor");
    mount.replaceChildren();
    const current = state.activeCase;
    const bar = element("div", "active-case-bar");
    const info = element("div", "active-case-copy");
    info.append(
      element("span", "eyebrow", "ACTIVE INVESTIGATION"),
      element("strong", "", current ? `${safeText(current.case_number)} · ${safeText(current.title)}` : "No active case selected"),
      element("small", "", current
        ? `${safeText(current.status)} · ${safeText(current.priority)} · ${safeText(current.analysis_count, "0")} analyses`
        : "Select a case before submitting forensic analysis."),
    );
    bar.append(info);
    if (current) {
      if (canManageCase(current)) {
        bar.append(actionButton("Edit case", "button button-quiet button-small", () => showCaseEditor(current)));
        bar.append(actionButton("Manage team", "button button-quiet button-small", () => { void showCaseTeamManager(current); }));
        bar.append(actionButton("Archive case", "button button-danger button-small", (event) => archiveCase(current, event.currentTarget)));
      }
    }
    mount.append(bar);
    if (editor) mount.append(editor);
  }

  async function showCaseTeamManager(caseRecord) {
    if (!caseRecord?.id) return;
    const mount = byId("caseManagerMount");
    if (!mount) return;
    byId("caseTeamPanel")?.remove();
    const panel = element("section", "case-team-panel");
    panel.id = "caseTeamPanel";
    panel.append(
      element("span", "eyebrow", "CASE ACCESS"),
      element("h3", "", "Team members"),
      element("p", "muted-text", "Reviewers can view this case. Analysts can add evidence and create analyses. Case ownership stays with the case owner."),
    );
    const form = element("form", "case-team-form");
    const email = element("input", "text-input");
    email.id = "caseTeamEmail";
    email.name = "email";
    email.type = "email";
    email.required = true;
    email.autocomplete = "email";
    const emailLabel = element("label", "field-label", "Existing examiner account email");
    emailLabel.htmlFor = email.id;
    const permission = element("select", "text-input");
    permission.id = "caseTeamPermission";
    for (const [value, label] of [["reviewer", "Reviewer · read only"], ["analyst", "Analyst · can contribute"]]) {
      const option = element("option", "", label);
      option.value = value;
      permission.append(option);
    }
    const permissionLabel = element("label", "field-label", "Permission");
    permissionLabel.htmlFor = permission.id;
    const submit = element("button", "button button-primary", "Add or update member");
    submit.type = "submit";
    const message = element("p", "message");
    message.id = "caseTeamMessage";
    message.setAttribute("role", "status");
    message.hidden = true;
    const members = element("ul", "case-team-list");
    members.id = "caseTeamMembers";
    form.append(emailLabel, email, permissionLabel, permission, submit, message);
    panel.append(form, members);
    mount.append(panel);

    async function refreshMembers() {
      const response = await apiJSON(`${API.cases}/${encodeURIComponent(caseRecord.id)}/members`);
      members.replaceChildren();
      const rows = Array.isArray(response?.members) ? response.members : [];
      if (!rows.length) {
        members.append(element("li", "case-team-empty", "No additional members have access to this case."));
        return;
      }
      for (const member of rows) {
        const item = element("li", "case-team-member");
        const identity = element("div", "case-team-identity");
        identity.append(
          element("strong", "", safeText(member.username)),
          element("span", "", safeText(member.email)),
          element("small", "", member.permission === "analyst" ? "ANALYST · CAN CONTRIBUTE" : "REVIEWER · READ ONLY"),
        );
        const remove = actionButton("Remove", "button button-quiet button-small", async () => {
          remove.disabled = true;
          try {
            await apiJSON(`${API.cases}/${encodeURIComponent(caseRecord.id)}/members/${encodeURIComponent(member.user_id)}`, { method: "DELETE" });
            showMessage(message, "Member access removed.", "success");
            await refreshMembers();
          } catch (error) {
            showMessage(message, error.message || "Could not remove this member.", "error");
            remove.disabled = false;
          }
        });
        item.append(identity, remove);
        members.append(item);
      }
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (submit.disabled) return;
      submit.disabled = true;
      showMessage(message, "Saving case access…", "success");
      try {
        await apiJSON(`${API.cases}/${encodeURIComponent(caseRecord.id)}/members`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email: email.value.trim(), permission: permission.value }),
        });
        email.value = "";
        showMessage(message, "Case access saved.", "success");
        await refreshMembers();
      } catch (error) {
        showMessage(message, error.message || "Could not update case access.", "error");
      } finally {
        submit.disabled = false;
      }
    });
    try {
      await refreshMembers();
    } catch (error) {
      showMessage(message, error.message || "Could not load case team members.", "error");
    }
  }

  function setCasesMessage(message, tone = "error") {
    showMessage(byId("caseListMessage"), message, tone);
  }

  function syncRefreshButtons() {
    const casesButton = byId("refreshCasesButton");
    if (casesButton) {
      casesButton.disabled = state.casesBusy;
      const label = casesButton.querySelector("span:last-child");
      if (label) label.textContent = state.casesBusy ? "Loading…" : "Refresh";
    }
    const archiveToggle = byId("showArchivedCases");
    if (archiveToggle) archiveToggle.disabled = state.casesBusy;
    const reportsButton = byId("refreshReportsButton");
    if (reportsButton) {
      reportsButton.disabled = state.reportsBusy;
      reportsButton.textContent = state.reportsBusy ? "Loading…" : "Refresh history";
    }
    const clearHistoryButton = byId("clearCaseHistoryButton");
    if (clearHistoryButton) {
      const hasLinkedOutputs = state.forensicEvidence.some((item) => item?.analysis_id || item?.forensic_result);
      clearHistoryButton.disabled = state.reportsBusy || (!state.reports.length && !hasLinkedOutputs);
    }
  }

  async function loadCases({ quiet = false } = {}) {
    if (state.casesBusy || !state.token) return;
    state.casesBusy = true;
    const requestId = ++state.caseRequestId;
    syncRefreshButtons();
    if (!quiet) setCasesMessage("Loading investigation cases…", "success");
    try {
      const endpoint = state.showArchivedCases ? `${API.cases}?include_archived=true` : API.cases;
      const payload = await apiJSON(endpoint);
      if (requestId !== state.caseRequestId) return;
      state.cases = getCaseArray(payload);
      const storedId = readStorage(STORAGE.activeCase);
      const existingId = selectedCaseId() || storedId;
      const match = state.cases.find((item) => item.id === existingId && !item.archived_at);
      state.activeCase = match || null;
      if (match) writeStorage(STORAGE.activeCase, match.id);
      else {
        removeStorage(STORAGE.activeCase);
        state.reports = [];
        state.findingReviews = [];
        state.findingReviewDisagreements = [];
        state.latestByMode = Object.create(null);
        clearSelectedFile();
        const urlInput = byId("urlAnalysisInput");
        if (urlInput) urlInput.value = "";
        byId("analysisResultMount")?.replaceChildren();
      }
      renderCases();
      chatUI.refreshContext();
      setCasesMessage("");
      if (state.activeCase) {
        void loadCaseDetails(state.activeCase.id, { refreshReports: true, quiet: true });
      } else {
        resetFusionSession(true);
        renderReports();
      }
    } catch (error) {
      if (!quiet) setCasesMessage(error.message || "Could not load cases.", "error");
      throw error;
    } finally {
      if (requestId === state.caseRequestId) {
        state.casesBusy = false;
        syncRefreshButtons();
      }
    }
  }

  async function archiveCase(caseRecord, button = null) {
    if (!canManageCase(caseRecord) || state.casesBusy || button?.disabled) return;
    const confirmed = window.confirm(
      `Archive ${caseRecord.case_number} from the active register? The case can be restored later. Its evidence, reports, and custody history will remain preserved.`,
    );
    if (!confirmed || button?.disabled) return;
    if (button) button.disabled = true;
    try {
      await apiJSON(`${API.cases}/${encodeURIComponent(caseRecord.id)}`, { method: "DELETE" });
      if (selectedCaseId() === caseRecord.id) {
        state.activeCase = null;
        removeStorage(STORAGE.activeCase);
        state.reports = [];
        state.forensicEvidence = [];
        state.custodyEvents = [];
        state.custodyVerification = null;
        state.findingReviews = [];
        state.findingReviewDisagreements = [];
        state.latestByMode = Object.create(null);
        clearSelectedFile();
        byId("analysisResultMount")?.replaceChildren();
        resetFusionSession(false);
      }
      await loadCases({ quiet: true });
      setCasesMessage(`Case ${caseRecord.case_number} archived. You can restore it from the archived cases view.`, "success");
    } catch (error) {
      setCasesMessage(error.message || "Could not archive this case.", "error");
      if (button) button.disabled = false;
    }
  }

  async function restoreCase(caseRecord, button = null) {
    if (!canManageCase(caseRecord) || state.casesBusy || button?.disabled) return;
    if (button) button.disabled = true;
    try {
      await apiJSON(`${API.cases}/${encodeURIComponent(caseRecord.id)}/restore`, { method: "POST" });
      await loadCases({ quiet: true });
      setCasesMessage(`Case ${caseRecord.case_number} restored to the active register.`, "success");
    } catch (error) {
      setCasesMessage(error.message || "Could not restore this case.", "error");
      if (button) button.disabled = false;
    }
  }

  async function selectActiveCase(caseId) {
    const selected = state.cases.find((item) => item.id === caseId);
    if (!selected || selected.archived_at) return;
    byId("caseEditor")?.remove();
    state.activeCase = selected;
    writeStorage(STORAGE.activeCase, selected.id);
    state.reports = [];
    state.findingReviews = [];
    state.findingReviewDisagreements = [];
    state.latestByMode = Object.create(null);
    clearSelectedFile();
    const urlInput = byId("urlAnalysisInput");
    if (urlInput) urlInput.value = "";
    showMessage(byId("analysisMessage"), "");
    byId("analysisResultMount")?.replaceChildren();
    resetFusionSession(true);
    renderCases();
    renderReports();
    updateActiveCaseOptions();
    chatUI.refreshContext();
    await loadCaseDetails(selected.id, { refreshReports: true });
    updateAnalyzeButton();
  }

  function clearActiveCaseSelection() {
    state.activeCase = null;
    removeStorage(STORAGE.activeCase);
    state.reports = [];
    state.forensicEvidence = [];
    state.custodyEvents = [];
    state.custodyVerification = null;
    state.findingReviews = [];
    state.findingReviewDisagreements = [];
    state.forensicReport = null;
    state.forensicReportCaseId = "";
    state.latestByMode = Object.create(null);
    clearSelectedFile();
    const urlInput = byId("urlAnalysisInput");
    if (urlInput) urlInput.value = "";
    showMessage(byId("analysisMessage"), "");
    byId("analysisResultMount")?.replaceChildren();
    resetFusionSession(true);
    renderCases();
    renderReports();
    updateActiveCaseOptions();
    chatUI.refreshContext();
  }

  async function loadCaseDetails(caseId, { refreshReports = false, quiet = false } = {}) {
    try {
      const data = await apiJSON(`${API.cases}/${encodeURIComponent(caseId)}`);
      if (selectedCaseId() !== caseId) return;
      if (data?.case && typeof data.case === "object") {
        state.activeCase = data.case;
        state.cases = state.cases.map((item) => item.id === caseId ? data.case : item);
        renderCases();
        chatUI.refreshContext();
      }
      if (refreshReports) await loadReports(caseId, { quiet });
    } catch (error) {
      if (!quiet) setCasesMessage(error.message || "Could not load case details.", "error");
    }
  }

  function makeField(labelText, input, hint = "") {
    const wrap = element("div", "form-field");
    const label = element("label", "field-label", labelText);
    label.htmlFor = input.id;
    wrap.append(label, input);
    if (hint) wrap.append(element("small", "field-hint", hint));
    return wrap;
  }

  function showCaseEditor(caseRecord = null) {
    const mount = byId("caseManagerMount");
    if (!mount) return;
    let editor = byId("caseEditor");
    if (!editor) {
      editor = element("section", "case-editor");
      editor.id = "caseEditor";
      mount.append(editor);
    }
    editor.replaceChildren();
    const editing = Boolean(caseRecord?.id);
    const heading = element("div", "editor-heading");
    heading.append(
      element("div", "eyebrow", editing ? "UPDATE INVESTIGATION" : "NEW INVESTIGATION"),
      element("h3", "", editing ? "Edit case" : "Create case"),
    );
    const close = actionButton("Close", "button button-quiet button-small", () => editor.remove());
    heading.append(close);
    const form = element("form", "case-form");
    const title = element("input");
    title.id = "caseFormTitle";
    title.name = "title";
    title.type = "text";
    title.maxLength = 255;
    title.minLength = 3;
    title.required = true;
    title.value = caseRecord?.title || "";
    const description = element("textarea");
    description.id = "caseFormDescription";
    description.name = "description";
    description.maxLength = 5000;
    description.rows = 3;
    description.value = caseRecord?.description || "";
    const priority = element("select");
    priority.id = "caseFormPriority";
    priority.name = "priority";
    for (const choice of ["LOW", "MEDIUM", "HIGH", "CRITICAL"]) {
      const option = element("option", "", choice);
      option.value = choice;
      priority.append(option);
    }
    priority.value = caseRecord?.priority || "MEDIUM";

    const status = element("input");
    status.id = "caseFormStatus";
    status.name = "status";
    status.type = "text";
    status.maxLength = 30;
    status.value = caseRecord?.status || "OPEN";
    const statusHint = editing ? "The backend accepts a status string." : "New cases are created as OPEN by the backend.";

    form.append(
      makeField("Case title", title, "3–255 characters"),
      makeField("Description", description, "Optional · up to 5,000 characters"),
      makeField("Priority", priority),
    );
    if (editing) form.append(makeField("Status", status, statusHint));
    const message = element("p", "message");
    message.id = "caseEditorMessage";
    message.setAttribute("role", "alert");
    message.hidden = true;
    const actions = element("div", "case-editor-actions");
    const submit = element("button", "button button-primary", editing ? "Save changes" : "Create case");
    submit.type = "submit";
    const cancel = actionButton("Cancel", "button button-quiet", () => editor.remove());
    actions.append(submit, cancel);
    form.append(message, actions);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (submit.disabled) return;
      const cleanTitle = title.value.trim();
      if (cleanTitle.length < 3) {
        showMessage(message, "Case title must contain at least 3 characters.", "error");
        title.focus();
        return;
      }
      submit.disabled = true;
      submit.textContent = editing ? "Saving…" : "Creating…";
      showMessage(message, editing ? "Saving case changes…" : "Creating case…", "success");
      let savedCase = null;
      try {
        const body = {
          title: cleanTitle,
          description: description.value.trim(),
          priority: priority.value,
        };
        const response = editing
          ? await apiJSON(`${API.cases}/${encodeURIComponent(caseRecord.id)}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ ...body, status: status.value.trim() || caseRecord.status }),
            })
          : await apiJSON(API.cases, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ ...body, description: body.description || null }),
            });
        const saved = response?.case;
        if (!saved || typeof saved !== "object") throw new ApiError("The case service did not return the saved case.");
        savedCase = saved;
        editor.remove();
        await loadCases({ quiet: true });
        if (!editing) await selectActiveCase(saved.id);
        setCasesMessage(editing ? "Case updated." : "Case created and set as active.", "success");
      } catch (error) {
        if (savedCase) {
          setCasesMessage(`The case was saved, but the register could not refresh: ${error.message || "Try refreshing the case list."}`, "error");
        } else if (editor.isConnected) {
          showMessage(message, error.message || "Could not save this case.", "error");
        }
      } finally {
        submit.disabled = false;
        submit.textContent = editing ? "Save changes" : "Create case";
      }
    });
    editor.append(heading, form);
    title.focus();
    editor.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function renderCalibrationStatus() {
    const mount = byId("calibrationStatusMount");
    if (!mount) return;
    mount.replaceChildren();
    const section = element("section", "calibration-status-panel");
    const heading = element("div", "calibration-status-heading");
    const headingCopy = element("div");
    headingCopy.append(
      element("span", "eyebrow", "MODEL CALIBRATION STATUS"),
      element("h3", "", "Probability reliability by modality"),
      element("p", "muted-text", "A calibrated probability requires compatible fitted parameters and independent evaluation. Calibration does not establish detector accuracy or forensic validity."),
    );
    const refresh = actionButton("Refresh status", "button button-quiet button-small", () => { void loadCalibrationStatus(); });
    refresh.disabled = state.calibrationStatusBusy;
    heading.append(headingCopy, refresh);
    section.append(heading);

    if (state.calibrationStatusBusy && !state.calibrationStatus) {
      section.append(element("p", "calibration-status-message", "Checking configured model artifacts…"));
    } else if (state.calibrationStatusError) {
      section.append(element("p", "calibration-status-message is-error", state.calibrationStatusError));
    } else {
      const modalities = asRecord(state.calibrationStatus?.modalities);
      if (!Object.keys(modalities).length) {
        section.append(element("p", "calibration-status-message", "Calibration status has not been loaded."));
      } else {
        const list = element("div", "calibration-modality-list");
        const labels = {
          IMAGE: "Image classifier",
          VIDEO: "Video analysis",
          AUDIO: "Audio analysis",
          URL: "URL analysis",
          APK: "APK analysis",
          TEXT: "OCR / text analysis",
          PROVENANCE: "Content provenance",
          CASE_FUSION: "Case-level fusion",
        };
        for (const [key, value] of Object.entries(modalities)) {
          const item = asRecord(value);
          const row = element("article", "calibration-modality-card");
          const top = element("div", "calibration-modality-top");
          top.append(
            element("strong", "", labels[key] || key),
            element("span", `calibration-status-badge status-${String(item.status || "NOT_CONFIGURED").toLowerCase()}`, safeText(item.status, "NOT_CONFIGURED")),
          );
          row.append(top);
          if (item.model_identifier || item.model_version || item.method) {
            const modelFacts = [item.model_identifier, item.model_version && item.model_version !== "NOT_REPORTED" ? `v${item.model_version}` : "", item.method]
              .filter(Boolean).join(" · ");
            if (modelFacts) row.append(element("p", "calibration-model-facts", modelFacts));
          }
          if (item.checkpoint_sha256) row.append(element("code", "calibration-checkpoint-hash", `Weights SHA-256 · ${item.checkpoint_sha256}`));
          if (item.class_mapping && typeof item.class_mapping === "object") {
            row.append(element("p", "calibration-model-facts", `Class mapping · ${Object.entries(item.class_mapping).map(([label, index]) => `${label}=${index}`).join(", ")}`));
          } else if (Array.isArray(item.class_names) && item.class_names.length) {
            row.append(element("p", "calibration-model-facts", `Class order · ${item.class_names.join(" → ")}`));
          }
          if (item.preprocessing_version) row.append(element("p", "calibration-model-facts", `Preprocessing · ${item.preprocessing_version}`));
          if (item.temperature !== null && item.temperature !== undefined) {
            const temperatureLabel = item.status === "CALIBRATED" ? "Temperature" : "Provisional fit temperature (not active)";
            row.append(element("p", "calibration-model-facts", `${temperatureLabel} · ${Number(item.temperature).toPrecision(5)} · training samples · ${item.training_sample_count ?? "not reported"} · calibration samples · ${item.calibration_sample_count ?? "not reported"} · independent evaluation samples · ${item.evaluation_sample_count ?? "not reported"}`));
          } else if (item.evaluation_sample_count !== null && item.evaluation_sample_count !== undefined) {
            row.append(element("p", "calibration-model-facts", `Recorded evaluation samples · ${item.evaluation_sample_count}`));
          }
          for (const [splitLabel, summary] of [["Training", item.training_data], ["Calibration", item.calibration_data], ["Independent evaluation", item.evaluation_data]]) {
            const split = asRecord(summary);
            if (Object.keys(split).length) {
              row.append(element("p", "calibration-model-facts", `${splitLabel} data · ${split.dataset_id || "dataset not reported"} / ${split.split_id || "split not reported"} · ${split.sample_count ?? "not reported"} samples`));
            }
          }
          if (item.integrity_verified === true) row.append(element("p", "calibration-model-facts", "Calibration artifact integrity · verified"));
          if (item.probability_applicable === false) row.append(element("p", "calibration-model-facts", "Probability calibration · not applicable to the current output"));
          if (item.metrics || item.fit_metrics) {
            const metricGroups = [
              ["Independent evaluation metrics", asRecord(item.metrics)],
              ["Calibration-fit metrics", asRecord(item.fit_metrics)],
            ].filter(([, metrics]) => Object.keys(metrics).length);
            if (metricGroups.length) {
              const metricList = element("div", "calibration-metrics-list");
              for (const [groupName, metricPair] of metricGroups) {
                metricList.append(element("strong", "", groupName));
                for (const keyName of ["nll", "brier_score", "ece", "accuracy", "precision_fake", "recall_fake", "f1_fake", "roc_auc"]) {
                  const rawMetric = metricPair.raw?.[keyName];
                  const scaledMetric = metricPair.temperature_scaled?.[keyName];
                  if (rawMetric === undefined && scaledMetric === undefined) continue;
                  const valuesText = [rawMetric, scaledMetric].map((number) => typeof number === "number" && Number.isFinite(number) ? number.toFixed(4) : "not measured").join(" → ");
                  metricList.append(element("span", "", `${keyName.toUpperCase()} · raw → scaled ${valuesText}`));
                }
                const rawMatrix = metricPair.raw?.confusion_matrix;
                const scaledMatrix = metricPair.temperature_scaled?.confusion_matrix;
                if (Array.isArray(rawMatrix) || Array.isArray(scaledMatrix)) {
                  const formatMatrix = (matrix) => Array.isArray(matrix) ? matrix.map((row) => Array.isArray(row) ? row.join("/") : "?").join(" | ") : "not measured";
                  metricList.append(element("span", "", `Confusion matrix · real/fake rows × real/fake columns · raw ${formatMatrix(rawMatrix)} → scaled ${formatMatrix(scaledMatrix)}`));
                }
              }
              row.append(metricList);
            }
          }
          if (item.reason) row.append(element("p", "calibration-status-reason", safeText(item.reason)));
          if (item.next_action) row.append(element("p", "calibration-status-next", `Next step: ${safeText(item.next_action)}`));
          list.append(row);
        }
        section.append(list);
      }
    }
    if (state.calibrationStatus?.disclaimer) {
      section.append(element("small", "calibration-status-disclaimer", safeText(state.calibrationStatus.disclaimer)));
    }
    mount.append(section);
  }

  async function loadCalibrationStatus() {
    if (!state.token || state.calibrationStatusBusy) return;
    const requestId = ++state.calibrationStatusRequestId;
    const requestToken = state.token;
    state.calibrationStatusBusy = true;
    state.calibrationStatus = null;
    state.calibrationStatusError = "";
    renderCalibrationStatus();
    try {
      const response = await apiJSON(API.calibration);
      if (requestId !== state.calibrationStatusRequestId || requestToken !== state.token) return;
      if (!response || typeof response !== "object" || !response.modalities || typeof response.modalities !== "object") {
        throw new ApiError("The calibration status response was incomplete.");
      }
      state.calibrationStatus = response;
    } catch (error) {
      if (requestId !== state.calibrationStatusRequestId || requestToken !== state.token) return;
      state.calibrationStatusError = error.message || "Calibration status could not be loaded.";
    } finally {
      if (requestId === state.calibrationStatusRequestId) {
        state.calibrationStatusBusy = false;
        renderCalibrationStatus();
      }
    }
  }

  // Workspace panels are built once after DOM readiness.
  function buildAnalysisUI() {
    const mount = byId("analysisMount");
    if (!mount || mount.dataset.built === "true") return;
    mount.dataset.built = "true";
    const modeNav = element("div", "mode-tabs");
    modeNav.setAttribute("role", "tablist");
    modeNav.setAttribute("aria-label", "Analysis modality");
    for (const [key, config] of Object.entries(MODES)) {
      const tab = actionButton(config.short, key === state.analysisMode ? "mode-tab is-active" : "mode-tab", () => setAnalysisMode(key));
      tab.dataset.mode = key;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-selected", String(key === state.analysisMode));
      modeNav.append(tab);
    }

    const caseLine = element("div", "analysis-case-line");
    const caseLabel = element("label", "field-label", "Investigation case");
    caseLabel.htmlFor = "analysisCaseSelect";
    const caseSelect = element("select");
    caseSelect.id = "analysisCaseSelect";
    caseSelect.addEventListener("change", () => {
      if (caseSelect.value) void selectActiveCase(caseSelect.value);
      else {
        state.activeCase = null;
        byId("caseEditor")?.remove();
        removeStorage(STORAGE.activeCase);
        state.reports = [];
        state.findingReviews = [];
        state.findingReviewDisagreements = [];
        state.latestByMode = Object.create(null);
        clearSelectedFile();
        const urlInput = byId("urlAnalysisInput");
        if (urlInput) urlInput.value = "";
        showMessage(byId("analysisMessage"), "");
        byId("analysisResultMount")?.replaceChildren();
        resetFusionSession(true);
        renderCases();
        renderReports();
        updateAnalyzeButton();
      }
    });
    const caseHint = element("small", "field-hint", "Select a case to associate this analysis with its investigation record.");
    caseHint.id = "analysisCaseHint";
    caseLine.append(caseLabel, caseSelect, caseHint);

    const form = element("form", "analysis-form");
    form.id = "analysisForm";
    form.addEventListener("submit", handleAnalysis);
    const uploadZone = element("div", "upload-zone");
    uploadZone.id = "fileDropZone";
    uploadZone.tabIndex = 0;
    uploadZone.setAttribute("role", "button");
    uploadZone.setAttribute("aria-label", "Choose evidence file or drop it here");
    uploadZone.append(
      element("span", "upload-symbol", "↑"),
      element("strong", "upload-title", "Drop evidence here"),
      element("span", "upload-subtitle", "or select a file from this device"),
    );
    const fileInput = element("input");
    fileInput.id = "evidenceFile";
    fileInput.type = "file";
    fileInput.hidden = true;
    fileInput.addEventListener("change", () => handleFileSelection(fileInput.files?.[0] || null));
    const browse = actionButton("Choose file", "button button-quiet", () => fileInput.click());
    browse.id = "browseEvidenceButton";
    const fileHint = element("p", "field-hint", "");
    fileHint.id = "fileHint";
    const selected = element("div", "selected-file");
    selected.id = "selectedFileInfo";
    selected.hidden = true;
    const preview = element("div", "evidence-preview");
    preview.id = "evidencePreview";
    preview.hidden = true;
    const urlWrap = element("div", "url-entry");
    urlWrap.id = "urlEntry";
    urlWrap.hidden = true;
    const urlLabel = element("label", "field-label", "HTTP or HTTPS URL");
    urlLabel.htmlFor = "urlAnalysisInput";
    const urlInput = element("input");
    urlInput.id = "urlAnalysisInput";
    urlInput.type = "url";
    urlInput.placeholder = "https://example.com/account";
    urlInput.autocomplete = "off";
    urlInput.spellcheck = false;
    urlInput.addEventListener("input", updateAnalyzeButton);
    urlWrap.append(urlLabel, urlInput, element("small", "field-hint", "The backend analyzes URL structure. The page does not visit the URL."));

    const dropArea = element("div", "upload-content");
    dropArea.append(uploadZone, browse, fileHint, selected, preview, urlWrap, fileInput);
    const loading = element("div", "analysis-progress");
    loading.id = "analysisProgress";
    loading.hidden = true;
    loading.setAttribute("role", "status");
    loading.setAttribute("aria-live", "polite");
    const progressMark = element("span", "progress-mark", "DG");
    const progressText = element("div", "progress-copy");
    progressText.append(element("strong", "", "Preparing analysis…"), element("small", "", "The backend controls analysis duration."));
    loading.append(progressMark, progressText);

    const status = element("p", "message analysis-message");
    status.id = "analysisMessage";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    status.hidden = true;
    const submit = element("button", "button button-primary button-wide", "Run forensic analysis");
    submit.type = "submit";
    submit.id = "analyzeEvidenceButton";
    form.append(caseLine, dropArea, loading, status, submit);

    const resultMount = element("div", "analysis-result-mount");
    resultMount.id = "analysisResultMount";
    const calibrationStatusMount = element("div", "calibration-status-mount");
    calibrationStatusMount.id = "calibrationStatusMount";
    calibrationStatusMount.setAttribute("aria-live", "polite");
    mount.append(modeNav, form, calibrationStatusMount, resultMount);
    renderCalibrationStatus();
    uploadZone.addEventListener("click", (event) => {
      if (event.target !== browse) fileInput.click();
    });
    uploadZone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        fileInput.click();
      }
    });
    uploadZone.addEventListener("dragover", (event) => {
      event.preventDefault();
      uploadZone.classList.add("is-dragging");
    });
    uploadZone.addEventListener("dragleave", () => uploadZone.classList.remove("is-dragging"));
    uploadZone.addEventListener("drop", (event) => {
      event.preventDefault();
      uploadZone.classList.remove("is-dragging");
      const file = event.dataTransfer?.files?.[0];
      if (file) handleFileSelection(file);
    });
    updateActiveCaseOptions();
    setAnalysisMode(state.analysisMode, false);
  }

  function setAnalysisMode(mode, clearSelection = true) {
    if (!MODES[mode]) return;
    state.analysisMode = mode;
    if (clearSelection) clearSelectedFile();
    const mount = byId("analysisMount");
    mount?.querySelectorAll(".mode-tab").forEach((tab) => {
      const active = tab.dataset.mode === mode;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", String(active));
    });
    const fileInput = byId("evidenceFile");
    const upload = byId("fileDropZone");
    const browse = byId("browseEvidenceButton");
    const fileHint = byId("fileHint");
    const urlEntry = byId("urlEntry");
    if (fileInput) {
      fileInput.accept = MODES[mode].accept || "";
      fileInput.value = "";
    }
    const isURL = mode === "URL";
    if (upload) upload.hidden = isURL;
    if (browse) browse.hidden = isURL;
    if (fileHint) fileHint.textContent = isURL ? "" : MODES[mode].help;
    if (urlEntry) urlEntry.hidden = !isURL;
    const title = byId("analysisModeTitle");
    if (title) title.textContent = MODES[mode].title;
    showMessage(byId("analysisMessage"), "");
    renderLatestResult(mode);
    updateAnalyzeButton();
  }

  function validateFile(file, mode) {
    const config = MODES[mode];
    const extension = file.name.includes(".") ? file.name.split(".").pop().toLowerCase() : "";
    if (!config.extensions?.includes(extension)) {
      return `This file extension is not supported for ${config.short}. ${config.help}`;
    }
    if (file.size <= 0) return "The selected file is empty.";
    if (file.size > config.maxBytes) return `File exceeds the backend limit (${formatBytes(config.maxBytes)}).`;
    return "";
  }

  function handleFileSelection(file) {
    if (!file) return;
    const problem = validateFile(file, state.analysisMode);
    if (problem) {
      clearSelectedFile();
      showMessage(byId("analysisMessage"), problem, "error");
      return;
    }
    clearSelectedFile();
    state.selectedFile = file;
    const info = byId("selectedFileInfo");
    const preview = byId("evidencePreview");
    if (info) {
      info.replaceChildren(
        element("span", "file-indicator", state.analysisMode),
        element("span", "file-name-text", file.name),
        element("small", "", formatBytes(file.size)),
        actionButton("Remove", "button button-quiet button-small", clearSelectedFile),
      );
      info.hidden = false;
    }
    if (preview && ["IMAGE", "VIDEO", "AUDIO", "TEXT", "PROVENANCE"].includes(state.analysisMode)) {
      state.previewURL = URL.createObjectURL(file);
      preview.replaceChildren();
      let media;
      if (state.analysisMode === "VIDEO") {
        media = element("video", "preview-media");
        media.controls = true;
        media.preload = "metadata";
      } else if (state.analysisMode === "AUDIO") {
        media = element("audio", "preview-audio");
        media.controls = true;
        media.preload = "metadata";
      } else {
        media = element("img", "preview-media");
        media.alt = "Selected image evidence preview";
      }
      media.src = state.previewURL;
      preview.append(media);
      preview.hidden = false;
    }
    showMessage(byId("analysisMessage"), "");
    updateAnalyzeButton();
  }

  function clearSelectedFile() {
    if (state.previewURL) URL.revokeObjectURL(state.previewURL);
    state.previewURL = "";
    state.selectedFile = null;
    const input = byId("evidenceFile");
    if (input) input.value = "";
    const info = byId("selectedFileInfo");
    if (info) {
      info.replaceChildren();
      info.hidden = true;
    }
    const preview = byId("evidencePreview");
    if (preview) {
      preview.replaceChildren();
      preview.hidden = true;
    }
    updateAnalyzeButton();
  }

  function urlIsValid(value) {
    try {
      const parsed = new URL(value.trim());
      return ["http:", "https:"].includes(parsed.protocol) && Boolean(parsed.hostname);
    } catch {
      return false;
    }
  }

  function updateAnalyzeButton() {
    const button = byId("analyzeEvidenceButton");
    if (!button) return;
    const hasCase = Boolean(selectedCaseId());
    const ready = state.analysisMode === "URL"
      ? urlIsValid(byId("urlAnalysisInput")?.value || "")
      : Boolean(state.selectedFile);
    button.disabled = state.analysisBusy || !state.token || !hasCase || !ready;
    button.textContent = state.analysisBusy ? MODES[state.analysisMode].loading : "Run forensic analysis";
    const help = byId("analysisCaseHint");
    if (help) help.hidden = hasCase;
  }

  function updateProgress(message = "") {
    const progress = byId("analysisProgress");
    if (progress) progress.hidden = !message;
    const strong = progress?.querySelector(".progress-copy strong");
    if (strong && message) strong.textContent = message;
  }

  function unwrapReport(payload) {
    if (!payload || typeof payload !== "object") return {};
    if (payload.report && typeof payload.report === "object") return payload.report;
    if (payload.analysis && typeof payload.analysis === "object") return payload.analysis;
    if (payload.fusion_report && typeof payload.fusion_report === "object") return payload.fusion_report;
    return payload;
  }

  function reportForFusion(payload, report) {
    const result = report && typeof report === "object" ? { ...report } : { ...asRecord(payload) };
    if (payload?.forensic_result) result.forensic_result = payload.forensic_result;
    if (payload?.evidence_id) result.evidence_id = payload.evidence_id;
    if (payload?.sha256) result.sha256 = payload.sha256;
    return result;
  }

  async function handleAnalysis(event) {
    event.preventDefault();
    if (state.analysisBusy) return;
    if (!state.token) {
      invalidateSession();
      return;
    }
    const caseId = selectedCaseId();
    if (!caseId) {
      showMessage(byId("analysisMessage"), "Select an active investigation case before analyzing evidence.", "error");
      return;
    }

    const mode = state.analysisMode;
    const config = MODES[mode];
    let urlValue = "";
    if (mode === "URL") {
      urlValue = byId("urlAnalysisInput")?.value.trim() || "";
      if (!urlIsValid(urlValue)) {
        showMessage(byId("analysisMessage"), "Enter a valid HTTP or HTTPS URL.", "error");
        byId("urlAnalysisInput")?.focus();
        return;
      }
    } else if (!state.selectedFile) {
      showMessage(byId("analysisMessage"), "Choose an evidence file first.", "error");
      return;
    }

    const evidenceLabel = mode === "URL"
      ? urlValue
      : safeText(state.selectedFile?.name, config.short + " evidence");

    state.analysisBusy = true;
    const requestId = ++state.analysisRequestId;
    const requestToken = state.token;
    updateAnalyzeButton();
    updateProgress(config.loading);
    showMessage(byId("analysisMessage"), `Submitting ${config.short.toLowerCase()} evidence to the backend…`, "success");
    const submitButton = byId("analyzeEvidenceButton");
    if (submitButton) submitButton.setAttribute("aria-busy", "true");

    try {
      let payload;
      if (mode === "URL") {
        payload = await apiJSON(config.endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: urlValue, case_id: caseId }),
        });
      } else {
        const formData = new FormData();
        formData.append("file", state.selectedFile, state.selectedFile.name);
        formData.append("case_id", caseId);
        payload = await apiJSON(config.endpoint, { method: "POST", body: formData });
      }

      if (requestId !== state.analysisRequestId || requestToken !== state.token) return;

      if (selectedCaseId() !== caseId) {
        await Promise.allSettled([loadCases({ quiet: true })]);
        setCasesMessage(`Analysis completed for ${safeText(state.cases.find((item) => item.id === caseId)?.case_number, caseId)} while another case was selected. The saved report remains with its original case.`, "success");
        showMessage(byId("analysisMessage"), "The analysis was saved to its original case. Select that case to review the result.", "success");
        return;
      }

      const report = unwrapReport(payload);
      const result = {
        modality: mode,
        subject: evidenceLabel,
        payload: asRecord(payload),
        report,
        caseId,
        receivedAt: new Date().toISOString(),
      };
      state.latestByMode[mode] = result;
      state.fusionSession[mode] = reportForFusion(payload, report);
      if (state.analysisMode === mode) renderAnalysisResult(result);
      else renderLatestResult(state.analysisMode);
      showMessage(byId("analysisMessage"), `${config.short} analysis returned successfully and was submitted for case ${safeText(state.activeCase?.case_number)}.`, "success");

      // Each current upload route persists its result when case_id is supplied.
      // Attach only if an endpoint explicitly returns an unlinked saved analysis.
      if (payload?.analysis_id && payload.case_id === null && selectedCaseId()) {
        await attachUnlinkedAnalysis(payload, report, mode);
      }
      await Promise.allSettled([
        loadCases({ quiet: true }),
        loadReports(caseId, { quiet: true }),
      ]);
      await autoFuseAfterAnalysis(result);
    } catch (error) {
      if (requestId !== state.analysisRequestId || requestToken !== state.token) return;
      showMessage(byId("analysisMessage"), error.message || "Analysis failed. Check the selected file and backend logs.", "error");
    } finally {
      if (requestId === state.analysisRequestId) {
        state.analysisBusy = false;
        updateProgress("");
        submitButton?.removeAttribute("aria-busy");
        updateAnalyzeButton();
      }
    }
  }

  async function attachUnlinkedAnalysis(payload, report, mode) {
    const body = {
      case_id: selectedCaseId(),
      analysis_type: mode,
      filename: safeText(payload.filename || report.filename || report.original_filename, "") || null,
      sha256: safeText(payload.sha256 || report.sha256 || report.file?.sha256, "") || null,
      prediction: safeText(payload.prediction || findPrediction(report), "") || null,
      risk_score: numericValue(payload.risk_score ?? findRiskScore(report)),
      risk_level: safeText(payload.risk_level || findRiskLevel(report), "") || null,
      result: report,
    };
    await apiJSON(`${API.reports}/attach`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  }

  function numericValue(value) {
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (typeof value === "string" && value.trim() && Number.isFinite(Number(value))) return Number(value);
    return null;
  }

  function findPrediction(source) {
    return firstValue(source, [
      "prediction", "ai_classification.prediction", "deepfake_classification.prediction",
      "risk.prediction", "risk_assessment.prediction", "provenance_assessment.prediction",
      "video.temporal_analysis.prediction", "video.prediction",
    ]);
  }

  function findRiskScore(source) {
    return firstValue(source, [
      "risk_score", "risk.score", "risk_assessment.risk_score", "risk_assessment.score",
      "provenance_assessment.risk_score", "evidence_fusion.overall_risk_score",
      "combined_suspicion_score", "ai_classification.risk_score",
    ]);
  }

  function findRiskLevel(source) {
    return firstValue(source, [
      "risk_level", "risk.risk_level", "risk_assessment.risk_level",
      "forensic_result.risk_assessment.risk_level", "provenance_assessment.risk_level", "ai_classification.risk_level",
    ]);
  }

  // Report rendering is recursive and text-only except for validated image resources.
  function isImagePath(value, label) {
    return typeof value === "string"
      && /\.(png|jpe?g|webp|gif)(?:[?#].*)?$/i.test(value)
      && /(image|heatmap|waveform|spectrogram|mfcc|visual|artifact|frame|chart|plot|landmark|face|gradcam|_map)/i.test(label);
  }

  function appendReportValue(parent, label, value, depth = 0) {
    if (value === null || value === undefined || value === "") {
      parent.append(element("div", "report-field", `${label}: Not reported`));
      return;
    }
    if (typeof value === "string" && isImagePath(value, label)) {
      const resource = resolveBackendURL(value);
      const figure = element("figure", "report-figure");
      figure.append(element("figcaption", "", prettyLabel(label)));
      if (resource) {
        const image = element("img", "report-image");
        image.alt = prettyLabel(label);
        image.loading = "lazy";
        void loadProtectedArtifact(resource, image, figure);
        image.addEventListener("error", () => figure.remove(), { once: true });
        figure.append(image);
      } else {
        figure.append(element("span", "muted-text", "Visualization path was not a safe backend resource."));
      }
      parent.append(figure);
      return;
    }
    if (Array.isArray(value)) {
      const details = element("details", "report-nested");
      details.open = depth < 1 && value.length > 0;
      details.append(element("summary", "", `${prettyLabel(label)} · ${value.length}`));
      if (!value.length) details.append(element("p", "muted-text", "No items reported."));
      else if (value.every((item) => ["string", "number", "boolean"].includes(typeof item))) {
        const list = element("ul", "report-list");
        for (const item of value) list.append(element("li", "", formatValue(item)));
        details.append(list);
      } else {
        value.forEach((item, index) => appendReportValue(details, `Item ${index + 1}`, item, depth + 1));
      }
      parent.append(details);
      return;
    }
    if (typeof value === "object") {
      const entries = Object.entries(value);
      const details = element("details", "report-nested");
      details.open = depth === 0 && entries.length <= 12;
      details.append(element("summary", "", prettyLabel(label)));
      if (!entries.length) details.append(element("p", "muted-text", "No fields reported."));
      else if (depth >= 7) {
        const pre = element("pre", "report-json", JSON.stringify(value, null, 2));
        details.append(pre);
      } else {
        for (const [key, nested] of entries) appendReportValue(details, key, nested, depth + 1);
      }
      parent.append(details);
      return;
    }
    const row = element("div", "report-field");
    row.append(element("span", "report-key", prettyLabel(label)), element("span", "report-value", formatValue(value)));
    if (label.toLowerCase() === "calibrated" && typeof value === "boolean") {
      row.lastChild.textContent = value ? "CALIBRATED" : "NOT CALIBRATED";
      row.lastChild.classList.add(value ? "value-positive" : "value-caution");
    }
    parent.append(row);
  }

  function prettyLabel(value) {
    return String(value)
      .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
      .replace(/[_-]+/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .replace(/^./, (char) => char.toUpperCase());
  }

  function findProbability(report, kind) {
    const keys = kind === "fake"
      ? ["fake_probability", "fake_prob", "fakeProbability", "mean_fake_probability"]
      : ["real_probability", "real_prob", "realProbability"];
    const containers = [
      report?.ai_classification,
      report?.deepfake_classification,
      report?.image?.ai_classification,
      report?.image_analysis?.ai_classification,
      report?.video?.temporal_analysis,
      report?.temporal_analysis,
      report?.video?.ai_classification,
      report?.video_analysis?.temporal_analysis,
      report?.video_analysis?.video_forensics,
      report?.video_forensics,
      report?.audio?.ai_classification,
      report?.risk,
    ];
    for (const container of containers) {
      const record = asRecord(container);
      for (const key of keys) {
        if (record[key] !== undefined && record[key] !== null) return record[key];
      }
    }
    return undefined;
  }

  function findConfidence(report) {
    return firstValue(report, [
      "confidence", "ai_classification.confidence", "deepfake_classification.confidence",
      "image.ai_classification.confidence", "audio.ai_classification.confidence",
      "video.ai_classification.confidence", "video.temporal_analysis.confidence",
      "risk.confidence", "risk_assessment.confidence",
    ]);
  }

  function findModel(report) {
    return firstValue(report, [
      "model", "model_name", "model_info.name", "ai_classification.model",
      "deepfake_classification.model", "audio.ai_classification.model",
      "video.ai_classification.model", "analysis_version", "report_version",
      "provenance_assessment.method", "method",
    ]);
  }

  function findCalibration(report) {
    return firstValue(report, [
      "deepfake_classification.calibration_status", "deepfake_classification.calibration.status",
      "ai_classification.calibration_status", "ai_classification.calibration.status",
      "calibration_status", "calibration.status", "forensic_result.calibration_status",
      "forensic_result.calibration.status", "risk.calibration_status",
      "calibrated", "ai_classification.calibrated", "deepfake_classification.calibrated",
      "audio.ai_classification.calibrated", "video.ai_classification.calibrated",
      "video.temporal_analysis.calibrated", "risk.calibrated",
    ]);
  }

  function explanationText(value) {
    if (typeof value === "string") return value.trim();
    if (Array.isArray(value)) return value.flatMap((item) => explanationItems(item)).join("; ");
    if (!value || typeof value !== "object") return "";

    const label = firstValue(value, ["name", "title", "label", "type", "category", "indicator"]);
    const detail = firstValue(value, ["description", "message", "observation", "finding", "reason", "details", "text"]);
    if (label && detail && label !== detail) return `${prettyLabel(label)}: ${String(detail).trim()}`;
    if (detail || label) return String(detail || label).trim();
    return "";
  }

  function explanationItems(value, depth = 0) {
    if (depth > 3 || value === null || value === undefined) return [];
    if (Array.isArray(value)) return value.flatMap((item) => explanationItems(item, depth + 1));
    const text = explanationText(value);
    if (text) return [text];
    if (value && typeof value === "object") {
      return Object.values(value).flatMap((item) => explanationItems(item, depth + 1));
    }
    return [];
  }

  function collectExplanationPoints(source) {
    const paths = [
      "findings", "key_findings", "observations", "indicators", "detected_indicators",
      "suspicious_indicators", "risk_factors", "suspicious_patterns", "alerts", "reasons",
      "forensic_result.findings", "forensic_result.observations", "forensic_result.indicators",
      "forensic_result.risk_assessment.indicators", "forensic_result.risk_assessment.suspicious_indicators",
      "provenance_assessment.findings", "apk_analysis.suspicious_indicators",
      "text_analysis.detected_indicators", "ocr_analysis.detected_indicators",
      "executive_summary.major_supporting_indicators", "executive_summary.major_contradicting_indicators",
      "video.temporal_analysis.findings", "audio.findings",
    ];
    const unique = new Set();
    for (const path of paths) {
      const value = getPath(source, path);
      for (const item of explanationItems(value)) {
        const clean = item.replace(/\s+/g, " ").trim();
        if (clean) unique.add(clean.length > 260 ? `${clean.slice(0, 257)}…` : clean);
        if (unique.size >= 5) return [...unique];
      }
    }
    return [...unique];
  }

  function renderAnalysisExplanation(card, result, source, { prediction, fake, real, risk, calibration, calibrationVerified, calibratedProbability }) {
    const mode = result.modality;
    const subject = safeText(result.subject || source.filename || source.original_filename || source.url, `${MODES[mode]?.short || "Evidence"} evidence`);
    const explanation = element("section", "analysis-conversation");
    explanation.setAttribute("role", "log");
    explanation.setAttribute("aria-live", "polite");
    explanation.setAttribute("aria-label", "Plain-language analysis explanation");

    const prompt = element("div", "conversation-user");
    prompt.append(
      element("span", "conversation-avatar conversation-avatar-user", "YOU"),
      element("div", "conversation-user-copy", `Explain this upload · ${subject}`),
    );

    const response = element("article", "conversation-assistant");
    const assistantHeader = element("div", "conversation-assistant-header");
    const assistantIdentity = element("div", "conversation-assistant-identity");
    assistantIdentity.append(
      element("strong", "", "DeepGuard explanation"),
      element("small", "", "Plain-language result summary"),
    );
    assistantHeader.append(
      element("span", "conversation-avatar conversation-avatar-assistant", "DG"),
      assistantIdentity,
      element("span", "conversation-source-label", "Based on returned analysis"),
    );
    response.append(assistantHeader);

    const backendSummary = firstValue(source, [
      "executive_summary.summary", "executive_summary.interpretation", "analysis_summary",
      "summary", "explanation", "interpretation",
      "evidence_fusion.ai_interpretation", "deepfake_classification.interpretation",
      "deepfake_classification.explanation", "ai_classification.interpretation",
      "forensic_result.explanation", "forensic_result.confidence.explanation",
      "provenance_assessment.summary", "risk_assessment.summary",
    ]);
    const assessment = firstValue(source, [
      "executive_summary.overall_assessment", "controlled_assessment", "final_assessment",
      "assessment", "conclusion.assessment", "forensic_result.controlled_assessment",
    ]);
    response.append(element("h4", "conversation-section-title", "What the result says"));
    const summary = element("p", "conversation-copy");
    if (backendSummary && typeof backendSummary === "string") {
      summary.textContent = backendSummary;
    } else if (assessment && typeof assessment === "string") {
      const modelResult = prediction !== undefined && prediction !== null && prediction !== ""
        ? ` The modality result is “${prettyLabel(prediction)}”.`
        : "";
      summary.textContent = `The backend reports the assessment “${prettyLabel(assessment)}”.${modelResult} Read it alongside the observations and limitations below; it is not a statement of certainty.`;
    } else if (prediction !== undefined && prediction !== null && prediction !== "") {
      summary.textContent = `The backend returned the result “${prettyLabel(prediction)}” for this ${MODES[mode]?.short?.toLowerCase() || "evidence"} analysis.`;
    } else {
      const riskLevel = findRiskLevel(source);
      summary.textContent = riskLevel
        ? `The backend reported a ${prettyLabel(riskLevel).toLowerCase()} risk level. It did not provide a single prediction field.`
        : "The analysis completed, but the response did not include a single prediction or plain-language summary. The returned details are shown below.";
    }
    response.append(summary);

    const points = collectExplanationPoints(source);
    if (points.length) {
      response.append(element("h4", "conversation-section-title", "Reported observations"));
      const list = element("ul", "conversation-observations");
      points.forEach((point) => list.append(element("li", "", point)));
      response.append(list);
    }

    const outputDetails = [];
    const heuristicMode = ["URL", "APK", "TEXT", "PROVENANCE"].includes(mode);
    const fakeScore = numericValue(fake);
    const realScore = numericValue(real);
    if (heuristicMode && risk !== null) {
      outputDetails.push(`Backend-reported heuristic risk score: ${formatValue(risk)} (as returned). This is an indicator score, not a probability.`);
    } else if (fakeScore !== null || realScore !== null) {
      const pieces = [];
      if (fakeScore !== null) pieces.push(`raw fake-class score ${formatProbability(fakeScore)}`);
      if (realScore !== null) pieces.push(`raw real-class score ${formatProbability(realScore)}`);
      outputDetails.push(`The model reported ${pieces.join(" and ")}.`);
      if (calibrationVerified) {
        outputDetails.push(`The backend also reports a calibrated fake-class probability of ${formatProbability(calibratedProbability)}.`);
      } else {
        outputDetails.push("This interface could not verify that the raw scores are calibrated probabilities; do not read them as forensic confidence.");
      }
    } else if (risk !== null) {
      outputDetails.push(`Backend-reported risk score: ${formatValue(risk)} (as returned). The response does not establish that this score is a calibrated probability.`);
    }
    if (calibration !== undefined && !calibrationVerified && !heuristicMode) {
      const calibrationLabel = typeof calibration === "boolean"
        ? "not verified"
        : safeText(calibration, "not available");
      outputDetails.push(`Calibration status: ${calibrationLabel}.`);
    }
    if (outputDetails.length) {
      response.append(element("h4", "conversation-section-title", "How to interpret the score"));
      outputDetails.forEach((detail) => response.append(element("p", "conversation-copy", detail)));
    }

    response.append(
      element("h4", "conversation-section-title", "What this does not establish"),
      element("p", "conversation-copy", "An automated result is decision-support information. By itself, it does not prove that content is authentic, manipulated, fraudulent, or malicious. Interpretation depends on evidence quality and independent corroboration."),
      element("h4", "conversation-section-title", "Suggested next step"),
      element("p", "conversation-copy", "Preserve the original evidence with its case record. Review the detailed findings below, then compare them with provenance information and other independently obtained evidence before drawing a conclusion."),
    );
    response.append(element("p", "conversation-note", "This explanation summarizes fields returned by the backend; it does not run a separate chatbot or alter the analysis."));
    explanation.append(prompt, response);
    card.append(explanation);
  }

  function renderAnalysisResult(result) {
    const mount = byId("analysisResultMount");
    if (!mount || !result) return;
    mount.replaceChildren();
    const report = asRecord(result.report);
    const payload = asRecord(result.payload);
    const source = { ...report, ...payload };
    const classification = report.ai_classification || report.deepfake_classification || report.image?.ai_classification || {};
    const prediction = findPrediction(source) ?? findPrediction(report) ?? classification.prediction;
    const fake = findProbability(report, "fake");
    const real = findProbability(report, "real");
    const risk = numericValue(findRiskScore(source) ?? findRiskScore(report));
    const confidence = findConfidence(report);
    const calibration = findCalibration(report);
    const calibrationInfo = asRecord(firstValue(report, [
      "deepfake_classification.calibration", "ai_classification.calibration", "calibration",
      "forensic_result.calibration", "forensic_result.model_output.calibration",
    ]));
    const calibratedProbability = firstValue(report, [
      "deepfake_classification.calibrated_probability", "deepfake_classification.calibrated_fake_probability",
      "ai_classification.calibrated_probability", "calibrated_probability",
      "forensic_result.model_output.calibrated_probability",
    ]);
    const calibrationVerified = calibration === "CALIBRATED"
      && calibrationInfo.artifact_compatible === true
      && calibrationInfo.evaluation_complete === true
      && typeof calibratedProbability === "number"
      && Number.isFinite(calibratedProbability);
    const model = findModel(report);

    const card = element("section", "result-card-full");
    const header = element("div", "result-header");
    const heading = element("div");
    heading.append(
      element("span", "eyebrow", `${result.modality} ANALYSIS REPORT`),
      element("h3", "", safeText(payload.filename || payload.url || report.filename || report.original_filename || MODES[result.modality].title)),
    );
    const badge = element("span", "result-badge", safeText(payload.status || report.status || "RESULT RECEIVED"));
    header.append(heading, badge);
    card.append(header);

    renderAnalysisExplanation(card, result, source, {
      prediction, fake, real, risk, calibration, calibrationVerified, calibratedProbability,
    });

    const metrics = element("div", "result-metrics");
    addMetric(metrics, "Model / heuristic output", prediction);
    addMetric(metrics, "Raw model fake score", fake === undefined ? undefined : formatProbability(Number(fake)));
    addMetric(metrics, "Raw model real score", real === undefined ? undefined : formatProbability(Number(real)));
    addMetric(metrics, "Heuristic risk score (not probability)", risk === null ? undefined : formatScore(risk));
    addMetric(metrics, "Source-reported confidence (unvalidated)", confidence === undefined ? undefined : formatProbability(Number(confidence)));
    addMetric(metrics, "Model / method", model);
    addMetric(metrics, "Calibration status", typeof calibration === "boolean" ? (calibration ? "CALIBRATION STATUS UNVERIFIED" : "NOT_CONFIGURED") : safeText(calibration, "NOT_CONFIGURED"));
    addMetric(metrics, "Calibrated fake probability", calibrationVerified ? formatProbability(calibratedProbability) : "Not available");
    if (calibrationInfo.method) addMetric(metrics, "Calibration method", calibrationInfo.method);
    if (calibrationInfo.evaluation_sample_count !== undefined && calibrationInfo.evaluation_sample_count !== null) {
      addMetric(metrics, "Independent evaluation samples", String(calibrationInfo.evaluation_sample_count));
    }
    card.append(metrics);

    const calibrationReason = calibrationInfo.reason || firstValue(report, [
      "forensic_result.calibration.reason", "forensic_result.confidence.explanation",
    ]);
    const calibrationNextAction = calibrationInfo.next_action || firstValue(report, [
      "forensic_result.calibration.next_action",
    ]);
    if (calibrationReason || calibrationNextAction) {
      const calibrationNote = element("section", "calibration-result-note");
      calibrationNote.append(
        element("strong", "", `Calibration · ${safeText(calibration, "NOT_CONFIGURED")}`),
        element("p", "", safeText(calibrationReason, "No compatible, independently evaluated calibration artifact is available.")),
      );
      if (calibrationNextAction) calibrationNote.append(element("p", "", `Next step: ${safeText(calibrationNextAction)}`));
      card.append(calibrationNote);
    }

    const hash = firstValue(payload, ["sha256"]) ?? firstValue(report, ["sha256", "file.sha256"]);
    const ref = element("div", "result-reference");
    ref.append(element("span", "eyebrow", "DIGITAL EVIDENCE REFERENCE"));
    if (payload.evidence_id) ref.append(element("code", "", `Evidence ID · ${safeText(payload.evidence_id)}`));
    ref.append(element("code", "", safeText(hash, "No hash reported")));
    card.append(ref);

    const forensicContext = asRecord(payload.forensic_result);
    if (Object.keys(forensicContext).length) {
      const normalized = element("section", "normalized-forensic-card");
      normalized.append(
        element("span", "eyebrow", "NORMALIZED FORENSIC CONTEXT"),
        element("p", "muted-text", "Backend findings are preserved as reported. Confidence is not validated or calibrated."),
      );
      appendReportValue(normalized, "Forensic result", forensicContext);
      card.append(normalized);
    }

    const data = element("div", "structured-report");
    data.append(element("div", "eyebrow", "BACKEND REPORT DETAILS"));
    const sections = Object.entries(report);
    if (!sections.length) appendReportValue(data, "Response", payload);
    else {
      for (const [key, value] of sections) {
        const section = element("section", "report-section");
        appendReportValue(section, key, value);
        data.append(section);
      }
    }
    card.append(data);
    mount.append(card);
  }

  function addMetric(parent, label, value) {
    const metric = element("div", "result-metric");
    metric.append(element("span", "", label), element("strong", "", safeText(value)));
    parent.append(metric);
  }

  function renderLatestResult(mode) {
    const result = state.latestByMode[mode];
    if (result) renderAnalysisResult(result);
    else byId("analysisResultMount")?.replaceChildren();
  }

  // Case reports are the authoritative analysis history for the active case.
  function loadReports(caseId = selectedCaseId(), { quiet = false } = {}) {
    const mount = byId("reportsMount");
    if (!caseId || !state.token) {
      if (!caseId) {
        state.reports = [];
        state.forensicEvidence = [];
        state.custodyEvents = [];
        state.custodyVerification = null;
        state.findingReviews = [];
        state.findingReviewDisagreements = [];
        renderReports();
      }
      return Promise.resolve();
    }
    const existing = reportLoads.get(caseId);
    if (existing && existing.token === state.token && existing.requestId === state.reportsRequestId) {
      return existing.promise;
    }
    const requestId = ++state.reportsRequestId;
    const requestedToken = state.token;
    let promise;
    promise = loadReportsRequest(caseId, { quiet, requestId, requestedToken }).finally(() => {
      if (reportLoads.get(caseId)?.promise === promise) reportLoads.delete(caseId);
    });
    reportLoads.set(caseId, { token: requestedToken, requestId, promise });
    return promise;
  }

  async function loadReportsRequest(caseId, { quiet, requestId, requestedToken }) {
    state.reportsLoadingCaseId = caseId;
    state.reportsBusy = true;
    syncRefreshButtons();
    showMessage(byId("reportsMessage"), quiet ? "" : "Loading saved case analyses…", "success");
    try {
      const payload = await apiJSON(`${API.reports}/case/${encodeURIComponent(caseId)}`);
      if (requestId !== state.reportsRequestId || requestedToken !== state.token || selectedCaseId() !== caseId) return;
      state.reports = Array.isArray(payload?.analyses)
        ? payload.analyses.filter((item) => item && typeof item === "object" && !Array.isArray(item))
        : [];
      if (state.forensicReportCaseId !== caseId) state.forensicReport = null;
      const context = await Promise.allSettled([
        apiJSON(`${API.forensic}/cases/${encodeURIComponent(caseId)}/evidence`),
        apiJSON(`${API.forensic}/cases/${encodeURIComponent(caseId)}/chain`),
        apiJSON(`${API.forensic}/cases/${encodeURIComponent(caseId)}/reviews`),
      ]);
      if (requestId !== state.reportsRequestId || requestedToken !== state.token || selectedCaseId() !== caseId) return;
      const evidenceResponse = context[0].status === "fulfilled" ? context[0].value : null;
      const chainResponse = context[1].status === "fulfilled" ? context[1].value : null;
      const reviewResponse = context[2].status === "fulfilled" ? context[2].value : null;
      state.forensicEvidence = Array.isArray(evidenceResponse?.evidence) ? evidenceResponse.evidence : [];
      state.custodyEvents = Array.isArray(chainResponse?.events) ? chainResponse.events : [];
      state.custodyVerification = chainResponse?.verification || null;
      state.findingReviews = Array.isArray(reviewResponse?.reviews) ? reviewResponse.reviews : [];
      state.findingReviewDisagreements = Array.isArray(reviewResponse?.disagreements) ? reviewResponse.disagreements : [];
      seedFusionFromHistory(state.reports);
      renderReports();
      const contextFailures = context.flatMap((entry, index) => {
        if (entry.status !== "rejected") return [];
        const section = ["evidence register", "chain of custody", "examiner review history"][index];
        const reason = entry.reason?.message || "the request failed";
        return [`${section}: ${reason}`];
      });
      const contextMessage = contextFailures.length
        ? `Analysis history loaded, but ${contextFailures.join("; ")}.`
        : "";
      showMessage(byId("reportsMessage"), contextMessage, contextFailures.length ? "error" : "success");
    } catch (error) {
      if (requestId === state.reportsRequestId && !quiet) showMessage(byId("reportsMessage"), error.message || "Could not retrieve case reports.", "error");
    } finally {
      if (requestId === state.reportsRequestId) {
        state.reportsBusy = false;
        state.reportsLoadingCaseId = "";
        syncRefreshButtons();
      }
    }
  }

  async function clearCaseAnalysisHistory(caseRecord, button = null) {
    const linkedOutputs = state.forensicEvidence.filter((item) => item?.analysis_id || item?.forensic_result).length;
    if (!canManageCase(caseRecord) || (!state.reports.length && !linkedOutputs) || button?.disabled) return;
    const confirmed = window.confirm(
      `Clear ${state.reports.length} live analysis record(s) and linked outputs from ${caseRecord.case_number}? Original evidence, generated report snapshots, derived artifact files, and custody/audit history will remain preserved.`,
    );
    if (!confirmed || selectedCaseId() !== caseRecord.id) return;
    if (button) button.disabled = true;
    try {
      const response = await apiJSON(`${API.reports}/case/${encodeURIComponent(caseRecord.id)}`, { method: "DELETE" });
      const deleted = Number(response?.deleted_analysis_count) || 0;
      const clearedOutputs = Number(response?.cleared_evidence_output_count) || 0;
      state.fusionReport = null;
      state.lastAutoFusionKey = "";
      state.reports = [];
      state.forensicEvidence = state.forensicEvidence.map((item) => ({
        ...item,
        analysis_id: null,
        analyzed_at: null,
        normalized_result_json: null,
        forensic_result: null,
        status: "PRESERVED",
      }));
      seedFusionFromHistory([]);
      if (state.activeCase?.id === caseRecord.id) state.activeCase.analysis_count = 0;
      state.cases = state.cases.map((item) => item.id === caseRecord.id ? { ...item, analysis_count: 0 } : item);
      await loadReports(caseRecord.id, { quiet: true });
      renderCases();
      showMessage(
        byId("reportsMessage"),
        `${deleted} live analysis record(s) and ${clearedOutputs} structured evidence output(s) cleared. Original evidence, report snapshots, derived artifacts, and custody/audit history remain preserved.`,
        "success",
      );
    } catch (error) {
      showMessage(byId("reportsMessage"), error.message || "Could not clear analysis history.", "error");
      if (button) button.disabled = false;
    }
  }

  function seedFusionFromHistory(analyses) {
    state.fusionSession = Object.fromEntries(MODALITY_KEYS.map((key) => [key, null]));
    for (const analysis of analyses) {
      const type = typeof analysis.analysis_type === "string" ? analysis.analysis_type.toUpperCase() : "";
      if (MODALITY_KEYS.includes(type) && !state.fusionSession[type]) state.fusionSession[type] = analysis;
    }
    renderFusionAvailability();
  }

  function renderReports() {
    const mount = byId("reportsMount");
    if (!mount) return;
    mount.replaceChildren();
    const toolbar = element("div", "reports-toolbar");
    const active = state.activeCase;
    const meta = element("div", "active-case-copy");
    meta.append(
      element("span", "eyebrow", "ANALYSIS HISTORY"),
      element("strong", "", active ? `${safeText(active.case_number)} · ${safeText(active.title)}` : "Select an active case"),
      element("small", "", active ? `${state.reports.length} records returned by the case report endpoint` : "Case history and fusion need an active investigation case."),
    );
    const refresh = actionButton("Refresh history", "button button-quiet", () => loadReports());
    refresh.id = "refreshReportsButton";
    refresh.disabled = state.reportsBusy || !active;
    const toolbarActions = element("div", "report-toolbar-actions");
    toolbarActions.append(refresh);
    if (active && canManageCase(active)) {
      const clearHistory = actionButton("Clear analysis history", "button button-danger", () => clearCaseAnalysisHistory(active, clearHistory));
      clearHistory.id = "clearCaseHistoryButton";
      const hasLinkedOutputs = state.forensicEvidence.some((item) => item?.analysis_id || item?.forensic_result);
      clearHistory.disabled = state.reportsBusy || (!state.reports.length && !hasLinkedOutputs);
      clearHistory.title = "Remove live analysis records while retaining original evidence, report snapshots, derived artifacts, and custody history.";
      toolbarActions.append(clearHistory);
    }
    toolbar.append(meta, toolbarActions);
    mount.append(toolbar);
    const message = element("p", "message");
    message.id = "reportsMessage";
    message.setAttribute("role", "status");
    message.hidden = true;
    mount.append(message);

    if (!active) {
      mount.append(element("div", "empty-state compact-empty", "Choose a case from the Cases tab to view its saved analyses."));
    } else if (!state.reports.length) {
      mount.append(element("div", "empty-state compact-empty", "No saved analysis records were returned for this case."));
    } else {
      const list = element("div", "history-list");
      for (const item of state.reports) list.append(renderHistoryItem(item));
      mount.append(list);
    }
    if (active) {
      mount.append(renderEvidenceRegister());
      mount.append(renderExaminerReview());
      mount.append(renderCustodyChain());
      mount.append(renderForensicReportBuilder());
    }
    const fusion = buildFusionPanel();
    mount.append(fusion);
    renderFusionAvailability();
    if (state.fusionReport) renderFusionResult(state.fusionReport);
    syncRefreshButtons();
  }

  function renderEvidenceRegister() {
    const section = element("section", "forensic-panel");
    section.append(
      element("span", "eyebrow", "PRESERVED EVIDENCE"),
      element("h3", "", "Evidence register"),
      element("p", "muted-text", "Each upload has a SHA-256-preserved original and a separate analysis result. Clearing live history removes result entries; source files, generated reports, derived artifacts, and custody records stay preserved."),
    );
    if (!state.forensicEvidence.length) {
      section.append(element("div", "compact-empty", "No preserved evidence records are available for this case."));
      return section;
    }
    const list = element("div", "evidence-register-list");
    for (const item of state.forensicEvidence) {
      const row = element("article", "evidence-register-item");
      const details = element("div", "evidence-register-copy");
      details.append(
        element("span", "pill", safeText(item.modality, "EVIDENCE")),
        element("strong", "", safeText(item.original_filename, "Unnamed evidence")),
        element("small", "", `${safeText(item.evidence_id)} · ${formatBytes(item.size_bytes)} · ${safeText(item.mime_type, "MIME not identified")} · ${safeText(item.status)}`),
      );
      const hash = element("code", "history-hash", safeText(item.sha256, "Hash not reported"));
      hash.title = safeText(item.sha256, "");
      const integrity = item.forensic_result?.integrity?.status || "NOT_CHECKED";
      const fact = element("small", integrity === "VERIFIED" ? "integrity-verified" : "integrity-pending", `Analysis-time SHA-256 check: ${integrity}`);
      details.append(hash, fact);
      row.append(details);
      if (item.modality !== "URL") {
        const download = actionButton("Download preserved original", "button button-quiet button-small", async () => {
          try {
            await downloadProtectedFile(`${API.forensic}/evidence/${encodeURIComponent(item.evidence_id)}/download`, item.original_filename || "evidence.bin");
            await loadReports(selectedCaseId(), { quiet: true });
          } catch (error) {
            showMessage(byId("reportsMessage"), error.message || "Could not retrieve preserved evidence.", "error");
          }
        });
        row.append(download);
      } else {
        row.append(element("small", "muted-text", "URL reference · no file download"));
      }
      list.append(row);
    }
    section.append(list);
    return section;
  }

  function renderExaminerReview() {
    const active = state.activeCase;
    const section = element("section", "forensic-panel examiner-review-panel");
    section.append(
      element("span", "eyebrow", "EXAMINER REVIEW WORKFLOW"),
      element("h3", "", "Review stored AI findings"),
      element("p", "muted-text", "Accept, reject, or correct an individual recorded finding with a written rationale. Each decision is saved as a separate reviewer record; the original AI finding is preserved."),
    );
    if (state.findingReviewDisagreements.length) {
      section.append(element("p", "review-disagreement-banner", `${state.findingReviewDisagreements.length} finding(s) have differing latest reviewer decisions. Review the history below; no opinion is overwritten.`));
    }
    const findings = [];
    for (const evidence of state.forensicEvidence) {
      const rows = evidence?.forensic_result?.findings;
      if (!Array.isArray(rows)) continue;
      for (const finding of rows) {
        if (finding && typeof finding === "object" && finding.finding_id) findings.push({ evidence, finding });
      }
    }
    const reviewKey = (evidenceId, findingId) => `${evidenceId}:${findingId}`;
    const reviewsByFinding = new Map();
    for (const review of state.findingReviews) {
      const key = reviewKey(review.evidence_id, review.finding_id);
      if (!reviewsByFinding.has(key)) reviewsByFinding.set(key, []);
      reviewsByFinding.get(key).push(review);
    }
    if (!findings.length && !state.findingReviews.length) {
      section.append(element("div", "compact-empty", "No stored normalized findings are available for this case yet."));
      return section;
    }
    const list = element("div", "examiner-finding-list");
    for (const [findingIndex, { evidence, finding }] of findings.entries()) {
      const evidenceId = String(evidence.evidence_id || "");
      const key = reviewKey(evidenceId, finding.finding_id);
      const history = reviewsByFinding.get(key) || [];
      const latestByReviewer = new Map();
      for (const review of history) latestByReviewer.set(review.reviewer_user_id || review.reviewer_username, review);
      const decisions = new Set([...latestByReviewer.values()].map((review) => review.decision));
      const card = element("article", "examiner-finding-card");
      const head = element("header", "examiner-finding-head");
      head.append(
        element("span", "pill", safeText(finding.effect, "FINDING")),
        element("strong", "", safeText(finding.finding_id)),
        element("small", "", `${safeText(evidence.original_filename)} · ${evidenceId}`),
      );
      if (decisions.size > 1) head.append(element("span", "review-disagreement-pill", "REVIEWER DISAGREEMENT"));
      card.append(head, element("p", "examiner-finding-observation", safeText(finding.observation || finding.description, "Observation not reported.")));
      if (finding.interpretation) card.append(element("p", "muted-text", safeText(finding.interpretation)));
      if (history.length) {
        const details = element("details", "examiner-review-history");
        details.append(element("summary", "", `Review history · ${history.length} record(s)`));
        const historyList = element("ol", "examiner-review-events");
        for (const review of [...history].reverse()) {
          const row = element("li", "examiner-review-event");
          row.append(
            element("strong", "", `${safeText(review.decision)} · ${safeText(review.reviewer_username)}`),
            element("small", "", `${formatDate(review.created_at)} · ${review.integrity_valid ? "review hash valid" : "review integrity issue"}`),
            element("p", "", safeText(review.rationale)),
          );
          if (review.corrected_text) row.append(element("p", "", `Examiner correction: ${safeText(review.corrected_text)}`));
          historyList.append(row);
        }
        details.append(historyList);
        card.append(details);
      }
      if (canReviewFindings(active) && !active?.archived_at) {
        const form = element("form", "examiner-review-form");
        const decisionLabel = element("label", "field-label", "Decision");
        const decision = element("select", "text-input");
        for (const [value, label] of [["ACCEPTED", "Accept this finding"], ["REJECTED", "Reject this finding"], ["CORRECTED", "Correct this finding"]]) {
          const option = element("option", "", label);
          option.value = value;
          decision.append(option);
        }
        decisionLabel.htmlFor = `review-decision-${findingIndex}`;
        decision.id = decisionLabel.htmlFor;
        const rationaleLabel = element("label", "field-label", "Examiner rationale (required)");
        const rationale = element("textarea", "text-input examiner-review-rationale");
        rationale.required = true;
        rationale.minLength = 8;
        rationale.maxLength = 8000;
        rationaleLabel.htmlFor = `review-rationale-${findingIndex}`;
        rationale.id = rationaleLabel.htmlFor;
        rationale.placeholder = "Record the basis, evidence reviewed, and any limitations.";
        const correctionWrap = element("div", "examiner-correction-wrap");
        const correctionLabel = element("label", "field-label", "Corrected finding text (required for correction)");
        const correction = element("textarea", "text-input examiner-review-rationale");
        correction.maxLength = 4000;
        correctionLabel.htmlFor = `review-correction-${findingIndex}`;
        correction.id = correctionLabel.htmlFor;
        correction.placeholder = "Write the corrected observation. The AI finding remains unchanged.";
        correctionWrap.append(correctionLabel, correction);
        correctionWrap.hidden = true;
        decision.addEventListener("change", () => {
          correctionWrap.hidden = decision.value !== "CORRECTED";
          correction.required = decision.value === "CORRECTED";
        });
        const status = element("p", "message examiner-review-status");
        status.setAttribute("role", "status");
        status.hidden = true;
        const submit = element("button", "button button-quiet button-small", "Save examiner review");
        submit.type = "submit";
        form.append(decisionLabel, decision, correctionWrap, rationaleLabel, rationale, submit, status);
        form.addEventListener("submit", async (event) => {
          event.preventDefault();
          if (submit.disabled) return;
          submit.disabled = true;
          try {
            await apiJSON(`${API.forensic}/evidence/${encodeURIComponent(evidenceId)}/reviews`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                finding_id: finding.finding_id,
                decision: decision.value,
                rationale: rationale.value,
                corrected_text: decision.value === "CORRECTED" ? correction.value : null,
              }),
            });
            await loadReports(active.id, { quiet: true });
            showMessage(byId("reportsMessage"), "Examiner review saved as a separate history record. The original AI finding is unchanged.", "success");
          } catch (error) {
            showMessage(status, error.message || "Could not save the examiner review.", "error");
          } finally {
            submit.disabled = false;
          }
        });
        card.append(form);
      } else if (active && !active?.archived_at && !canReviewFindings(active)) {
        card.append(element("small", "muted-text", "This account has read-only case access; an owner or analyst can record a review."));
      }
      list.append(card);
    }
    if (state.findingReviews.length && !findings.length) {
      section.append(element("p", "muted-text", "Prior reviews remain preserved after live analysis history was cleared. The original finding snapshots are available in the review history and exported case package."));
      for (const review of [...state.findingReviews].reverse()) {
        const archived = element("article", "examiner-finding-card examiner-finding-archived");
        const head = element("header", "examiner-finding-head");
        head.append(
          element("span", "pill", safeText(review.decision)),
          element("strong", "", safeText(review.finding_id)),
          element("small", "", `${safeText(review.reviewer_username)} · ${formatDate(review.created_at)} · prior evidence ${safeText(review.evidence_id)}`),
        );
        const snapshot = review.original_finding || {};
        archived.append(head, element("p", "examiner-finding-observation", safeText(snapshot.observation || snapshot.description || "Original finding text not reported.")));
        archived.append(element("p", "", `Rationale: ${safeText(review.rationale)}`));
        if (review.corrected_text) archived.append(element("p", "", `Examiner correction: ${safeText(review.corrected_text)}`));
        archived.append(element("small", "muted-text", review.integrity_valid ? `Review hash: ${safeText(review.review_hash)}` : "Review record hash integrity issue."));
        list.append(archived);
      }
    }
    section.append(list);
    return section;
  }

  function renderCustodyChain() {
    const section = element("section", "forensic-panel");
    const heading = element("div", "custody-heading");
    const title = element("div", "custody-title");
    title.append(element("span", "eyebrow", "TAMPER-EVIDENT AUDIT"), element("h3", "", "Chain of custody"));
    const verified = state.custodyVerification?.valid === true;
    const statusText = state.custodyVerification
      ? `${verified ? "CHAIN VALID" : "INTEGRITY ISSUE"} · ${state.custodyVerification.event_count} events checked`
      : "Verification has not run";
    heading.append(title, element("span", verified ? "chain-status is-valid" : "chain-status", statusText));
    const controls = element("div", "custody-controls");
    const verify = actionButton("Verify chain", "button button-quiet", () => verifyCustodyChain());
    verify.disabled = state.forensicBusy;
    controls.append(verify);
    section.append(heading, element("p", "muted-text", "Hash chaining detects edits, sequence gaps, and reordering within the saved database snapshot. A separately stored checkpoint is needed to detect removal of the final event."), controls);
    if (!state.custodyEvents.length) {
      section.append(element("div", "compact-empty", "No custody events are available for this case."));
      return section;
    }
    const list = element("ol", "custody-event-list");
    for (const event of [...state.custodyEvents].reverse()) {
      const row = element("li", "custody-event");
      const main = element("div", "custody-event-main");
      main.append(
        element("strong", "", `${String(event.sequence_no).padStart(3, "0")} · ${safeText(event.action)}`),
        element("small", "", `${safeText(event.actor_name, "SYSTEM/UNKNOWN")} · ${formatDate(event.timestamp)}`),
      );
      const hashes = element("details", "custody-hashes");
      hashes.append(element("summary", "", "Event hash"));
      appendReportValue(hashes, "SHA-256", event.event_hash);
      appendReportValue(hashes, "Previous event hash", event.previous_event_hash);
      if (event.evidence_id) appendReportValue(hashes, "Evidence ID", event.evidence_id);
      if (event.details) appendReportValue(hashes, "Event details", event.details);
      row.append(main, hashes);
      list.append(row);
    }
    section.append(list);
    return section;
  }

  function renderForensicReportBuilder() {
    const active = state.activeCase;
    const section = element("section", "forensic-panel report-builder");
    section.append(
      element("span", "eyebrow", "CASE EXPORT"),
      element("h3", "", "Generate forensic report"),
      element("p", "muted-text", "The report contains normalized findings, source model outputs, integrity checks, chain snapshot, model validation context, uncertainty, and limitations. An assessment is included only with an analyst interpretation."),
    );
    const form = element("div", "report-review-form");
    const assessmentLabel = element("label", "field-label", "Analyst assessment");
    assessmentLabel.htmlFor = "forensicAssessmentInput";
    const assessment = element("select", "text-input");
    assessment.id = "forensicAssessmentInput";
    for (const [value, label] of [
      ["INCONCLUSIVE", "Inconclusive (default)"],
      ["INSUFFICIENT_EVIDENCE", "Insufficient evidence"],
      ["NO_SIGNIFICANT_INDICATORS", "No significant indicators observed"],
      ["CONSISTENT_WITH_AUTHENTIC", "Consistent with authentic source (analyst assessment)"],
      ["SUSPICIOUS_INDICATORS", "Suspicious indicators observed"],
      ["LIKELY_MANIPULATED", "Likely manipulated (analyst assessment)"],
    ]) {
      const option = element("option", "", label);
      option.value = value;
      assessment.append(option);
    }
    const interpretationLabel = element("label", "field-label", "Analyst interpretation / basis");
    interpretationLabel.htmlFor = "forensicInterpretationInput";
    const interpretation = element("textarea", "text-input report-interpretation");
    interpretation.id = "forensicInterpretationInput";
    interpretation.maxLength = 12000;
    interpretation.placeholder = "Describe the observed basis, uncertainties, and any independent corroboration. Leave blank to keep the report inconclusive.";
    form.append(assessmentLabel, assessment, interpretationLabel, interpretation);
    const controls = element("div", "report-export-controls");
    const includeOriginalsLabel = element("label", "case-bundle-originals-option");
    const includeOriginals = element("input");
    includeOriginals.type = "checkbox";
    includeOriginals.id = "includeOriginalEvidenceInBundle";
    includeOriginalsLabel.append(includeOriginals, element("span", "", "Include verified original evidence files (may be large and sensitive)"));
    const bundleButton = actionButton("Download case evidence package", "button button-quiet", () => exportCasePackage(active, includeOriginals.checked, bundleButton));
    bundleButton.disabled = state.forensicBusy || !active;
    controls.append(includeOriginalsLabel, bundleButton);
    const generate = actionButton(state.forensicBusy ? "Generating…" : "Generate report snapshot", "button button-primary", () => generateForensicReport());
    generate.disabled = state.forensicBusy;
    controls.append(generate);
    if (state.forensicReport && state.forensicReportCaseId === selectedCaseId()) {
      const report = state.forensicReport.report || {};
      controls.append(element("span", "report-id", `${safeText(report.report_id)} · ${formatDate(report.generated_at)}`));
      controls.append(actionButton("Download PDF", "button button-quiet", () => exportForensicReport("pdf")));
      controls.append(actionButton("Download review PDF", "button button-quiet", () => exportForensicReport("pdf", "summary")));
      controls.append(actionButton("Download JSON", "button button-quiet", () => exportForensicReport("json")));
      controls.append(actionButton("Download HTML", "button button-quiet", () => exportForensicReport("html")));
    }
    section.append(form, controls);
    return section;
  }

  function formatBytes(value) {
    const bytes = Number(value);
    if (!Number.isFinite(bytes) || bytes < 0) return "size unavailable";
    if (bytes < 1024) return `${bytes} B`;
    const units = ["KB", "MB", "GB", "TB"];
    let size = bytes / 1024;
    let unit = 0;
    while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit += 1; }
    return `${size.toFixed(1)} ${units[unit]}`;
  }

  async function verifyCustodyChain() {
    const caseId = selectedCaseId();
    if (!caseId || state.forensicBusy) return;
    state.forensicBusy = true;
    try {
      const response = await apiJSON(`${API.forensic}/cases/${encodeURIComponent(caseId)}/chain/verify`);
      state.custodyVerification = response?.verification || null;
      await loadReports(caseId, { quiet: true });
      showMessage(byId("reportsMessage"), state.custodyVerification?.valid ? "Custody event hashes and sequence links verified for the returned database snapshot." : "The custody snapshot contains integrity problems. Review the chain verification details.", state.custodyVerification?.valid ? "success" : "error");
    } catch (error) {
      showMessage(byId("reportsMessage"), error.message || "Could not verify the custody chain.", "error");
    } finally {
      state.forensicBusy = false;
      renderReports();
    }
  }

  async function generateForensicReport() {
    const caseId = selectedCaseId();
    if (!caseId || state.forensicBusy) return;
    state.forensicBusy = true;
    try {
      const assessment = byId("forensicAssessmentInput")?.value || "INCONCLUSIVE";
      const interpretation = byId("forensicInterpretationInput")?.value || "";
      const response = await apiJSON(`${API.reports}/case/${encodeURIComponent(caseId)}/forensic`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ assessment, interpretation }),
      });
      state.forensicReport = response;
      state.forensicReportCaseId = caseId;
      await loadReports(caseId, { quiet: true });
      showMessage(byId("reportsMessage"), `Forensic report ${safeText(response?.report?.report_id)} generated.`, "success");
    } catch (error) {
      showMessage(byId("reportsMessage"), error.message || "Could not generate the forensic report.", "error");
    } finally {
      state.forensicBusy = false;
      renderReports();
    }
  }

  async function exportForensicReport(format, view = "full") {
    const report = state.forensicReport?.report;
    if (!report?.report_id) return;
    const extension = ["pdf", "json", "html"].includes(format) ? format : "json";
    try {
      const suffix = extension === "pdf" && view === "summary" ? "?view=summary" : "";
      const filename = extension === "pdf" && view === "summary" ? `${report.report_id}-summary.pdf` : `${report.report_id}.${extension}`;
      await downloadProtectedFile(`${API.reports}/${encodeURIComponent(report.report_id)}/forensic.${extension}${suffix}`, filename);
      await loadReports(selectedCaseId(), { quiet: true });
    } catch (error) {
      showMessage(byId("reportsMessage"), error.message || `Could not export the ${extension.toUpperCase()} report.`, "error");
    }
  }

  async function exportCasePackage(caseRecord, includeOriginals, button) {
    if (!caseRecord?.id || state.forensicBusy || selectedCaseId() !== caseRecord.id) return;
    state.forensicBusy = true;
    if (button) {
      button.disabled = true;
      button.textContent = "Preparing case package…";
    }
    try {
      const include = includeOriginals ? "?include_originals=true" : "";
      await downloadProtectedFile(
        `${API.forensic}/cases/${encodeURIComponent(caseRecord.id)}/export.zip${include}`,
        `${caseRecord.case_number}-evidence-package.zip`,
      );
      await loadReports(caseRecord.id, { quiet: true });
      showMessage(byId("reportsMessage"), includeOriginals
        ? "Case package downloaded with verified original evidence files."
        : "Case package downloaded without original evidence files.", "success");
    } catch (error) {
      showMessage(byId("reportsMessage"), error.message || "Could not export the case package.", "error");
    } finally {
      state.forensicBusy = false;
      renderReports();
    }
  }

  function renderHistoryItem(item) {
    const row = element("article", "history-item");
    const main = element("div", "history-main");
    main.append(
      element("span", "pill", safeText(item.analysis_type, "ANALYSIS")),
      element("strong", "", safeText(item.filename, "Unnamed analysis")),
      element("small", "", safeText(item.prediction, "Prediction not reported")),
    );
    const facts = element("div", "history-facts");
    const modality = String(item.analysis_type || "").toUpperCase();
    const isPrototypeClassifier = ["IMAGE", "VIDEO", "AUDIO"].includes(modality);
    const numericScore = Number(item.risk_score);
    const hasScore = item.risk_score !== null && item.risk_score !== undefined && Number.isFinite(numericScore);
    const rawProbability = Number(item.raw_model_probability);
    const hasRawProbability = item.raw_model_probability !== null && item.raw_model_probability !== undefined && Number.isFinite(rawProbability);
    const calibratedProbability = Number(item.calibrated_probability);
    const hasCalibratedProbability = item.calibrated_probability !== null && item.calibrated_probability !== undefined && Number.isFinite(calibratedProbability);
    const scoreLabel = isPrototypeClassifier
      ? (hasCalibratedProbability
        ? `Calibrated fake probability ${formatProbability(calibratedProbability)}`
        : hasRawProbability ? `Raw model fake score ${formatProbability(rawProbability)}` : (hasScore ? `Recorded model score ${formatScore(numericScore)}` : "Raw model score —"))
      : (hasScore ? `Heuristic score ${formatScore(numericScore)}` : "Heuristic score —");
    const calibrationStatus = String(item.calibration_status || (isPrototypeClassifier ? "NOT_CONFIGURED" : "NOT_REPORTED"));
    const levelLabel = isPrototypeClassifier
      ? `${calibrationStatus} · ${safeText(item.calibration_reason, "No evaluated modality-specific calibration is available.")}`
      : safeText(item.risk_level, "Level —");
    facts.append(
      element("span", "", scoreLabel),
      element("span", "", levelLabel),
      element("span", "", formatDate(item.created_at)),
    );
    row.append(main, facts);
    if (item.sha256) {
      const digest = element("code", "history-hash", item.sha256);
      digest.title = item.sha256;
      row.append(digest);
    }
    return row;
  }

  function buildFusionPanel() {
    const panel = element("section", "fusion-panel");
    const head = element("div", "fusion-heading");
    head.append(
      element("div", "eyebrow", "CROSS-MODAL FUSION"),
      element("h3", "", "Combine case evidence"),
      element("p", "", "Each modality score stays separate. The backend correlates only explicitly categorized indicators and does not calculate a combined suspicion score."),
    );
    const availability = element("div", "fusion-modalities");
    availability.id = "fusionAvailability";
    const controls = element("div", "fusion-controls");
    const caseButton = actionButton("Run case-aware fusion", "button button-primary", () => runCaseFusion());
    caseButton.id = "runCaseFusionButton";
    const localButton = actionButton("Fuse current session", "button button-quiet", () => runDirectFusion());
    localButton.id = "runDirectFusionButton";
    const clear = actionButton("Clear fusion view", "button button-quiet", () => resetFusionSession(true));
    controls.append(caseButton, localButton, clear);
    const message = element("p", "message");
    message.id = "fusionMessage";
    message.setAttribute("role", "status");
    message.hidden = true;
    const result = element("div", "fusion-result");
    result.id = "fusionResultMount";
    panel.append(head, availability, controls, message, result);
    return panel;
  }

  function availableModalities() {
    return MODALITY_KEYS.filter((key) => state.fusionSession[key]);
  }

  function renderFusionAvailability() {
    const mount = byId("fusionAvailability");
    if (!mount) return;
    mount.replaceChildren();
    for (const key of MODALITY_KEYS) {
      const chip = element("span", state.fusionSession[key] ? "modality-chip is-ready" : "modality-chip", key);
      chip.append(element("small", "", state.fusionSession[key] ? "AVAILABLE" : "WAITING"));
      mount.append(chip);
    }
    const caseButton = byId("runCaseFusionButton");
    if (caseButton) caseButton.disabled = !selectedCaseId() || !availableModalities().length || state.fusionRequestInProgress;
    const localButton = byId("runDirectFusionButton");
    if (localButton) localButton.disabled = !availableModalities().length || state.fusionRequestInProgress;
  }

  async function runCaseFusion({ automatic = false } = {}) {
    const caseId = selectedCaseId();
    if (!caseId || state.fusionRequestInProgress) return;
    if (!availableModalities().length) {
      showMessage(byId("fusionMessage"), "No supported analysis modalities are available for this case yet.", "error");
      return;
    }
    state.fusionRequestInProgress = true;
    const requestId = ++state.fusionRequestId;
    const requestToken = state.token;
    showMessage(byId("fusionMessage"), "RUNNING CASE-AWARE CROSS-MODAL FUSION…", "success");
    renderFusionAvailability();
    try {
      const response = await apiJSON(CASE_FUSION_URL(caseId), { method: "POST" });
      if (requestId !== state.fusionRequestId || requestToken !== state.token || selectedCaseId() !== caseId) return;
      const report = response?.fusion_report && typeof response.fusion_report === "object"
        ? response.fusion_report
        : unwrapReport(response);
      state.fusionReport = { response, report, kind: "CASE" };
      renderFusionResult(state.fusionReport);
      showMessage(byId("fusionMessage"), safeText(response?.message, "Case-aware fusion completed."), "success");
      await Promise.allSettled([loadCases({ quiet: true }), loadReports(caseId, { quiet: true })]);
    } catch (error) {
      if (requestId !== state.fusionRequestId || requestToken !== state.token) return;
      state.fusionReport = null;
      renderFusionResult(null);
      showMessage(byId("fusionMessage"), `${automatic ? "Automatic fusion" : "Fusion"} could not complete: ${error.message}`, "error");
    } finally {
      if (requestId === state.fusionRequestId) {
        state.fusionRequestInProgress = false;
        renderFusionAvailability();
      }
    }
  }

  async function runDirectFusion() {
    if (state.fusionRequestInProgress) return;
    const modalities = availableModalities();
    if (!modalities.length) return;
    const body = {};
    for (const key of modalities) body[key.toLocaleLowerCase()] = state.fusionSession[key];
    state.fusionRequestInProgress = true;
    const requestId = ++state.fusionRequestId;
    const requestToken = state.token;
    showMessage(byId("fusionMessage"), "Submitting available modality results to fusion…", "success");
    renderFusionAvailability();
    try {
      const response = await apiJSON(API.fusion, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (requestId !== state.fusionRequestId || requestToken !== state.token) return;
      const report = response?.fusion_report && typeof response.fusion_report === "object"
        ? response.fusion_report
        : unwrapReport(response);
      state.fusionReport = { response, report, kind: "SESSION" };
      renderFusionResult(state.fusionReport);
      showMessage(byId("fusionMessage"), "Session fusion returned successfully.", "success");
    } catch (error) {
      if (requestId !== state.fusionRequestId || requestToken !== state.token) return;
      showMessage(byId("fusionMessage"), error.message || "Session fusion failed.", "error");
    } finally {
      if (requestId === state.fusionRequestId) {
        state.fusionRequestInProgress = false;
        renderFusionAvailability();
      }
    }
  }

  function renderFusionResult(result) {
    const mount = byId("fusionResultMount");
    if (!mount) return;
    mount.replaceChildren();
    if (!result) return;
    const report = asRecord(result.report);
    const response = asRecord(result.response);
    const metrics = element("div", "result-metrics fusion-metrics");
    addMetric(metrics, "Assessment", firstValue(report, ["overall_assessment", "assessment", "prediction"]));
    addMetric(metrics, "Combined suspicion score", report.combined_suspicion_score === null ? "Not calculated" : firstValue(report, ["combined_suspicion_score", "overall_risk_score"]));
    const modalitiesUsed = firstValue(report, ["modalities_analyzed", "modalities_used", "modality_count"]);
    addMetric(metrics, "Modalities analyzed", Array.isArray(modalitiesUsed) ? `${modalitiesUsed.length} · ${modalitiesUsed.join(", ")}` : modalitiesUsed);
    addMetric(metrics, "Fusion method", firstValue(report, ["fusion_method", "method"]));
    addMetric(metrics, "Fusion version", firstValue(report, ["fusion_version", "version"]));
    const calibrated = firstValue(report, ["calibrated", "is_calibrated"]);
    addMetric(metrics, "Calibration", typeof calibrated === "boolean" ? (calibrated ? "CALIBRATED" : "NOT CALIBRATED") : calibrated);
    addMetric(metrics, "Coverage", firstValue(report, ["coverage_percentage", "coverage_percent", "coverage"]));
    const section = element("section", "fusion-result-card");
    section.append(element("div", "eyebrow", `${result.kind} FUSION RESPONSE`), metrics);
    const detail = element("details", "report-nested fusion-details");
    detail.open = true;
    detail.append(element("summary", "", "Modality contributions, limitations and full report"));
    appendReportValue(detail, "Fusion report", report);
    if (response.fusion_analysis) appendReportValue(detail, "Persisted fusion analysis", response.fusion_analysis);
    section.append(detail);
    mount.append(section);
  }

  function resetFusionSession(showNotice = false) {
    state.fusionRequestId += 1;
    state.fusionRequestInProgress = false;
    state.fusionSession = Object.fromEntries(MODALITY_KEYS.map((key) => [key, null]));
    state.fusionReport = null;
    state.fusionMessage = "";
    state.lastAutoFusionKey = "";
    const result = byId("fusionResultMount");
    result?.replaceChildren();
    showMessage(byId("fusionMessage"), showNotice ? "The fusion view was cleared. Saved case analyses remain in report history." : "");
    renderFusionAvailability();
  }

  async function autoFuseAfterAnalysis(result) {
    const caseId = result.caseId;
    const analysisId = result.payload.analysis_id || result.receivedAt;
    const key = `${caseId}:${analysisId}`;
    if (!caseId || selectedCaseId() !== caseId || key === state.lastAutoFusionKey) return;
    state.lastAutoFusionKey = key;
    await runCaseFusion({ automatic: true });
  }

  function switchWorkspace(panelId) {
    for (const id of ["chatPanel", "automationPanel", "liveShieldPanel", "casesPanel", "analysisPanel", "reportsPanel", "labPanel"]) {
      const panel = byId(id);
      if (panel) panel.hidden = id !== panelId;
    }
    const main = document.querySelector(".main-content");
    const casesView = byId("casesView");
    main?.classList.toggle("chat-mode", panelId === "chatPanel");
    casesView?.classList.toggle("chat-active", panelId === "chatPanel");
    for (const button of document.querySelectorAll(".workspace-tab")) {
      const active = button.dataset.panel === panelId;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-current", active ? "page" : "false");
    }
    if (panelId === "reportsPanel" && selectedCaseId()) void loadReports();
    if (panelId === "chatPanel") void chatUI.load();
    if (panelId === "automationPanel") void automationUI.load();
    if (panelId === "liveShieldPanel") void liveShieldUI.load();
    if (panelId === "labPanel") void automationUI.loadLab();
    if (panelId === "analysisPanel") {
      updateAnalyzeButton();
      void loadCalibrationStatus();
    }
  }

  function initializeEvents() {
    byId("loginForm")?.addEventListener("submit", (event) => handleAuthSubmit(event, false));
    byId("registerForm")?.addEventListener("submit", (event) => handleAuthSubmit(event, true));
    byId("showRegisterButton")?.addEventListener("click", () => toggleRegister(true));
    byId("showLoginButton")?.addEventListener("click", () => toggleRegister(false));
    byId("logoutButton")?.addEventListener("click", () => signOut());
    byId("newCaseButton")?.addEventListener("click", () => showCaseEditor());
    byId("refreshCasesButton")?.addEventListener("click", () => { void loadCases().catch(() => {}); });
    byId("caseSearch")?.addEventListener("input", (event) => {
      state.caseQuery = event.currentTarget.value || "";
      renderCases();
    });
    byId("showArchivedCases")?.addEventListener("change", (event) => {
      state.showArchivedCases = Boolean(event.currentTarget.checked);
      void loadCases().catch(() => {});
    });
    for (const button of document.querySelectorAll(".workspace-tab")) {
      button.addEventListener("click", () => switchWorkspace(button.dataset.panel));
    }
  }

  function toggleRegister(show) {
    const registerForm = byId("registerForm");
    const loginForm = byId("loginForm");
    const showButton = byId("showRegisterButton");
    if (registerForm) registerForm.hidden = !show;
    if (loginForm) loginForm.hidden = show;
    if (showButton) showButton.hidden = show;
    showMessage(byId("registerMessage"), "");
    showMessage(byId("loginMessage"), "");
    (show ? byId("registerUsername") : byId("loginUsername"))?.focus();
  }

  async function handleAuthSubmit(event, isRegister) {
    event.preventDefault();
    if (state.authBusy) return;
    const username = (byId(isRegister ? "registerUsername" : "loginUsername")?.value || "").trim();
    const password = byId(isRegister ? "registerPassword" : "loginPassword")?.value || "";
    const email = (byId("registerEmail")?.value || "").trim();
    const message = byId(isRegister ? "registerMessage" : "loginMessage");
    const button = byId(isRegister ? "registerButton" : "loginButton");
    if (!username || !password || (isRegister && !email)) {
      showMessage(message, "Complete all required fields.", "error");
      return;
    }
    if (isRegister && username.length < 3) {
      showMessage(message, "Username must contain at least 3 characters.", "error");
      return;
    }
    if (isRegister && (password.length < 12 || password.length > 128)) {
      showMessage(message, "Password must contain between 12 and 128 characters.", "error");
      return;
    }
    state.authBusy = true;
    if (button) button.disabled = true;
    showMessage(message, isRegister ? "Creating examiner account…" : "Authenticating analyst…", "success");
    let tokenReceived = false;
    try {
      const payload = await apiJSON(isRegister ? API.register : API.login, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(isRegister ? { username, email, password } : { username, password }),
      }, { authenticated: false });
      if (!payload || typeof payload.access_token !== "string" || !payload.access_token) {
        throw new ApiError("The authentication response did not include an access token.");
      }
      state.token = payload.access_token;
      tokenReceived = true;
      for (const id of ["loginPassword", "registerPassword"]) {
        const input = byId(id);
        if (input) input.value = "";
      }
      state.analyst = {
        id: typeof payload.user_id === "string" ? payload.user_id : "",
        username: typeof payload.username === "string" ? payload.username : username,
        email: typeof payload.email === "string" ? payload.email : email,
        role: typeof payload.role === "string" ? payload.role : "",
      };
      writeStorage(STORAGE.token, state.token);
      writeStorage(STORAGE.analyst, JSON.stringify(state.analyst));
      setAuthView("casesView");
      renderAccount();
      buildAnalysisUI();
      await loadCases();
      switchWorkspace(requestedWorkspace());
      if (isRegister) toggleRegister(false);
    } catch (error) {
      if (tokenReceived) {
        if (state.token) setCasesMessage(error.message || "Signed in, but cases could not be loaded.", "error");
        return;
      }
      showMessage(message, error.status === 401 ? "Username or password is incorrect." : (error.message || "Authentication failed."), "error");
    } finally {
      state.authBusy = false;
      if (button) button.disabled = false;
    }
  }

  async function signOut() {
    let revoked = false;
    if (state.token) {
      try {
        await apiJSON(API.logout, { method: "POST" });
        revoked = true;
      } catch (_error) {
        // Clear this browser session even when the API is offline; the token also expires server-side.
      }
    }
    clearSession();
    setAuthView("loginView");
    toggleRegister(false);
    const password = byId("loginPassword");
    if (password) password.value = "";
    showMessage(byId("loginMessage"), revoked ? "You have signed out. This session was revoked on the server." : "This browser session was cleared. The server could not confirm revocation; the token expires automatically.", "success");
  }

  async function restoreSession() {
    if (state.restoring) return;
    state.token = readStorage(STORAGE.token);
    state.analyst = readStoredAnalyst();
    if (!state.token) {
      setAuthView("loginView");
      return;
    }
    state.restoring = true;
    setAuthView("checkingView");
    const title = byId("checkingTitle");
    const copy = byId("checkingMessage");
    const actions = byId("checkingActions");
    if (title) title.textContent = "Checking your session";
    if (copy) copy.textContent = "Verifying examiner access with the protected case endpoint.";
    if (actions) actions.hidden = true;
    try {
      const payload = await apiJSON(API.cases);
      state.cases = getCaseArray(payload);
      setAuthView("casesView");
      renderAccount();
      buildAnalysisUI();
      const wanted = readStorage(STORAGE.activeCase);
      state.activeCase = state.cases.find((item) => item.id === wanted) || null;
      renderCases();
      chatUI.refreshContext();
      if (state.activeCase) await loadCaseDetails(state.activeCase.id, { refreshReports: true, quiet: true });
      else renderReports();
      switchWorkspace(requestedWorkspace());
    } catch (error) {
      if (error.status === 401 || error.status === 403) return;
      if (title) title.textContent = "Session check paused";
      if (copy) copy.textContent = error.message || "Could not verify the saved session. Check the API and retry.";
      if (actions) actions.hidden = false;
      const retry = byId("retrySessionButton");
      if (retry) retry.onclick = () => { void restoreSession(); };
      const signIn = byId("useDifferentAccountButton");
      if (signIn) signIn.onclick = signOut;
    } finally {
      state.restoring = false;
    }
  }

  function initialize() {
    if (state.initialized) return;
    state.initialized = true;
    initializeEvents();
    buildAnalysisUI();
    restoreSession();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initialize, { once: true });
  } else {
    initialize();
  }
})();

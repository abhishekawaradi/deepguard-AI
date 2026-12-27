function el(tag, className = "", text = undefined) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function fmtDate(value) {
  if (!value) return "—";
  try {
    return new Date(value).toLocaleString();
  } catch {
    return String(value);
  }
}

function severityClass(severity) {
  const s = String(severity || "").toUpperCase();
  if (s === "CRITICAL" || s === "HIGH" || s === "HIGH_PRIORITY_TRIAGE") return "pill-high";
  if (s === "MODERATE" || s === "MODERATE_INVESTIGATION") return "pill-medium";
  if (s === "COMPLETED" || s === "AUTOMATED_COMPLETE" || s === "LOW") return "pill-open";
  return "";
}

function renderIocGraphSvg(graph) {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const edges = Array.isArray(graph?.edges) ? graph.edges : [];
  const wrap = el("div", "auto-graph-wrap");
  if (!nodes.length) {
    wrap.append(el("p", "auto-muted", "No IOC graph nodes recorded for this triage run yet."));
    return wrap;
  }

  const width = 760;
  const height = 340;
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("class", "auto-graph-svg");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Evidence and IOC knowledge graph");

  const centerX = width / 2;
  const centerY = height / 2;
  const root = nodes[0];
  const others = nodes.slice(1, 17);
  const positions = new Map();
  positions.set(root.id, { x: centerX, y: centerY });

  others.forEach((node, idx) => {
    const angle = (2 * Math.PI * idx) / Math.max(1, others.length) - Math.PI / 2;
    const radiusX = idx % 2 === 0 ? 265 : 185;
    const radiusY = idx % 2 === 0 ? 128 : 96;
    positions.set(node.id, {
      x: Math.round(centerX + Math.cos(angle) * radiusX),
      y: Math.round(centerY + Math.sin(angle) * radiusY),
    });
  });

  for (const edge of edges) {
    const a = positions.get(edge.source);
    const b = positions.get(edge.target);
    if (!a || !b) continue;
    const line = document.createElementNS(svgNS, "line");
    line.setAttribute("x1", String(a.x));
    line.setAttribute("y1", String(a.y));
    line.setAttribute("x2", String(b.x));
    line.setAttribute("y2", String(b.y));
    line.setAttribute("stroke", "#62645d");
    line.setAttribute("stroke-width", "1.5");
    line.setAttribute("stroke-dasharray", edge.relation === "PERCEPTUAL_HASH_SIMILARITY" ? "4 3" : "none");
    svg.appendChild(line);

    const midX = Math.round((a.x + b.x) / 2);
    const midY = Math.round((a.y + b.y) / 2);
    const rel = document.createElementNS(svgNS, "text");
    rel.setAttribute("x", String(midX));
    rel.setAttribute("y", String(midY - 4));
    rel.setAttribute("text-anchor", "middle");
    rel.setAttribute("font-size", "8");
    rel.setAttribute("fill", "#62645d");
    rel.textContent = String(edge.relation || "").replace(/_/g, " ").slice(0, 20);
    svg.appendChild(rel);
  }

  const fillFor = (node) => {
    if (node.kind === "CASE") return "#d7f56b";
    if (node.severity === "CRITICAL" || node.severity === "HIGH" || node.kind === "SPOOFED_BRAND") return "#ffb7aa";
    if (node.kind === "MITRE_ATTACK" || node.kind === "CROSS_CASE_MATCH") return "#ffd1b8";
    if (node.kind === "QR_PAYLOAD" || node.kind === "URL") return "#b4d9ff";
    return "#fffef9";
  };

  for (const node of nodes.slice(0, 17)) {
    const pos = positions.get(node.id);
    if (!pos) continue;
    const g = document.createElementNS(svgNS, "g");
    const boxW = node.kind === "CASE" ? 132 : 122;
    const boxH = 34;
    const rect = document.createElementNS(svgNS, "rect");
    rect.setAttribute("x", String(pos.x - boxW / 2));
    rect.setAttribute("y", String(pos.y - boxH / 2));
    rect.setAttribute("width", String(boxW));
    rect.setAttribute("height", String(boxH));
    rect.setAttribute("fill", fillFor(node));
    rect.setAttribute("stroke", "#171815");
    rect.setAttribute("stroke-width", node.kind === "CASE" ? "2.2" : "1.4");
    g.appendChild(rect);

    const kindText = document.createElementNS(svgNS, "text");
    kindText.setAttribute("x", String(pos.x));
    kindText.setAttribute("y", String(pos.y - 4));
    kindText.setAttribute("text-anchor", "middle");
    kindText.setAttribute("font-size", "8");
    kindText.setAttribute("font-weight", "700");
    kindText.setAttribute("fill", "#171815");
    kindText.textContent = String(node.kind || "NODE").slice(0, 18);
    g.appendChild(kindText);

    const labelText = document.createElementNS(svgNS, "text");
    labelText.setAttribute("x", String(pos.x));
    labelText.setAttribute("y", String(pos.y + 9));
    labelText.setAttribute("text-anchor", "middle");
    labelText.setAttribute("font-size", "9");
    labelText.setAttribute("fill", "#171815");
    labelText.textContent = String(node.label || "").slice(0, 20);
    g.appendChild(labelText);

    const title = document.createElementNS(svgNS, "title");
    title.textContent = `${node.kind}: ${node.label} (${node.severity})`;
    g.appendChild(title);
    svg.appendChild(g);
  }

  wrap.append(svg);
  return wrap;
}

export function createAutomationUI({
  apiUrl,
  apiJSON,
  getToken,
  getCases,
  getActiveCaseId,
  onCasesUpdated,
  onOpenCaseReports,
}) {
  const state = {
    jobs: [],
    telemetry: null,
    activeJob: null,
    labData: null,
    selectedFiles: [],
    busy: false,
    streamAbort: null,
    pollTimer: null,
    mounted: false,
  };

  function stopLiveUpdates() {
    if (state.streamAbort) {
      state.streamAbort.abort();
      state.streamAbort = null;
    }
    if (state.pollTimer) {
      window.clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function renderJobDetail(job) {
    const detail = document.getElementById("autoJobDetail");
    if (!detail) return;
    detail.replaceChildren();
    if (!job) {
      detail.append(el("p", "auto-muted", "Launch a triage run or select any recent job below to inspect its live stages, IOC graph, and SOAR playbook."));
      return;
    }

    const head = el("div", "auto-detail-head");
    const left = el("div");
    left.append(
      el("span", "eyebrow", `JOB ${job.job_id.slice(0, 8).toUpperCase()} · ${String(job.trigger_source || "").toUpperCase()}`),
      el("h3", "", job.current_stage || job.status),
    );
    const right = el("div", "auto-detail-badges");
    const statusPill = el("span", `pill ${severityClass(job.status)}`, `${job.status} · ${job.progress_pct}%`);
    right.append(statusPill);
    const priority = job.playbook?.priority_band;
    if (priority) right.append(el("span", `pill ${severityClass(priority)}`, priority));
    if (job.case_id) {
      const openBtn = el("button", "button button-primary button-small", "Open case & report →");
      openBtn.type = "button";
      openBtn.addEventListener("click", () => onOpenCaseReports?.(job.case_id));
      right.append(openBtn);
    }
    head.append(left, right);
    detail.append(head);

    // Progress bar
    const barWrap = el("div", "auto-progress-track");
    const barFill = el("div", "auto-progress-fill");
    barFill.style.width = `${Math.max(0, Math.min(100, Number(job.progress_pct || 0)))}%`;
    barWrap.append(barFill);
    detail.append(barWrap);

    if (job.error_message) {
      const err = el("p", "message", job.error_message);
      err.dataset.tone = "error";
      detail.append(err);
    }

    // Stage timeline
    const stages = Array.isArray(job.stages) ? job.stages : [];
    if (stages.length) {
      const stepper = el("div", "auto-stepper");
      for (const stage of stages) {
        const card = el("div", "auto-stage-card");
        const top = el("div", "auto-stage-top");
        top.append(
          el("strong", "", String(stage.stage || "").replace(/_/g, " ")),
          el("span", `pill ${severityClass(stage.status)}`, stage.status || "PENDING"),
        );
        card.append(top);
        if (stage.detail) card.append(el("p", "", stage.detail));
        stepper.append(card);
      }
      detail.append(stepper);
    }

    // Two-column IOC Graph + SOAR Playbook
    const grid = el("div", "auto-results-grid");

    const graphCard = el("section", "auto-card");
    const graphHead = el("div", "auto-card-head");
    const summary = job.ioc_graph?.summary || {};
    graphHead.append(
      el("span", "eyebrow", "KNOWLEDGE GRAPH & IOC CORRELATION"),
      el("span", "pill", `${summary.node_count || 0} nodes · ${summary.edge_count || 0} edges`),
    );
    graphCard.append(graphHead, renderIocGraphSvg(job.ioc_graph));

    const intel = job.ioc_graph?.threat_intelligence;
    if (intel) {
      const intelRow = el("div", "auto-intel-strip");
      intelRow.append(
        el("span", `pill ${severityClass(intel.threat_tier)}`, `Threat tier: ${intel.threat_tier}`),
        el("span", "pill", `Heuristic score: ${intel.heuristic_threat_score}/100`),
        el("span", "pill", `QR decoded: ${summary.qr_count || 0}`),
        el("span", "pill", `pHash matches: ${summary.cross_case_match_count || 0}`),
      );
      if (Array.isArray(intel.spoofed_brands) && intel.spoofed_brands.length) {
        intelRow.append(el("span", "pill pill-high", `Brand spoof: ${intel.spoofed_brands.join(", ").toUpperCase()}`));
      }
      for (const tech of intel.mitre_attack_techniques || []) {
        intelRow.append(el("span", "pill pill-medium", `MITRE ${tech}`));
      }
      graphCard.append(intelRow);
    }

    const playbookCard = el("section", "auto-card");
    const pbHead = el("div", "auto-card-head");
    pbHead.append(
      el("span", "eyebrow", "AUTONOMOUS SOAR PLAYBOOK"),
      el("span", "pill", job.playbook?.automated_verdict || "PENDING"),
    );
    playbookCard.append(pbHead);

    const actions = Array.isArray(job.playbook?.actions) ? job.playbook.actions : [];
    const list = el("ol", "auto-playbook-list");
    for (const act of actions) {
      const li = el("li");
      const row = el("div", "auto-playbook-row");
      row.append(
        el("strong", "", act.action),
        el("span", `pill ${severityClass(act.status)}`, act.status),
      );
      li.append(row, el("p", "", act.detail));
      list.append(li);
    }
    playbookCard.append(list);
    if (job.playbook?.scientific_guardrail) {
      playbookCard.append(el("p", "auto-guardrail", job.playbook.scientific_guardrail));
    }

    grid.append(graphCard, playbookCard);
    detail.append(grid);

    // Modality runs + Brief
    const runs = Array.isArray(job.ioc_graph?.modality_runs) ? job.ioc_graph.modality_runs : [];
    if (runs.length) {
      const modSection = el("section", "auto-card");
      modSection.append(el("span", "eyebrow", "DISPATCHED MODALITY ANALYSES"));
      const modGrid = el("div", "auto-mod-grid");
      for (const run of runs) {
        const item = el("div", "auto-mod-item");
        item.append(
          el("div", "auto-mod-top"),
        );
        item.firstChild.append(
          el("strong", "", `${run.modality}: ${run.filename || run.evidence_id}`),
          el("span", `pill ${severityClass(run.risk_level)}`, run.risk_level || run.prediction || "RECORDED"),
        );
        const meta = [];
        if (run.evidence_id) meta.push(`ID: ${run.evidence_id}`);
        if (run.prediction) meta.push(`Prediction: ${run.prediction}`);
        if (run.raw_fake_probability !== undefined && run.raw_fake_probability !== null) {
          meta.push(`Raw uncalibrated score: ${Number(run.raw_fake_probability).toFixed(3)}`);
        }
        if (run.risk_score !== undefined && run.risk_score !== null) {
          meta.push(`Heuristic risk: ${run.risk_score}/100`);
        }
        item.append(el("p", "auto-muted", meta.join(" · ") || "Completed"));
        modGrid.append(item);
      }
      modSection.append(modGrid);
      detail.append(modSection);
    }

    if (job.brief_markdown) {
      const briefCard = el("section", "auto-card");
      briefCard.append(
        el("span", "eyebrow", "EXECUTIVE TRIAGE BRIEF"),
        el("pre", "auto-brief-pre", job.brief_markdown),
      );
      detail.append(briefCard);
    }
  }

  function renderJobsTable() {
    const kpiMount = document.getElementById("autoKpiGrid");
    const tbody = document.getElementById("autoJobsTableBody");
    if (kpiMount) {
      kpiMount.replaceChildren();
      const t = state.telemetry || {};
      const cards = [
        ["AUTONOMOUS RUNS", String(t.total_jobs ?? state.jobs.length)],
        ["HIGH-PRIORITY ALERTS", String(t.high_priority_jobs ?? 0)],
        ["QR CODES DECODED", String(t.total_qrs_decoded ?? 0)],
        ["CROSS-CASE pHASH HITS", String(t.total_cross_case_phash_matches ?? 0)],
      ];
      for (const [label, val] of cards) {
        const box = el("div", "auto-kpi-card");
        box.append(el("span", "eyebrow", label), el("strong", "", val));
        kpiMount.append(box);
      }
    }
    if (tbody) {
      tbody.replaceChildren();
      if (!state.jobs.length) {
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        td.colSpan = 6;
        td.textContent = "No autonomous triage runs yet. Drop an artifact or launch the Live Demo Scenario above.";
        tr.append(td);
        tbody.append(tr);
        return;
      }
      for (const job of state.jobs) {
        const tr = document.createElement("tr");
        const isActive = state.activeJob?.job_id === job.job_id;
        if (isActive) tr.classList.add("is-selected");
        const priority = job.playbook?.priority_band || "PENDING";
        const nodes = job.ioc_graph?.summary?.node_count ?? 0;
        tr.append(
          el("td", "case-number", job.job_id.slice(0, 8).toUpperCase()),
          el("td", "", String(job.trigger_source || "manual_triage")),
          el("td", "", `${job.status} (${job.progress_pct}%)`),
          el("td", "", priority),
          el("td", "analysis-count", `${nodes} nodes · ${fmtDate(job.created_at)}`),
        );
        const actTd = document.createElement("td");
        const inspectBtn = el("button", "button button-quiet button-small", isActive ? "Viewing" : "Inspect");
        inspectBtn.type = "button";
        inspectBtn.setAttribute("aria-pressed", String(isActive));
        inspectBtn.addEventListener("click", () => {
          void inspectJob(job.job_id, inspectBtn);
        });
        actTd.append(inspectBtn);
        tr.append(actTd);
        tbody.append(tr);
      }
    }
  }

  async function inspectJob(jobId, button = null) {
    if (!jobId) return;
    if (button) {
      button.disabled = true;
      button.textContent = "Loading…";
    }
    const detail = document.getElementById("autoJobDetail");
    detail?.replaceChildren(el("p", "auto-muted", "Loading full automation run…"));
    detail?.scrollIntoView({ behavior: "smooth", block: "start" });
    try {
      const payload = await apiJSON(`${apiUrl}/api/automation/jobs/${encodeURIComponent(jobId)}`);
      if (!payload?.job) throw new Error("The server returned no automation job details.");
      state.activeJob = payload.job;
      renderJobsTable();
      renderJobDetail(payload.job);
      detail?.scrollIntoView({ behavior: "smooth", block: "start" });
      setRefreshStatus(`Inspecting ${jobId.slice(0, 8).toUpperCase()}`);
    } catch (error) {
      setStatus(error.message || "Could not inspect this automation run.", "error");
      setRefreshStatus("Could not load run details.", true);
      renderJobDetail(state.activeJob);
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = "Inspect";
      }
    }
  }

  function setRefreshStatus(message, isError = false) {
    const node = document.getElementById("autoRefreshStatus");
    if (!node) return;
    node.textContent = message;
    node.classList.toggle("is-error", isError);
  }

  async function watchJobProgress(jobId) {
    stopLiveUpdates();
    const token = getToken();
    if (!token) return;
    const controller = new AbortController();
    state.streamAbort = controller;
    try {
      const response = await fetch(`${apiUrl}/api/automation/jobs/${encodeURIComponent(jobId)}/stream`, {
        headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" },
        signal: controller.signal,
      });
      if (!response.ok || !response.body) throw new Error("Stream unavailable");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split("\n\n");
        buffer = chunks.pop() || "";
        for (const chunk of chunks) {
          const dataLine = chunk.split("\n").find((line) => line.startsWith("data: "));
          if (!dataLine) continue;
          const payload = JSON.parse(dataLine.slice(6));
          state.activeJob = payload;
          renderJobDetail(payload);
          if (payload.status === "COMPLETED" || payload.status === "FAILED") {
            await load();
            await onCasesUpdated?.();
            return;
          }
        }
      }
    } catch {
      // Fallback polling if SSE stream closes early
      state.pollTimer = window.setInterval(async () => {
        try {
          const data = await apiJSON(`${apiUrl}/api/automation/jobs/${encodeURIComponent(jobId)}`);
          if (data?.job) {
            state.activeJob = data.job;
            renderJobDetail(data.job);
            if (data.job.status === "COMPLETED" || data.job.status === "FAILED") {
              stopLiveUpdates();
              await load();
              await onCasesUpdated?.();
            }
          }
        } catch {
          stopLiveUpdates();
        }
      }, 900);
    }
  }

  function setStatus(text, tone = "info") {
    const node = document.getElementById("autoStatusMessage");
    if (!node) return;
    if (!text) {
      node.hidden = true;
      node.textContent = "";
      return;
    }
    node.hidden = false;
    node.dataset.tone = tone;
    node.textContent = text;
  }

  function renderSelectedFiles() {
    const list = document.getElementById("autoSelectedFiles");
    if (!list) return;
    list.replaceChildren();
    if (!state.selectedFiles.length) {
      list.textContent = "No files staged yet. Supports images, audio, video, APK, text, or .zip bundles.";
      return;
    }
    list.textContent = `Staged ${state.selectedFiles.length} file(s): ${state.selectedFiles.map((f) => f.name).join(", ")}`;
  }

  function mount() {
    if (state.mounted) return;
    const container = document.getElementById("automationMount");
    if (!container) return;
    state.mounted = true;

    const kpiGrid = el("div", "auto-kpi-grid");
    kpiGrid.id = "autoKpiGrid";

    const formCard = el("section", "auto-card");
    formCard.innerHTML = `
      <div class="auto-card-head">
        <div>
          <span class="eyebrow">ZERO-CLICK AI ORCHESTRATION</span>
          <h3>Autonomous Multi-Agent Triage Pipeline</h3>
        </div>
        <div class="auto-toolbar-actions">
          <button id="autoDemoButton" class="button button-primary button-small" type="button">⚡ Run Live Demo Scenario</button>
          <button id="autoWatchButton" class="button button-quiet button-small" type="button">📥 Scan Watch-Inbox</button>
        </div>
      </div>
      <div id="autoDropzone" class="auto-dropzone" tabindex="0">
        <strong>Drop mixed evidence files or a .zip bundle here</strong>
        <span>Auto-classifies Image · Video · Audio · APK · Text · QR Codes · Perceptual Hashes</span>
        <input id="autoFileInput" type="file" multiple>
        <p id="autoSelectedFiles" class="auto-muted"></p>
      </div>
      <div class="auto-form-grid">
        <div>
          <label class="field-label" for="autoTextInput">Suspicious SMS / Email / Transcript Text (optional)</label>
          <textarea id="autoTextInput" rows="3" placeholder="Paste suspicious phishing message, KYC alert, or scam text…"></textarea>
        </div>
        <div>
          <label class="field-label" for="autoUrlInput">Suspicious URLs (one per line, optional)</label>
          <textarea id="autoUrlInput" rows="3" placeholder="https://paypa1-verify-secure.xyz/login"></textarea>
        </div>
      </div>
      <div class="auto-form-options">
        <label class="archive-toggle"><input id="autoCreateCase" type="checkbox" checked><span>Auto-create investigation case</span></label>
        <label class="archive-toggle"><input id="autoUseOllama" type="checkbox"><span>Enhance executive brief with local Ollama</span></label>
        <input id="autoCaseTitle" class="auto-title-input" type="text" maxlength="200" placeholder="Optional custom case title">
        <button id="autoLaunchButton" class="button button-primary" type="button">Launch Autonomous AI Triage ↗</button>
      </div>
      <p id="autoStatusMessage" class="message" role="status" aria-live="polite" hidden></p>
    `;

    const detailWrap = el("section", "auto-card");
    detailWrap.id = "autoJobDetail";

    const historyCard = el("section", "auto-card");
    historyCard.innerHTML = `
      <div class="auto-card-head">
        <div><span class="eyebrow">ORCHESTRATION LEDGER</span><h3>Recent Automation Runs</h3></div>
        <div class="auto-toolbar-actions">
          <span id="autoRefreshStatus" class="auto-muted auto-refresh-status" role="status" aria-live="polite"></span>
          <button id="autoRefreshButton" class="button button-quiet button-small" type="button">↻ Refresh</button>
        </div>
      </div>
      <div class="table-scroll">
        <table class="case-table">
          <thead>
            <tr>
              <th>JOB ID</th>
              <th>TRIGGER</th>
              <th>STATUS</th>
              <th>PRIORITY</th>
              <th>GRAPH &amp; TIME</th>
              <th>ACTION</th>
            </tr>
          </thead>
          <tbody id="autoJobsTableBody"></tbody>
        </table>
      </div>
    `;

    container.append(kpiGrid, formCard, detailWrap, historyCard);

    const fileInput = document.getElementById("autoFileInput");
    fileInput?.addEventListener("change", (ev) => {
      state.selectedFiles = Array.from(ev.currentTarget.files || []);
      renderSelectedFiles();
    });
    const dropzone = document.getElementById("autoDropzone");
    dropzone?.addEventListener("dragover", (ev) => { ev.preventDefault(); dropzone.classList.add("is-dragover"); });
    dropzone?.addEventListener("dragleave", () => dropzone.classList.remove("is-dragover"));
    dropzone?.addEventListener("drop", (ev) => {
      ev.preventDefault();
      dropzone.classList.remove("is-dragover");
      state.selectedFiles = Array.from(ev.dataTransfer?.files || []);
      renderSelectedFiles();
    });

    document.getElementById("autoLaunchButton")?.addEventListener("click", () => { void launchTriage(); });
    document.getElementById("autoDemoButton")?.addEventListener("click", () => { void runDemoSeed(); });
    document.getElementById("autoWatchButton")?.addEventListener("click", () => { void scanWatchInbox(); });
    document.getElementById("autoRefreshButton")?.addEventListener("click", () => { void load({ userRefresh: true }); });
    renderSelectedFiles();
    renderJobDetail(null);
  }

  async function launchTriage() {
    if (state.busy) return;
    const textVal = (document.getElementById("autoTextInput")?.value || "").trim();
    const urlVal = (document.getElementById("autoUrlInput")?.value || "").trim();
    if (!state.selectedFiles.length && !textVal && !urlVal) {
      setStatus("Attach at least one file, URL, or suspicious text message to start triage.", "error");
      return;
    }
    state.busy = true;
    setStatus("Dispatching autonomous multi-agent triage pipeline…", "success");
    try {
      const form = new FormData();
      for (const file of state.selectedFiles) form.append("files", file);
      if (textVal) form.append("text", textVal);
      if (urlVal) form.append("url", urlVal);
      const autoCreate = Boolean(document.getElementById("autoCreateCase")?.checked);
      const useOllama = Boolean(document.getElementById("autoUseOllama")?.checked);
      const customTitle = (document.getElementById("autoCaseTitle")?.value || "").trim();
      const activeCase = getActiveCaseId?.();
      if (!autoCreate && activeCase) form.append("case_id", activeCase);
      form.append("auto_create_case", String(autoCreate));
      form.append("use_ollama_brief", String(useOllama));
      if (customTitle) form.append("case_title", customTitle);
      form.append("run_async", "true");

      const payload = await apiJSON(`${apiUrl}/api/automation/triage`, { method: "POST", body: form });
      if (payload?.job) {
        state.activeJob = payload.job;
        renderJobDetail(payload.job);
        setStatus(`Autonomous job ${payload.job.job_id.slice(0, 8)} queued. Streaming live stage updates…`, "success");
        await watchJobProgress(payload.job.job_id);
      }
    } catch (error) {
      setStatus(error.message || "Autonomous triage could not be started.", "error");
    } finally {
      state.busy = false;
    }
  }

  async function runDemoSeed() {
    if (state.busy) return;
    state.busy = true;
    setStatus("Running Live Competition Demo Scenario (QR-Phishing + Brand Spoofing + Media Forensics)…", "success");
    try {
      const payload = await apiJSON(`${apiUrl}/api/automation/demo/seed`, { method: "POST" });
      if (payload?.job) {
        state.activeJob = payload.job;
        renderJobDetail(payload.job);
        setStatus("Demo scenario completed! Inspect the decoded QR, Threat Intel, Knowledge Graph & SOAR Playbook below.", "success");
        await load();
        await onCasesUpdated?.();
      }
    } catch (error) {
      setStatus(error.message || "Could not run the live demo scenario.", "error");
    } finally {
      state.busy = false;
    }
  }

  async function scanWatchInbox() {
    if (state.busy) return;
    state.busy = true;
    setStatus("Scanning database/watch_inbox/ for dropped artifacts…", "success");
    try {
      const payload = await apiJSON(`${apiUrl}/api/automation/watch/scan`, { method: "POST" });
      if (payload?.status === "empty") {
        setStatus("No files waiting in database/watch_inbox/. Drop any suspicious image, audio, APK, or ZIP there and click again.", "warning");
      } else if (payload?.job) {
        state.activeJob = payload.job;
        renderJobDetail(payload.job);
        setStatus(`Ingested ${payload.ingested_count} file(s) from watch_inbox!`, "success");
        await watchJobProgress(payload.job.job_id);
      }
    } catch (error) {
      setStatus(error.message || "Watch-inbox scan failed.", "error");
    } finally {
      state.busy = false;
    }
  }

  async function load({ userRefresh = false } = {}) {
    mount();
    const refreshButton = document.getElementById("autoRefreshButton");
    const previousLabel = refreshButton?.textContent || "↻ Refresh";
    if (userRefresh && refreshButton) {
      refreshButton.disabled = true;
      refreshButton.textContent = "Refreshing…";
      setRefreshStatus("Fetching latest runs…");
    }
    const selectedJobId = state.activeJob?.job_id || null;
    try {
      const payload = await apiJSON(`${apiUrl}/api/automation/jobs`);
      state.jobs = Array.isArray(payload?.jobs) ? payload.jobs : [];
      state.telemetry = payload?.telemetry || null;
      const selectedSummary = state.jobs.find((job) => job.job_id === selectedJobId) || state.jobs[0] || null;
      if (selectedSummary) {
        state.activeJob = selectedSummary;
        try {
          const detailPayload = await apiJSON(`${apiUrl}/api/automation/jobs/${encodeURIComponent(selectedSummary.job_id)}`);
          state.activeJob = detailPayload?.job || selectedSummary;
        } catch (error) {
          if (userRefresh) setRefreshStatus(`Runs updated; details unavailable: ${error.message}`, true);
        }
      } else {
        state.activeJob = null;
      }
      renderJobsTable();
      renderJobDetail(state.activeJob);
      if (userRefresh) {
        const updatedAt = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
        const currentStatus = document.getElementById("autoRefreshStatus")?.textContent || "";
        if (!currentStatus.startsWith("Runs updated; details unavailable:")) {
          setRefreshStatus(`Updated ${updatedAt} · ${state.jobs.length} run${state.jobs.length === 1 ? "" : "s"}`);
        }
      }
    } catch (error) {
      setStatus(error.message || "Could not load automation jobs.", "error");
      if (userRefresh) setRefreshStatus("Refresh failed. Check the API connection.", true);
    } finally {
      if (userRefresh && refreshButton) {
        refreshButton.disabled = false;
        refreshButton.textContent = previousLabel;
      }
    }
  }

  function renderConfusionMatrix(title, matrix, labels) {
    const box = el("div", "lab-confusion");
    box.append(el("strong", "", title));
    if (!Array.isArray(matrix) || matrix.length !== 2) {
      box.append(el("p", "auto-muted", "Confusion matrix unavailable."));
      return box;
    }
    const grid = el("div", "lab-cm-grid");
    const cells = [
      ["", `Pred ${labels[0]}`, `Pred ${labels[1]}`],
      [`True ${labels[0]}`, String(matrix[0][0]), String(matrix[0][1])],
      [`True ${labels[1]}`, String(matrix[1][0]), String(matrix[1][1])],
    ];
    for (const row of cells) {
      for (const cell of row) grid.append(el("div", "lab-cm-cell", cell));
    }
    box.append(grid);
    return box;
  }

  async function loadLab() {
    const mountNode = document.getElementById("labMount");
    if (!mountNode) return;
    mountNode.replaceChildren(el("p", "auto-muted", "Loading recorded model evaluation & calibration telemetry…"));
    try {
      const data = await apiJSON(`${apiUrl}/api/automation/lab/benchmark`);
      state.labData = data;
      mountNode.replaceChildren();

      const banner = el("div", "message");
      banner.dataset.tone = "warning";
      banner.textContent = data.scientific_stance || "";
      mountNode.append(banner);

      const grid = el("div", "lab-grid");
      const img = data.image_model || {};
      const imgTest = img.test_results || {};
      const imgCard = el("section", "auto-card");
      imgCard.append(
        el("span", "eyebrow", "IMAGE PROTOTYPE CLASSIFIER"),
        el("h3", "", `${img.architecture || "ResNet18"} · Calibration: ${img.calibration?.status || "NOT_CONFIGURED"}`),
        el("p", "auto-muted", `Splits: Train ${img.splits?.train ?? "—"} · Val ${img.splits?.validation ?? "—"} · Test ${img.splits?.test ?? "—"}`),
      );
      const imgMetrics = el("div", "auto-intel-strip");
      imgMetrics.append(
        el("span", "pill", `Accuracy: ${imgTest.accuracy !== undefined ? (imgTest.accuracy * 100).toFixed(1) + "%" : "—"}`),
        el("span", "pill", `Fake Precision: ${imgTest.precision_fake ?? "—"}`),
        el("span", "pill", `Fake Recall: ${imgTest.recall_fake ?? "—"}`),
        el("span", "pill pill-high", `ROC-AUC: ${imgTest.roc_auc !== undefined ? Number(imgTest.roc_auc).toFixed(3) : "—"}`),
      );
      imgCard.append(imgMetrics, renderConfusionMatrix("Test Confusion Matrix", imgTest.confusion_matrix, ["REAL", "FAKE"]));
      for (const lim of img.limitations || []) {
        imgCard.append(el("p", "auto-guardrail", `Limitation: ${lim}`));
      }

      const aud = data.audio_model || {};
      const audCard = el("section", "auto-card");
      audCard.append(
        el("span", "eyebrow", "AUDIO SPOOF CLASSIFIER"),
        el("h3", "", `${aud.architecture || "RandomForestClassifier"} (${aud.feature_dimension || 90} MFCC/Spectral Features)`),
        el("p", "auto-muted", `Splits: Train ${aud.splits?.train ?? "—"} · Val ${aud.splits?.validation ?? "—"} · Test ${aud.splits?.test ?? "—"}`),
      );
      const audMetrics = el("div", "auto-intel-strip");
      audMetrics.append(
        el("span", "pill", `Validation Acc: ${aud.validation_accuracy !== undefined ? (aud.validation_accuracy * 100).toFixed(1) + "%" : "—"}`),
        el("span", "pill pill-open", `Test Acc: ${aud.test_accuracy !== undefined ? (aud.test_accuracy * 100).toFixed(1) + "%" : "—"}`),
        el("span", "pill", `Calibrated: NO`),
      );
      audCard.append(audMetrics, renderConfusionMatrix("Test Confusion Matrix", aud.confusion_matrix, ["REAL", "FAKE"]));
      for (const lim of aud.limitations || []) {
        audCard.append(el("p", "auto-guardrail", `Limitation: ${lim}`));
      }
      grid.append(imgCard, audCard);
      mountNode.append(grid);

      const layerCard = el("section", "auto-card");
      layerCard.append(el("span", "eyebrow", "EXPLAINABLE FORENSIC & AUTOMATION LAYERS"), el("h3", "", "How DeepGuard AI Combines Deterministic Forensics with ML"));
      const layerGrid = el("div", "auto-mod-grid");
      for (const layer of data.forensic_layers || []) {
        const box = el("div", "auto-mod-item");
        box.append(el("strong", "", `${layer.name} [${layer.modality}]`), el("p", "auto-muted", layer.purpose));
        layerGrid.append(box);
      }
      layerCard.append(layerGrid);
      mountNode.append(layerCard);
    } catch (error) {
      mountNode.replaceChildren(el("p", "message", error.message || "Could not load benchmark lab data."));
    }
  }

  return { load, loadLab, stopLiveUpdates };
}

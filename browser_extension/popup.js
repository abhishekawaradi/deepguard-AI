const DEFAULT_API = "http://127.0.0.1:8000";

const byId = (id) => document.getElementById(id);

async function refreshUI() {
  const data = await chrome.storage.local.get([
    "deepguard_token",
    "deepguard_user",
    "deepguard_api",
    "deepguard_workspace",
    "deepguard_last_result"
  ]);
  const signedIn = Boolean(data.deepguard_token);
  byId("authSection").hidden = signedIn;
  byId("triageSection").hidden = !signedIn;
  if (data.deepguard_api) byId("apiUrl").value = data.deepguard_api;
  if (data.deepguard_workspace) byId("workspaceUrl").value = data.deepguard_workspace;
  if (signedIn) {
    byId("sessionLabel").textContent = `Signed in as ${data.deepguard_user || "examiner"}`;
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab?.url && /^https?:/i.test(tab.url)) byId("targetUrl").value = tab.url;
  }
  if (data.deepguard_last_result) {
    byId("resultBox").textContent = JSON.stringify(data.deepguard_last_result, null, 2);
  }
}

byId("loginBtn").addEventListener("click", async () => {
  const apiUrl = (byId("apiUrl").value || DEFAULT_API).replace(/\/+$/, "");
  const username = byId("username").value.trim();
  const password = byId("password").value;
  byId("resultBox").textContent = "Authenticating...";
  try {
    const resp = await fetch(`${apiUrl}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password })
    });
    const payload = await resp.json();
    if (!resp.ok || !payload.access_token) {
      throw new Error(payload.detail || "Login failed.");
    }
    await chrome.storage.local.set({
      deepguard_token: payload.access_token,
      deepguard_user: payload.username || username,
      deepguard_api: apiUrl
    });
    byId("resultBox").textContent = "Authenticated with DeepGuard AI.";
    await refreshUI();
  } catch (err) {
    byId("resultBox").textContent = err.message || "Connection failed.";
  }
});

byId("openLiveShieldBtn").addEventListener("click", async () => {
  let workspaceUrl;
  try {
    workspaceUrl = new URL((byId("workspaceUrl").value || "http://127.0.0.1:5500").trim());
    if (!/^https?:$/.test(workspaceUrl.protocol)) throw new Error("Use an HTTP or HTTPS workspace URL.");
  } catch (error) {
    byId("resultBox").textContent = error.message || "Enter a valid workspace URL.";
    return;
  }
  workspaceUrl.searchParams.set("panel", "liveShieldPanel");
  const workspaceBase = new URL(workspaceUrl);
  workspaceBase.search = "";
  workspaceBase.hash = "";
  await chrome.storage.local.set({ deepguard_workspace: workspaceBase.toString().replace(/\/$/, "") });
  await chrome.tabs.create({ url: workspaceUrl.toString() });
  byId("resultBox").textContent = "LiveShield opened. Sign in and start capture from the workspace; Chrome will show its own share chooser.";
});

byId("scanTabBtn").addEventListener("click", async () => {
  const { deepguard_token: token, deepguard_api: apiUrl } = await chrome.storage.local.get([
    "deepguard_token",
    "deepguard_api"
  ]);
  const base = String(apiUrl || DEFAULT_API).replace(/\/+$/, "");
  const url = byId("targetUrl").value.trim();
  const text = byId("targetText").value.trim();
  if (!url && !text) {
    byId("resultBox").textContent = "Enter a URL or suspicious text.";
    return;
  }
  byId("resultBox").textContent = "Running autonomous DeepGuard triage...";
  const form = new FormData();
  if (url) form.append("url", url);
  if (text) form.append("text", text);
  form.append("trigger_source", "browser_extension");
  form.append("auto_create_case", "true");
  form.append("run_async", "false");
  try {
    const resp = await fetch(`${base}/api/automation/triage`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
      body: form
    });
    const payload = await resp.json();
    const summary = {
      status: payload?.job?.status,
      case_id: payload?.job?.case_id,
      priority: payload?.job?.playbook?.priority_band,
      threat_tier: payload?.job?.ioc_graph?.threat_intelligence?.threat_tier,
      spoofed_brands: payload?.job?.ioc_graph?.threat_intelligence?.spoofed_brands
    };
    await chrome.storage.local.set({ deepguard_last_result: summary });
    byId("resultBox").textContent = JSON.stringify(summary, null, 2);
  } catch (err) {
    byId("resultBox").textContent = err.message || "Triage request failed.";
  }
});

byId("logoutBtn").addEventListener("click", async () => {
  await chrome.storage.local.remove(["deepguard_token", "deepguard_user", "deepguard_last_result"]);
  byId("resultBox").textContent = "Signed out.";
  await refreshUI();
});

refreshUI();

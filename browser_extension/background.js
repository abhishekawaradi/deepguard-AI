const DEFAULT_API = "http://127.0.0.1:8000";

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "deepguard-triage-link",
    title: "Triage Link with DeepGuard AI",
    contexts: ["link"]
  });
  chrome.contextMenus.create({
    id: "deepguard-triage-selection",
    title: "Triage Selected Text with DeepGuard AI",
    contexts: ["selection"]
  });
});

chrome.contextMenus.onClicked.addListener(async (info) => {
  const { deepguard_token: token, deepguard_api: apiUrl } = await chrome.storage.local.get([
    "deepguard_token",
    "deepguard_api"
  ]);
  if (!token) {
    chrome.storage.local.set({
      deepguard_last_result: {
        error: "Sign in via the DeepGuard AI extension popup first."
      }
    });
    return;
  }

  const base = String(apiUrl || DEFAULT_API).replace(/\/+$/, "");
  const form = new FormData();
  if (info.menuItemId === "deepguard-triage-link" && info.linkUrl) {
    form.append("url", info.linkUrl);
  } else if (info.menuItemId === "deepguard-triage-selection" && info.selectionText) {
    form.append("text", info.selectionText);
  } else {
    return;
  }
  form.append("trigger_source", "browser_extension");
  form.append("auto_create_case", "true");
  form.append("run_async", "false");

  try {
    const response = await fetch(`${base}/api/automation/triage`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
      body: form
    });
    const payload = await response.json();
    await chrome.storage.local.set({ deepguard_last_result: payload });
  } catch (err) {
    await chrome.storage.local.set({
      deepguard_last_result: { error: err?.message || "DeepGuard API unreachable." }
    });
  }
});

const { test, expect } = require("@playwright/test");

const CONVERSATION_ID = "chat-e2e-001";
const ANSWER = 'Recorded findings require review.\n\nUnsafe markup: <script>window.__chatXss = true</script>\n\n```js\nconst verdict = "unconfirmed";\n```';

function event(name, payload) {
  return `event: ${name}\ndata: ${JSON.stringify(payload)}\n\n`;
}

test("missing chat routes show restart guidance and diagnostics never auto-retry", async ({ page }) => {
  const api = { diagnosticGets: 0, voiceGets: 0, diagnosticPosts: 0 };
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (url.pathname === "/auth/login" && method === "POST") {
      return json({ access_token: "chat-e2e-token", user_id: "analyst-chat", username: "chat-analyst", role: "analyst" });
    }
    if (url.pathname === "/api/cases" && method === "GET") return json({ cases: [], count: 0 });
    if (url.pathname === "/api/chat/conversations" && method === "GET") return json({ conversations: [], count: 0 });
    if (url.pathname === "/api/chat/diagnostics" && method === "GET") {
      api.diagnosticGets += 1;
      return json({ detail: "Not Found" }, 404);
    }
    if (url.pathname === "/api/chat/voice/status" && method === "GET") {
      api.voiceGets += 1;
      return json({ detail: "Not Found" }, 404);
    }
    if (url.pathname === "/api/chat/diagnostics/check" && method === "POST") {
      api.diagnosticPosts += 1;
      await new Promise((resolve) => setTimeout(resolve, 150));
      return json({ detail: "Not Found" }, 404);
    }
    return json({ status: "success", analyses: [], evidence: [], events: [] });
  });

  await page.goto("/");
  await page.locator("#loginUsername").fill("chat-analyst");
  await page.locator("#loginPassword").fill("chat-password");
  await page.getByRole("button", { name: /secure login/i }).click();
  await expect(page.locator("#chatPanel")).toBeVisible();
  await expect(page.locator("#chatProviderStatus")).toContainText("current chat route");
  await expect(page.locator("#chatVoiceStatus")).toContainText("current chat route");
  await expect(page.locator("#chatVoiceButton")).toBeDisabled();
  await expect(page.locator("#chatSpeakRepliesToggle")).toBeDisabled();
  await expect(page.locator("#chatContinuousVoiceToggle")).toBeDisabled();
  expect(api.diagnosticGets).toBe(1);
  expect(api.voiceGets).toBe(1);
  expect(api.diagnosticPosts).toBe(0);

  await page.evaluate(() => {
    const button = document.getElementById("chatProviderCheckButton");
    const click = () => button.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    click();
    click();
  });
  await expect(page.locator("#chatStatus")).toContainText("Stop the old backend");
  await expect.poll(() => api.diagnosticPosts).toBe(1);
  await page.waitForTimeout(500);
  expect(api.diagnosticPosts).toBe(1);
  await page.locator("#chatProviderCheckButton").click();
  await expect(page.locator("#chatStatus")).toContainText("Stop the old backend");
  expect(api.diagnosticPosts).toBe(1);
});

test("voice input is transcribed locally for review before a chat reply", async ({ page }) => {
  const api = { transcriptionRequest: null, spokenText: null, sentMessage: null, messages: [] };
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: {
        getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }),
      },
    });
    class FakeAudioContext {
      constructor() { this.sampleRate = 16000; this.destination = {}; }
      async resume() {}
      async close() {}
      createMediaStreamSource() { return { connect() {}, disconnect() {} }; }
      createGain() { return { gain: { value: 0 }, connect() {}, disconnect() {} }; }
      createScriptProcessor() {
        const processor = { onaudioprocess: null, connect() {}, disconnect() {} };
        window.setTimeout(() => processor.onaudioprocess?.({
          inputBuffer: { getChannelData: () => new Float32Array(2048).fill(0.2) },
        }), 100);
        return processor;
      }
    }
    Object.defineProperty(window, "AudioContext", { configurable: true, value: FakeAudioContext });
    class FakeAudio {
      constructor() { this.paused = true; this.onended = null; this.onerror = null; }
      async play() { this.paused = false; }
      pause() { this.paused = true; }
    }
    Object.defineProperty(window, "Audio", { configurable: true, value: FakeAudio });
  });

  const conversation = {
    id: "chat-voice-001",
    title: "New conversation",
    case_id: null,
    created_at: "2026-12-01T08:00:00Z",
    updated_at: "2026-12-01T08:00:00Z",
  };
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (url.pathname === "/auth/login" && method === "POST") {
      return json({ access_token: "chat-e2e-token", user_id: "analyst-chat", username: "chat-analyst", role: "analyst" });
    }
    if (url.pathname === "/api/cases" && method === "GET") return json({ cases: [], count: 0 });
    if (url.pathname === "/api/chat/diagnostics" && method === "GET") {
      return json({ provider: "ollama", model: "llama3.2:3b", configured: true, external_provider: false, sdk_installed: false, connectivity_checked: false, connectivity: "not_checked", error_code: null, message: "Local Ollama has not been checked." });
    }
    if (url.pathname === "/api/chat/voice/status" && method === "GET") {
      return json({ provider: "local-only", voice_ready: true, transcription_ready: true, tts_ready: true, message: "Local voice services are ready.", cloud_fallback: false, audio_retained: false });
    }
    if (url.pathname === "/api/chat/conversations" && method === "GET") return json({ conversations: [], count: 0 });
    if (url.pathname === "/api/chat/conversations" && method === "POST") return json({ ...conversation, message_count: 0, messages: [] }, 201);
    if (url.pathname === `/api/chat/conversations/${conversation.id}` && method === "GET") {
      return json({ ...conversation, message_count: api.messages.length, messages: api.messages });
    }
    if (url.pathname === "/api/chat/voice/transcribe" && method === "POST") {
      api.transcriptionRequest = request.headers()["content-type"];
      return json({ transcript: "Explain the warning in this test message.", provider: "local-whisper.cpp", audio_retained: false });
    }
    if (url.pathname === "/api/chat/voice/speak" && method === "POST") {
      api.spokenText = request.postDataJSON().text;
      return route.fulfill({ status: 200, contentType: "audio/wav", body: "RIFF-local-speech" });
    }
    if (url.pathname === `/api/chat/conversations/${conversation.id}/messages` && method === "POST") {
      api.sentMessage = request.postDataJSON().content;
      api.messages = [
        { id: "voice-user", conversation_id: conversation.id, role: "user", content: api.sentMessage, status: "complete", attachments: [], tool_calls: [], created_at: conversation.created_at, updated_at: conversation.updated_at },
        { id: "voice-assistant", conversation_id: conversation.id, role: "assistant", content: "Review the full source before deciding whether this warning is malicious.", status: "complete", attachments: [], tool_calls: [], created_at: conversation.updated_at, updated_at: conversation.updated_at },
      ];
      const stream = event("meta", { message_id: "voice-assistant" })
        + event("delta", { text: api.messages[1].content })
        + event("done", { message_id: "voice-assistant" });
      return route.fulfill({ status: 200, contentType: "text/event-stream; charset=utf-8", body: stream });
    }
    return json({ status: "success", analyses: [], evidence: [], events: [] });
  });

  await page.goto("/");
  await page.locator("#loginUsername").fill("chat-analyst");
  await page.locator("#loginPassword").fill("chat-password");
  await page.getByRole("button", { name: /secure login/i }).click();
  await expect(page.locator("#chatPanel")).toBeVisible();
  await page.locator("#chatNewButton").click();
  await page.locator("#chatVoiceButton").click();
  await expect(page.locator("#chatVoiceStatus")).toContainText("Transcript ready");
  await expect(page.locator("#chatInput")).toHaveValue("Explain the warning in this test message.");
  expect(api.transcriptionRequest).toContain("multipart/form-data");
  expect(api.sentMessage).toBeNull();

  await page.locator("#chatInput").fill("Explain this warning and keep the conclusion cautious.");
  await page.locator("#chatInput").press("Enter");
  await expect(page.locator("#chatMessages .chat-message-assistant")).toContainText("Review the full source");
  expect(api.sentMessage).toBe("Explain this warning and keep the conclusion cautious.");
  await page.getByRole("button", { name: "Speak", exact: true }).click();
  await expect(page.locator("#chatVoiceStatus")).toContainText("Speaking with local Windows voice");
  expect(api.spokenText).toContain("Review the full source");
});

test("assistant streams a response and renders model text without executing markup", async ({ page }) => {
  const api = { calls: [], messages: [] };
  const conversation = {
    id: CONVERSATION_ID,
    title: "New conversation",
    case_id: null,
    created_at: "2026-10-13T10:00:00Z",
    updated_at: "2026-10-13T10:00:00Z",
  };

  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    api.calls.push({ method, path: url.pathname });
    const json = (body, status = 200) => route.fulfill({
      status,
      contentType: "application/json",
      body: JSON.stringify(body),
    });

    if (url.pathname === "/auth/login" && method === "POST") {
      return json({ access_token: "chat-e2e-token", user_id: "analyst-chat", username: "chat-analyst", role: "analyst" });
    }
    if (url.pathname === "/api/cases" && method === "GET") return json({ cases: [], count: 0 });
    if (url.pathname === "/api/chat/conversations" && method === "GET") return json({ conversations: [conversation], count: 1 });
    if (url.pathname === "/api/chat/conversations" && method === "POST") {
      return json({ ...conversation, title: "New conversation", message_count: 0, messages: [] }, 201);
    }
    if (url.pathname === `/api/chat/conversations/${CONVERSATION_ID}` && method === "GET") {
      return json({ ...conversation, message_count: api.messages.length, messages: api.messages });
    }
    if (url.pathname === `/api/chat/conversations/${CONVERSATION_ID}/messages` && method === "POST") {
      const body = request.postDataJSON();
      const now = "2026-10-13T10:01:00Z";
      api.messages = [
        { id: "user-chat-001", conversation_id: CONVERSATION_ID, role: "user", content: body.content, status: "complete", attachments: [], tool_calls: [], created_at: now, updated_at: now },
        { id: "assistant-chat-001", conversation_id: CONVERSATION_ID, role: "assistant", content: ANSWER, status: "complete", attachments: [], tool_calls: [], created_at: now, updated_at: now },
      ];
      const stream = event("meta", { message_id: "assistant-chat-001" })
        + event("delta", { text: ANSWER })
        + event("done", { message_id: "assistant-chat-001" });
      return route.fulfill({ status: 200, contentType: "text/event-stream; charset=utf-8", body: stream });
    }
    return json({ status: "success", analyses: [], evidence: [], events: [] });
  });

  await page.goto("/");
  await page.locator("#loginUsername").fill("chat-analyst");
  await page.locator("#loginPassword").fill("chat-password");
  await page.getByRole("button", { name: /secure login/i }).click();

  await expect(page.locator("#chatPanel")).toBeVisible();
  await page.locator("#chatNewButton").click();
  await page.locator("#chatInput").fill("Summarize this investigation.");
  await page.locator("#chatInput").press("Enter");

  const assistant = page.locator("#chatMessages .chat-message-assistant");
  await expect(assistant).toContainText("Recorded findings require review.");
  await expect(assistant.locator(".chat-md")).toContainText("<script>window.__chatXss = true</script>");
  await expect(assistant.locator("script")).toHaveCount(0);
  await expect(assistant.locator("pre code")).toContainText('const verdict = "unconfirmed";');
  expect(await page.evaluate(() => window.__chatXss)).toBeUndefined();
  expect(api.calls.some((call) => call.method === "POST" && call.path === `/api/chat/conversations/${CONVERSATION_ID}/messages`)).toBe(true);
});

test("remote-provider chat requires explicit consent and sends the consent flag", async ({ page }) => {
  const api = { messageRequest: null, messages: [] };
  const conversation = {
    id: CONVERSATION_ID,
    title: "New conversation",
    case_id: null,
    created_at: "2026-10-13T10:00:00Z",
    updated_at: "2026-10-13T10:00:00Z",
  };

  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (url.pathname === "/auth/login" && method === "POST") {
      return json({ access_token: "chat-e2e-token", user_id: "analyst-chat", username: "chat-analyst", role: "analyst" });
    }
    if (url.pathname === "/api/cases" && method === "GET") return json({ cases: [], count: 0 });
    if (url.pathname === "/api/chat/diagnostics" && method === "GET") {
      return json({ provider: "openai", model: "gpt-6-luna", configured: true, external_provider: true, sdk_installed: true, connectivity_checked: false, connectivity: "not_checked", error_code: null, message: "Configured; not checked." });
    }
    if (url.pathname === "/api/chat/conversations" && method === "GET") return json({ conversations: [], count: 0 });
    if (url.pathname === "/api/chat/conversations" && method === "POST") return json({ ...conversation, message_count: 0, messages: [] }, 201);
    if (url.pathname === `/api/chat/conversations/${CONVERSATION_ID}` && method === "GET") {
      return json({ ...conversation, message_count: api.messages.length, messages: api.messages });
    }
    if (url.pathname === `/api/chat/conversations/${CONVERSATION_ID}/messages` && method === "POST") {
      api.messageRequest = request.postDataJSON();
      const now = "2026-10-13T10:01:00Z";
      api.messages = [
        { id: "user-chat-consent", conversation_id: CONVERSATION_ID, role: "user", content: api.messageRequest.content, status: "complete", attachments: [], tool_calls: [], created_at: now, updated_at: now },
        { id: "assistant-chat-consent", conversation_id: CONVERSATION_ID, role: "assistant", content: "Consent recorded.", status: "complete", attachments: [], tool_calls: [], created_at: now, updated_at: now },
      ];
      const stream = event("meta", { message_id: "assistant-chat-consent" })
        + event("delta", { text: "Consent recorded." })
        + event("done", { message_id: "assistant-chat-consent" });
      return route.fulfill({ status: 200, contentType: "text/event-stream; charset=utf-8", body: stream });
    }
    return json({ status: "success", analyses: [], evidence: [], events: [] });
  });

  await page.goto("/");
  await page.locator("#loginUsername").fill("chat-analyst");
  await page.locator("#loginPassword").fill("chat-password");
  await page.getByRole("button", { name: /secure login/i }).click();
  await expect(page.locator("#chatPanel")).toBeVisible();
  await page.locator("#chatNewButton").click();

  const consent = page.locator("#chatExternalConsent");
  await expect(consent).toBeVisible();
  await page.locator("#chatInput").fill("Explain the stored finding.");
  await page.locator("#chatInput").press("Enter");
  await expect(page.locator("#chatStatus")).toContainText("Confirm external AI processing");
  expect(api.messageRequest).toBeNull();

  await consent.check();
  await page.locator("#chatInput").press("Enter");
  await expect(page.locator("#chatMessages .chat-message-assistant")).toContainText("Consent recorded.");
  expect(api.messageRequest.external_provider_consent).toBe(true);
  expect(api.messageRequest.client_message_id).toBeTruthy();
});

test("personal memories can be saved, corrected and forgotten; mic denial stays local and clear", async ({ page }) => {
  const api = { memory: null, memoryRequests: [] };
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: async () => { throw new DOMException("Permission denied", "NotAllowedError"); } },
    });
  });
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (url.pathname === "/auth/login" && method === "POST") {
      return json({ access_token: "chat-e2e-token", user_id: "analyst-chat", username: "chat-analyst", role: "analyst" });
    }
    if (url.pathname === "/api/cases" && method === "GET") return json({ cases: [], count: 0 });
    if (url.pathname === "/api/chat/diagnostics" && method === "GET") {
      return json({ provider: "ollama", model: "qwen3:4b", configured: true, external_provider: false, sdk_installed: false, connectivity_checked: false, connectivity: "not_checked", error_code: null, message: "Local status not checked." });
    }
    if (url.pathname === "/api/chat/voice/status" && method === "GET") {
      return json({ provider: "local-only", voice_ready: true, transcription_ready: true, tts_ready: true, message: "Local speech services are ready.", cloud_fallback: false, audio_retained: false });
    }
    if (url.pathname === "/api/chat/conversations" && method === "GET") return json({ conversations: [], count: 0 });
    if (url.pathname === "/api/chat/memories" && method === "GET") return json({ memories: api.memory ? [api.memory] : [], count: api.memory ? 1 : 0 });
    if (url.pathname === "/api/chat/memories" && method === "POST") {
      api.memory = { id: "memory-1", ...request.postDataJSON() };
      api.memoryRequests.push({ method, body: request.postDataJSON() });
      return json(api.memory, 201);
    }
    if (url.pathname === "/api/chat/memories/memory-1" && method === "PATCH") {
      api.memory = { ...api.memory, ...request.postDataJSON() };
      api.memoryRequests.push({ method, body: request.postDataJSON() });
      return json(api.memory);
    }
    if (url.pathname === "/api/chat/memories/memory-1" && method === "DELETE") {
      api.memory = null;
      api.memoryRequests.push({ method });
      return route.fulfill({ status: 204, body: "" });
    }
    return json({ status: "success", analyses: [], evidence: [], events: [] });
  });

  await page.goto("/");
  await page.locator("#loginUsername").fill("chat-analyst");
  await page.locator("#loginPassword").fill("chat-password");
  await page.getByRole("button", { name: /secure login/i }).click();
  await expect(page.locator("#chatPanel")).toBeVisible();

  await page.locator("#chatMemoriesButton").click();
  await page.locator("#chatMemoryCategory").selectOption("project");
  await page.locator("#chatMemoryContent").fill("DeepGuard uses a local model.");
  await page.getByRole("button", { name: "Save memory" }).click();
  await expect(page.locator("#chatMemoryList")).toContainText("DeepGuard uses a local model.");
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.locator("#chatMemoryContent").fill("DeepGuard uses a local, private model.");
  await page.getByRole("button", { name: "Update memory" }).click();
  await expect(page.locator("#chatMemoryList")).toContainText("DeepGuard uses a local, private model.");
  await page.getByRole("button", { name: "Forget", exact: true }).click();
  await expect(page.locator("#chatMemoryList")).toContainText("No saved memories yet.");
  expect(api.memoryRequests.map((item) => item.method)).toEqual(["POST", "PATCH", "DELETE"]);

  await page.locator("#chatMemoryClose").click();
  await page.locator("#chatVoiceButton").click();
  await expect(page.locator("#chatVoiceStatus")).toContainText("Microphone permission was denied");
  expect(api.memoryRequests.some((item) => item.body?.content?.includes("password"))).toBe(false);
});

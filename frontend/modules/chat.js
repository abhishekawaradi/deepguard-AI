const ROUTES = Object.freeze({
  conversations: "/api/chat/conversations",
  memories: "/api/chat/memories",
  image: "/api/analysis/upload",
  video: "/api/video/upload",
  audio: "/api/audio/upload",
  apk: "/api/apk/upload",
  text: "/api/text/analyze",
  provenance: "/api/provenance/analyze",
});

const ANALYSIS_MODES = Object.freeze({
  image: { label: "Image", accept: ".jpg,.jpeg,.png,.webp", extensions: ["jpg", "jpeg", "png", "webp"], maxBytes: 20 * 1024 * 1024 },
  video: { label: "Video", accept: ".mp4,.avi,.mov,.mkv,.webm", extensions: ["mp4", "avi", "mov", "mkv", "webm"], maxBytes: 200 * 1024 * 1024 },
  audio: { label: "Audio", accept: ".wav,.mp3,.m4a,.flac,.ogg", extensions: ["wav", "mp3", "m4a", "flac", "ogg"], maxBytes: 100 * 1024 * 1024 },
  apk: { label: "APK", accept: ".apk", extensions: ["apk"], maxBytes: 300 * 1024 * 1024 },
  text: { label: "OCR / scam text", accept: ".jpg,.jpeg,.png,.webp,.bmp,.tif,.tiff", extensions: ["jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff"], maxBytes: 50 * 1024 * 1024 },
  provenance: { label: "Metadata / provenance", accept: ".jpg,.jpeg,.png,.webp,.bmp,.tif,.tiff", extensions: ["jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff"], maxBytes: 50 * 1024 * 1024 },
});

const KEYWORDS = Object.freeze({
  javascript: "const let var function return if else await async class new throw try catch import export",
  typescript: "const let var function return if else await async class new throw try catch import export interface type",
  python: "def class return if elif else for while in import from as async await with try except raise pass lambda",
  py: "def class return if elif else for while in import from as async await with try except raise pass lambda",
  json: "true false null",
  sql: "select from where join left right inner outer insert into values update set delete create table alter group by order limit",
  bash: "if then else fi for do done function export local echo cd",
  sh: "if then else fi for do done function export local echo cd",
});

const STATUS_CACHE_MS = 30_000;
const STALE_API_MESSAGE = "This API process is missing the current chat route. Stop the old backend, then restart run_windows.bat from the DeepGuard_AI project folder.";

function el(tag, className = "", text = undefined) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function safeHref(value) {
  try {
    const url = new URL(value, window.location.href);
    return ["http:", "https:", "mailto:"].includes(url.protocol) ? url.href : "";
  } catch {
    return "";
  }
}

function renderInline(parent, text) {
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|(?<!\*)\*[^*]+\*|\[[^\]]+\]\([^)]+\))/g;
  const pieces = String(text).split(pattern);
  for (const piece of pieces) {
    if (!piece) continue;
    if (piece.startsWith("**") && piece.endsWith("**")) {
      parent.append(el("strong", "", piece.slice(2, -2)));
    } else if (piece.startsWith("*") && piece.endsWith("*") && piece.length > 2) {
      parent.append(el("em", "", piece.slice(1, -1)));
    } else if (piece.startsWith("`") && piece.endsWith("`")) {
      parent.append(el("code", "", piece.slice(1, -1)));
    } else if (piece.startsWith("[") && piece.includes("](")) {
      const splitAt = piece.indexOf("](");
      const label = piece.slice(1, splitAt);
      const href = safeHref(piece.slice(splitAt + 2, -1).trim());
      if (href) {
        const link = el("a", "", label);
        link.href = href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        parent.append(link);
      } else {
        parent.append(document.createTextNode(label));
      }
    } else {
      const lines = piece.split("\n");
      lines.forEach((line, index) => {
        if (index) parent.append(document.createElement("br"));
        parent.append(document.createTextNode(line));
      });
    }
  }
}

function highlightCode(code, language) {
  const source = code.textContent;
  code.replaceChildren();
  const words = KEYWORDS[language] || "";
  const keywordPattern = words ? words.split(/\s+/).map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") : "(?!)";
  const pattern = new RegExp(`(\\/\\/[^\\n]*|#[^\\n]*|"(?:\\\\.|[^"\\\\])*"|'(?:\\\\.|[^'\\\\])*'|\\b\\d+(?:\\.\\d+)?\\b|\\b(?:${keywordPattern})\\b)`, "g");
  let last = 0;
  for (const match of source.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > last) code.append(document.createTextNode(source.slice(last, index)));
    const token = match[0];
    const type = token.startsWith("//") || token.startsWith("#")
      ? "hl-comment"
      : token.startsWith("\"") || token.startsWith("'")
        ? "hl-string"
        : /^\d/.test(token)
          ? "hl-number"
          : "hl-keyword";
    code.append(el("span", type, token));
    last = index + token.length;
  }
  if (last < source.length) code.append(document.createTextNode(source.slice(last)));
}

function renderCodeBlock(parent, source, language = "") {
  const wrapper = el("div", "chat-code-block");
  const pre = document.createElement("pre");
  const code = el("code", language ? `language-${language}` : "");
  code.textContent = String(source);
  highlightCode(code, language.toLowerCase());
  pre.append(code);
  const copy = el("button", "chat-code-copy", "Copy code");
  copy.type = "button";
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(String(source));
      copy.textContent = "Copied";
      window.setTimeout(() => { copy.textContent = "Copy code"; }, 1200);
    } catch { copy.textContent = "Unavailable"; }
  });
  wrapper.append(copy, pre);
  parent.append(wrapper);
}

function isTableSeparator(line) {
  return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
}

function tableCells(line) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
}

function renderMarkdown(container, markdown) {
  container.replaceChildren();
  const lines = String(markdown || "").replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }

    const fence = line.match(/^\s*```\s*([A-Za-z0-9_+.-]*)\s*$/);
    if (fence) {
      const body = [];
      i += 1;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) body.push(lines[i++]);
      if (i < lines.length) i += 1;
      renderCodeBlock(container, body.join("\n"), fence[1]);
      continue;
    }

    const heading = line.match(/^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/);
    if (heading) {
      const level = heading[1].length;
      const node = document.createElement(`h${level}`);
      renderInline(node, heading[2]);
      container.append(node);
      i += 1;
      continue;
    }

    if (line.includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const table = el("table", "");
      const head = document.createElement("thead");
      const row = document.createElement("tr");
      tableCells(line).forEach((value) => {
        const cell = document.createElement("th");
        renderInline(cell, value);
        row.append(cell);
      });
      head.append(row);
      table.append(head);
      const body = document.createElement("tbody");
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        const bodyRow = document.createElement("tr");
        tableCells(lines[i]).forEach((value) => {
          const cell = document.createElement("td");
          renderInline(cell, value);
          bodyRow.append(cell);
        });
        body.append(bodyRow);
        i += 1;
      }
      table.append(body);
      container.append(table);
      continue;
    }

    if (/^\s*>/.test(line)) {
      const quote = document.createElement("blockquote");
      while (i < lines.length && /^\s*>/.test(lines[i])) {
        const paragraph = document.createElement("p");
        renderInline(paragraph, lines[i++].replace(/^\s*>\s?/, ""));
        quote.append(paragraph);
      }
      container.append(quote);
      continue;
    }

    const listMatch = line.match(/^\s*(?:[-*+]\s+|\d+[.)]\s+)/);
    if (listMatch) {
      const ordered = /^\s*\d/.test(line);
      const list = document.createElement(ordered ? "ol" : "ul");
      const marker = ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*+]\s+/;
      while (i < lines.length && marker.test(lines[i])) {
        const item = document.createElement("li");
        renderInline(item, lines[i++].replace(marker, ""));
        list.append(item);
      }
      container.append(list);
      continue;
    }

    const paragraphLines = [];
    while (i < lines.length && lines[i].trim()) {
      if (/^\s*```|^\s{0,3}#{1,6}\s|^\s*>|^\s*(?:[-*+]\s+|\d+[.)]\s+)/.test(lines[i])) break;
      if (lines[i].includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1])) break;
      paragraphLines.push(lines[i++]);
    }
    if (paragraphLines.length) {
      const paragraph = document.createElement("p");
      renderInline(paragraph, paragraphLines.join("\n"));
      container.append(paragraph);
    } else {
      container.append(el("p", "", line));
      i += 1;
    }
  }
}

function formatBytes(value) {
  const size = Number(value);
  if (!Number.isFinite(size) || size < 0) return "";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function createChatUI({ apiUrl, apiJSON, getToken, getActiveCase, getCases, onUnauthorized, onOpenWorkspace, onCaseChange }) {
  const byId = (id) => document.getElementById(id);
  const state = {
    conversations: [],
    current: null,
    messages: [],
    selectedFile: null,
    controller: null,
    busy: false,
    searching: false,
    editingMessageId: "",
    theme: "light",
    externalProvider: true,
    providerConfigured: true,
    pendingClientMessageId: "",
    pendingClientMessageContent: "",
    pendingEvidenceIds: [],
    diagnostics: null,
    providerStatusPromise: null,
    providerStatusCheckedAt: 0,
    providerCheckInFlight: false,
    providerCheckCooldownUntil: 0,
    voiceStatus: null,
    voiceStatusPromise: null,
    voiceStatusCheckedAt: 0,
    capture: null,
    voiceController: null,
    liveCallMonitor: null,
    speechAudio: null,
    speechUrl: "",
    voiceReplies: false,
    continuousVoice: false,
    voiceTranscriptPending: false,
    memories: [],
    editingMemoryId: "",
  };
  const input = byId("chatInput");
  const form = byId("chatComposer");
  const modeSelect = byId("chatAnalysisMode");
  const fileInput = byId("chatFileInput");

  const route = (path) => `${apiUrl}${path}`;
  const setStatus = (message = "", tone = "") => {
    const node = byId("chatStatus");
    if (!node) return;
    node.textContent = message;
    if (tone) node.dataset.tone = tone;
    else delete node.dataset.tone;
  };

  function setVoiceStatus(message, tone = "") {
    const node = byId("chatVoiceStatus");
    if (!node) return;
    node.textContent = message;
    if (tone) node.dataset.tone = tone;
    else delete node.dataset.tone;
  }

  function setLiveCallStatus(message, tone = "") {
    const node = byId("chatLiveCallStatus");
    if (!node) return;
    node.textContent = message;
    if (tone) node.dataset.tone = tone;
    else delete node.dataset.tone;
    node.setAttribute("aria-live", tone === "warning" ? "assertive" : "polite");
  }

  function setLiveVideoStatus(message, tone = "") {
    const node = byId("chatLiveVideoStatus");
    if (!node) return;
    node.textContent = message;
    if (tone) node.dataset.tone = tone;
    else delete node.dataset.tone;
    node.setAttribute("aria-live", tone === "warning" ? "assertive" : "polite");
  }

  function updateVoiceControls() {
    const listening = Boolean(state.capture);
    const processing = Boolean(state.voiceController);
    const speaking = Boolean(state.speechAudio && !state.speechAudio.paused);
    const voiceButton = byId("chatVoiceButton");
    const stopButton = byId("chatStopVoiceButton");
    const pauseButton = byId("chatPauseVoiceButton");
    const speakRepliesToggle = byId("chatSpeakRepliesToggle");
    const continuousToggle = byId("chatContinuousVoiceToggle");
    const liveCallButton = byId("chatLiveCallButton");
    const stopLiveCallButton = byId("chatStopLiveCallButton");
    const liveVideoToggle = byId("chatLiveVideoToggle");
    if (voiceButton) {
      voiceButton.disabled = Boolean(state.voiceStatus && state.voiceStatus.transcription_ready === false);
      voiceButton.classList.toggle("is-recording", listening);
      voiceButton.setAttribute("aria-label", listening ? "Stop voice recording" : "Record a voice message");
      const label = voiceButton.querySelector("span");
      if (label) label.textContent = listening ? "Stop recording" : "Voice input";
    }
    if (speakRepliesToggle) speakRepliesToggle.disabled = Boolean(state.voiceStatus && state.voiceStatus.tts_ready === false);
    if (continuousToggle) continuousToggle.disabled = Boolean(state.voiceStatus && (state.voiceStatus.transcription_ready === false || state.voiceStatus.tts_ready === false));
    if (stopButton) stopButton.hidden = !(listening || processing || speaking || state.continuousVoice);
    if (pauseButton) {
      pauseButton.hidden = !state.speechAudio;
      pauseButton.textContent = state.speechAudio?.paused ? "Resume voice" : "Pause voice";
    }
    if (liveCallButton) liveCallButton.disabled = Boolean(state.liveCallMonitor);
    if (stopLiveCallButton) stopLiveCallButton.hidden = !state.liveCallMonitor;
    if (liveVideoToggle) liveVideoToggle.disabled = Boolean(state.liveCallMonitor);
  }

  function releaseSpeechAudio() {
    if (state.speechAudio) {
      state.speechAudio.pause();
      state.speechAudio.onended = null;
      state.speechAudio.onerror = null;
      state.speechAudio = null;
    }
    if (state.speechUrl) URL.revokeObjectURL(state.speechUrl);
    state.speechUrl = "";
    updateVoiceControls();
  }

  async function speakLocally(text, { continueAfter = false } = {}) {
    if (state.voiceStatus?.tts_ready === false) {
      setVoiceStatus(state.voiceStatus.message || "Local Windows speech synthesis is unavailable.", "error");
      return;
    }
    const speechText = String(text || "").trim();
    if (!speechText) return;
    if (speechText.length > 4000) {
      setStatus("This answer is too long for one local speech request. Ask for a shorter version, or use a specific paragraph.", "error");
      return;
    }
    releaseSpeechAudio();
    setVoiceStatus("Preparing local speech…");
    try {
      const token = getToken();
      const response = await fetch(route("/api/chat/voice/speak"), {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ text: speechText }),
        credentials: "omit",
      });
      if (!response.ok) {
        let payload = null;
        try { payload = await response.json(); } catch {}
        if (response.status === 401 || response.status === 403) onUnauthorized();
        throw new Error(payload?.detail || `Local speech request failed (HTTP ${response.status}).`);
      }
      const blob = await response.blob();
      state.speechUrl = URL.createObjectURL(blob);
      const audio = new Audio(state.speechUrl);
      state.speechAudio = audio;
      audio.onended = () => {
        releaseSpeechAudio();
        setVoiceStatus("Local speech finished.");
        if (continueAfter && state.continuousVoice && state.voiceReplies) {
          window.setTimeout(() => { if (state.continuousVoice && state.voiceReplies) void startVoiceCapture(); }, 250);
        }
      };
      audio.onerror = () => {
        releaseSpeechAudio();
        setVoiceStatus("Browser audio playback failed. The text response is still available.", "error");
      };
      updateVoiceControls();
      setVoiceStatus("Speaking with local Windows voice…");
      await audio.play();
      updateVoiceControls();
    } catch (error) {
      releaseSpeechAudio();
      setVoiceStatus(error.message || "Local speech synthesis is unavailable.", "error");
    }
  }

  function encodePcmWav(chunks, sourceRate) {
    const length = chunks.reduce((total, chunk) => total + chunk.length, 0);
    const samples = new Float32Array(length);
    let cursor = 0;
    for (const chunk of chunks) { samples.set(chunk, cursor); cursor += chunk.length; }
    const ratio = sourceRate / 16000;
    const outputLength = Math.floor(samples.length / ratio);
    const buffer = new ArrayBuffer(44 + outputLength * 2);
    const view = new DataView(buffer);
    const writeAscii = (offset, value) => { for (let i = 0; i < value.length; i += 1) view.setUint8(offset + i, value.charCodeAt(i)); };
    writeAscii(0, "RIFF"); view.setUint32(4, 36 + outputLength * 2, true); writeAscii(8, "WAVE");
    writeAscii(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, 16000, true); view.setUint32(28, 32000, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    writeAscii(36, "data"); view.setUint32(40, outputLength * 2, true);
    for (let i = 0; i < outputLength; i += 1) {
      const position = i * ratio;
      const left = Math.floor(position);
      const fraction = position - left;
      const sample = (samples[left] || 0) * (1 - fraction) + (samples[Math.min(left + 1, samples.length - 1)] || 0) * fraction;
      const bounded = Math.max(-1, Math.min(1, sample));
      view.setInt16(44 + i * 2, bounded < 0 ? bounded * 0x8000 : bounded * 0x7fff, true);
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  function encodeLivePcm16(chunks, sourceRate) {
    const length = chunks.reduce((total, chunk) => total + chunk.length, 0);
    const samples = new Float32Array(length);
    let cursor = 0;
    for (const chunk of chunks) { samples.set(chunk, cursor); cursor += chunk.length; }
    const outputLength = Math.floor(samples.length * 16000 / sourceRate);
    const output = new Int16Array(outputLength);
    for (let i = 0; i < outputLength; i += 1) {
      const position = i * sourceRate / 16000;
      const left = Math.floor(position);
      const fraction = position - left;
      const sample = (samples[left] || 0) * (1 - fraction) + (samples[Math.min(left + 1, samples.length - 1)] || 0) * fraction;
      const bounded = Math.max(-1, Math.min(1, sample));
      output[i] = bounded < 0 ? bounded * 0x8000 : bounded * 0x7fff;
    }
    return output;
  }

  function handleLiveCallResult(monitor, result) {
    if (state.liveCallMonitor !== monitor) return;
    const latency = Number(result.processing_latency_ms);
    const latencyText = Number.isFinite(latency) ? ` Server processing ${latency.toFixed(1)} ms.` : "";
    if (result.signal === "possible_synthetic") {
      monitor.consecutiveSuspicious += 1;
      const probability = Number(result.fake_probability);
      const score = Number.isFinite(probability) ? ` (prototype score ${(probability * 100).toFixed(0)}%; uncalibrated)` : "";
      if (monitor.consecutiveSuspicious >= 2) {
        setLiveCallStatus(`Experimental – Not independently validated. WARNING: possible synthetic-voice signal detected in this call${score}. This prototype can be wrong; verify the caller through a trusted number or another channel.${latencyText}`, "warning");
      } else {
        setLiveCallStatus(`Experimental – Not independently validated. Possible synthetic-voice signal in one audio window${score}. Checking another window; this is not a confirmed deepfake.${latencyText}`, "warning");
      }
      return;
    }
    monitor.consecutiveSuspicious = 0;
    if (result.signal === "no_strong_synthetic_signal") {
      setLiveCallStatus(`Experimental – Not independently validated. No strong synthetic-voice signal in the latest window. This does not verify the caller or prove the audio is genuine.${latencyText}`);
    } else if (result.signal === "insufficient_audio") {
      setLiveCallStatus(`Experimental – Not independently validated. No speech-level audio to assess in the latest window. Monitoring continues.${latencyText}`);
    } else {
      setLiveCallStatus(`Experimental – Not independently validated. Call audio is inconclusive in the latest window. Keep monitoring and verify important requests independently.${latencyText}`);
    }
  }

  function handleLiveVideoResult(monitor, result) {
    if (state.liveCallMonitor !== monitor || monitor.videoDisabled) return;
    const latency = Number(result.processing_latency_ms);
    const latencyText = Number.isFinite(latency) ? ` Server processing ${latency.toFixed(1)} ms.` : "";
    if (result.signal === "possible_visual_synthetic") {
      monitor.consecutiveVisualSuspicious += 1;
      const score = Number.isFinite(Number(result.fake_probability))
        ? ` (prototype score ${(Number(result.fake_probability) * 100).toFixed(0)}%; uncalibrated)`
        : "";
      if (monitor.consecutiveVisualSuspicious >= 2) {
        setLiveVideoStatus(`WARNING: possible visual synthetic-media signal in sampled call frames${score}. This experimental model can be wrong; verify independently.${latencyText}`, "warning");
      } else {
        setLiveVideoStatus(`Possible visual synthetic-media signal in one frame${score}. Checking another frame; this is not a confirmed deepfake.${latencyText}`, "warning");
      }
      return;
    }
    monitor.consecutiveVisualSuspicious = 0;
    if (result.signal === "no_strong_visual_synthetic_signal") {
      setLiveVideoStatus(`No strong visual synthetic signal in this sampled frame. This does not verify the caller or prove the video is genuine.${latencyText}`);
    } else if (result.signal === "insufficient_visual_evidence") {
      setLiveVideoStatus(`No detectable face in this sampled frame. Video assessment is inconclusive.${latencyText}`);
    } else {
      setLiveVideoStatus(`The sampled video frame is inconclusive or the detector is unavailable.${latencyText}`, result.signal === "detector_unavailable" ? "error" : "");
    }
  }

  function stopLiveVideoMonitor(monitor, { sendStop = false, status = "Video frame screening stopped." } = {}) {
    if (!monitor || monitor.videoDisabled) return;
    monitor.videoDisabled = true;
    if (monitor.videoFrameTimer) window.clearInterval(monitor.videoFrameTimer);
    monitor.videoFrameTimer = null;
    if (monitor.videoElement) {
      try { monitor.videoElement.pause(); monitor.videoElement.srcObject = null; } catch {}
      monitor.videoElement = null;
    }
    if (monitor.videoSocket && monitor.videoSocket.readyState < WebSocket.CLOSING) {
      if (sendStop && monitor.videoSocket.readyState === WebSocket.OPEN) {
        try { monitor.videoSocket.send(JSON.stringify({ type: "stop" })); } catch {}
      }
      try { monitor.videoSocket.close(1000, "Video frame screening stopped."); } catch {}
    }
    setLiveVideoStatus(status);
  }

  async function startLiveVideoMonitor(monitor, token) {
    try {
      const video = document.createElement("video");
      video.muted = true;
      video.playsInline = true;
      video.srcObject = monitor.displayStream;
      monitor.videoElement = video;
      await video.play();
      if (state.liveCallMonitor !== monitor) return;

      const canvas = document.createElement("canvas");
      const context = canvas.getContext("2d", { alpha: false });
      if (!context) throw new Error("Canvas frame capture is unavailable.");
      monitor.videoCanvas = canvas;
      const socket = new WebSocket(`${apiUrl.replace(/^http:/i, "ws:").replace(/^https:/i, "wss:")}/api/video/live/ws`);
      monitor.videoSocket = socket;
      socket.binaryType = "arraybuffer";
      socket.onopen = () => {
        if (state.liveCallMonitor === monitor && !monitor.videoDisabled) {
          socket.send(JSON.stringify({ type: "auth", token }));
        }
      };
      socket.onmessage = (event) => {
        let message;
        try { message = JSON.parse(event.data); } catch { return; }
        if (message.type === "ready") {
          monitor.videoAuthenticated = true;
          setLiveVideoStatus("Screening a sampled face crop every few seconds. Frames are not saved; results are uncalibrated.");
        } else if (message.type === "result") {
          handleLiveVideoResult(monitor, message);
        } else if (message.type === "error" || message.type === "stopped") {
          stopLiveVideoMonitor(monitor, { status: message.message || "Live video frame screening stopped." });
        }
      };
      socket.onerror = () => stopLiveVideoMonitor(monitor, { status: "Could not connect to the live video detector.", sendStop: false });
      socket.onclose = (event) => {
        if (!monitor.videoDisabled && state.liveCallMonitor === monitor) {
          stopLiveVideoMonitor(monitor, { status: event.reason || "Live video frame screening disconnected.", sendStop: false });
        }
      };

      monitor.videoFrameTimer = window.setInterval(() => {
        if (
          state.liveCallMonitor !== monitor
          || monitor.videoDisabled
          || !monitor.videoAuthenticated
          || socket.readyState !== WebSocket.OPEN
          || monitor.frameInFlight
          || video.videoWidth <= 0
          || video.videoHeight <= 0
        ) return;
        if (socket.bufferedAmount > 1024 * 1024) {
          stopLiveVideoMonitor(monitor, { status: "Video frame processing is falling behind. Video screening stopped; audio monitoring continues." });
          return;
        }
        monitor.frameInFlight = true;
        const scale = Math.min(1, 640 / video.videoWidth);
        canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
        canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
        context.drawImage(video, 0, 0, canvas.width, canvas.height);
        canvas.toBlob(async (blob) => {
          try {
            if (!blob || blob.size > 512 * 1024 || socket.readyState !== WebSocket.OPEN || monitor.videoDisabled) {
              if (blob?.size > 512 * 1024) setLiveVideoStatus("A sampled frame exceeded the 512 KB limit and was skipped.", "error");
              return;
            }
            socket.send(await blob.arrayBuffer());
          } catch {
            stopLiveVideoMonitor(monitor, { status: "A sampled frame could not be sent; audio monitoring continues.", sendStop: false });
          } finally {
            monitor.frameInFlight = false;
          }
        }, "image/jpeg", 0.62);
      }, 3000);
    } catch (error) {
      stopLiveVideoMonitor(monitor, {
        status: error?.name === "NotAllowedError"
          ? "Video frame screening could not start. Keep the browser share active and enable video sharing."
          : (error.message || "Live video frame screening is unavailable; audio monitoring continues."),
        sendStop: false,
      });
    }
  }

  async function stopLiveCallMonitor({ sendStop = true, status = "Call monitor stopped." } = {}) {
    const monitor = state.liveCallMonitor;
    if (!monitor) return;
    state.liveCallMonitor = null;
    stopLiveVideoMonitor(monitor, { sendStop, status: "Video frame screening stopped." });
    if (monitor.processor) monitor.processor.onaudioprocess = null;
    try { monitor.source?.disconnect(); monitor.processor?.disconnect(); monitor.silentOutput?.disconnect(); } catch {}
    monitor.displayStream?.getTracks().forEach((track) => track.stop());
    try { await monitor.audioContext?.close(); } catch {}
    if (monitor.socket && monitor.socket.readyState < WebSocket.CLOSING) {
      if (sendStop && monitor.socket.readyState === WebSocket.OPEN) {
        try { monitor.socket.send(JSON.stringify({ type: "stop" })); } catch {}
      }
      try { monitor.socket.close(1000, "Call monitor stopped by user."); } catch {}
    }
    updateVoiceControls();
    setLiveCallStatus(status);
  }

  async function startLiveCallMonitor() {
    if (state.liveCallMonitor) return;
    if (!navigator.mediaDevices?.getDisplayMedia || !window.WebSocket) {
      setLiveCallStatus("This browser cannot share call audio for monitoring. Use a current Edge or Chrome browser.", "error");
      return;
    }
    let displayStream = null;
    let audioContext = null;
    const videoOptIn = Boolean(byId("chatLiveVideoToggle")?.checked);
    try {
      setLiveCallStatus("Select the active call tab or window and enable audio sharing in the browser prompt.");
      displayStream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
      const audioTracks = displayStream.getAudioTracks();
      if (!audioTracks.length) {
        displayStream.getTracks().forEach((track) => track.stop());
        setLiveCallStatus("No shared audio track was provided. Stop sharing, then choose a call tab/window and enable its audio.", "error");
        return;
      }

      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      audioContext = new AudioContextClass();
      await audioContext.resume();
      const audioStream = new MediaStream(audioTracks);
      const source = audioContext.createMediaStreamSource(audioStream);
      const processor = audioContext.createScriptProcessor(4096, 1, 1);
      const silentOutput = audioContext.createGain();
      silentOutput.gain.value = 0;
      const token = getToken();
      if (!token) throw new Error("Sign in again before starting the call monitor.");
      const wsUrl = `${apiUrl.replace(/^http:/i, "ws:").replace(/^https:/i, "wss:")}/api/audio/live/ws`;
      const socket = new WebSocket(wsUrl);
      socket.binaryType = "arraybuffer";
      const monitor = {
        displayStream, audioContext, source, processor, silentOutput, socket,
        sourceRate: audioContext.sampleRate, chunks: [], queuedSamples: 0,
        authenticated: false, consecutiveSuspicious: 0,
        videoOptIn, videoDisabled: !videoOptIn, consecutiveVisualSuspicious: 0,
      };
      state.liveCallMonitor = monitor;
      updateVoiceControls();

      socket.onopen = () => socket.send(JSON.stringify({ type: "auth", token }));
      socket.onmessage = (event) => {
        let message;
        try { message = JSON.parse(event.data); } catch { return; }
        if (message.type === "ready") {
          monitor.authenticated = true;
          setLiveCallStatus(videoOptIn
            ? "Monitoring shared call audio; experimental sampled video screening is also enabled. Allow a few seconds for results."
            : "Monitoring shared call audio through the configured DeepGuard backend. Allow four seconds for the first window; call video is not analyzed.");
        } else if (message.type === "result") {
          handleLiveCallResult(monitor, message);
        } else if (message.type === "error") {
          void stopLiveCallMonitor({ sendStop: false, status: message.message || "Live call screening stopped because the detector is unavailable." });
        } else if (message.type === "stopped") {
          void stopLiveCallMonitor({ sendStop: false, status: message.message || "Live call screening stopped." });
        }
      };
      socket.onerror = () => {
        if (state.liveCallMonitor === monitor) void stopLiveCallMonitor({ sendStop: false, status: "Could not connect to the local live-call detector. Check that the current DeepGuard backend is running." });
      };
      socket.onclose = (event) => {
        if (state.liveCallMonitor === monitor) {
          const status = event.code === 4401
            ? "The session is invalid or expired. Sign in again before monitoring a call."
            : (event.reason || "The live-call monitor disconnected.");
          void stopLiveCallMonitor({ sendStop: false, status });
        }
      };

      processor.onaudioprocess = (event) => {
        if (state.liveCallMonitor !== monitor || !monitor.authenticated || socket.readyState !== WebSocket.OPEN) return;
        const data = new Float32Array(event.inputBuffer.getChannelData(0));
        monitor.chunks.push(data);
        monitor.queuedSamples += data.length;
        if (monitor.queuedSamples < monitor.sourceRate) return;
        const pcm = encodeLivePcm16(monitor.chunks, monitor.sourceRate);
        monitor.chunks = [];
        monitor.queuedSamples = 0;
        if (!pcm.length) return;
        if (socket.bufferedAmount > 96_000) {
          void stopLiveCallMonitor({ status: "Call audio is arriving faster than the local detector can process it. Monitoring stopped." });
          return;
        }
        try { socket.send(pcm.buffer); }
        catch { void stopLiveCallMonitor({ sendStop: false, status: "Could not send the audio window to the local detector." }); }
      };
      source.connect(processor);
      processor.connect(silentOutput);
      silentOutput.connect(audioContext.destination);
      displayStream.getVideoTracks().forEach((track) => track.addEventListener("ended", () => {
        if (state.liveCallMonitor === monitor) void stopLiveCallMonitor({ sendStop: false, status: "Screen sharing ended; call monitoring stopped." });
      }, { once: true }));
      audioTracks.forEach((track) => track.addEventListener("ended", () => {
        if (state.liveCallMonitor === monitor) void stopLiveCallMonitor({ sendStop: false, status: "Shared call audio ended; monitoring stopped." });
      }, { once: true }));
      if (videoOptIn) void startLiveVideoMonitor(monitor, token);
      else setLiveVideoStatus("Video frame screening is off.");
    } catch (error) {
      displayStream?.getTracks().forEach((track) => track.stop());
      try { await audioContext?.close(); } catch {}
      if (state.liveCallMonitor) await stopLiveCallMonitor({ sendStop: false, status: error.message || "The shared call audio could not be monitored." });
      else setLiveCallStatus(error?.name === "NotAllowedError" ? "Call monitoring was cancelled. Share audio only when you choose to start the monitor." : (error.message || "The shared call audio could not be monitored."), "error");
    }
  }

  async function startVoiceCapture() {
    if (state.capture || state.voiceController) return;
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices?.getUserMedia || !AudioContextClass) {
      setVoiceStatus("This browser does not support local microphone capture.", "error");
      return;
    }
    let requestedStream = null;
    let requestedContext = null;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      requestedStream = stream;
      const context = new AudioContextClass({ sampleRate: 16000 });
      requestedContext = context;
      await context.resume();
      const source = context.createMediaStreamSource(stream);
      const processor = context.createScriptProcessor(2048, 1, 1);
      const silentOutput = context.createGain();
      silentOutput.gain.value = 0;
      const capture = { stream, context, source, processor, silentOutput, chunks: [], sourceRate: context.sampleRate, startedAt: Date.now(), lastSpeechAt: 0, speechDetected: false, timer: 0 };
      processor.onaudioprocess = (event) => {
        const data = new Float32Array(event.inputBuffer.getChannelData(0));
        capture.chunks.push(data);
        let energy = 0;
        for (let i = 0; i < data.length; i += 1) energy += data[i] * data[i];
        const rms = Math.sqrt(energy / Math.max(data.length, 1));
        if (rms > 0.012) { capture.speechDetected = true; capture.lastSpeechAt = Date.now(); }
      };
      source.connect(processor); processor.connect(silentOutput); silentOutput.connect(context.destination);
      capture.timer = window.setInterval(() => {
        const elapsed = Date.now() - capture.startedAt;
        if (elapsed >= 60000 || (!capture.speechDetected && elapsed >= 12000) || (capture.speechDetected && Date.now() - capture.lastSpeechAt >= 1400)) {
          void stopVoiceCapture({ transcribe: true });
        }
      }, 220);
      state.capture = capture;
      updateVoiceControls();
      setVoiceStatus("Listening locally. Speak now; silence stops the recording, or press Stop voice.");
    } catch (error) {
      requestedStream?.getTracks().forEach((track) => track.stop());
      try { await requestedContext?.close(); } catch {}
      const denied = error?.name === "NotAllowedError" || error?.name === "SecurityError";
      setVoiceStatus(denied ? "Microphone permission was denied. Allow access in the browser and try again." : (error?.message || "The microphone could not be started."), "error");
    }
  }

  async function stopVoiceCapture({ transcribe = true } = {}) {
    const capture = state.capture;
    if (!capture) return;
    state.capture = null;
    window.clearInterval(capture.timer);
    capture.processor.onaudioprocess = null;
    try { capture.source.disconnect(); capture.processor.disconnect(); capture.silentOutput.disconnect(); } catch {}
    capture.stream.getTracks().forEach((track) => track.stop());
    try { await capture.context.close(); } catch {}
    updateVoiceControls();
    if (!transcribe) { setVoiceStatus("Voice session stopped."); return; }
    if (!capture.chunks.length || !capture.speechDetected) {
      setVoiceStatus("No speech was detected. Try again closer to the microphone.", "error");
      return;
    }
    const wav = encodePcmWav(capture.chunks, capture.sourceRate);
    const formData = new FormData();
    formData.set("file", wav, "voice-message.wav");
    const controller = new AbortController();
    state.voiceController = controller;
    updateVoiceControls();
    setVoiceStatus("Transcribing with the local Whisper model…");
    try {
      const token = getToken();
      const response = await fetch(route("/api/chat/voice/transcribe"), {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: formData,
        credentials: "omit",
        signal: controller.signal,
      });
      if (!response.ok) {
        let payload = null;
        try { payload = await response.json(); } catch {}
        if (response.status === 401 || response.status === 403) onUnauthorized();
        throw new Error(payload?.detail || `Local transcription failed (HTTP ${response.status}).`);
      }
      const result = await response.json();
      const transcript = String(result?.transcript || "").trim();
      if (!transcript) throw new Error("No speech was recognized. Try recording again.");
      if (input) { input.value = transcript; autoSizeInput(); input.focus(); }
      state.voiceTranscriptPending = true;
      setVoiceStatus("Transcript ready. Review, edit, or cancel it before sending.");
    } catch (error) {
      if (error?.name !== "AbortError") setVoiceStatus(error.message || "Local transcription failed.", "error");
    } finally {
      state.voiceController = null;
      updateVoiceControls();
    }
  }

  function stopVoiceSession() {
    state.continuousVoice = false;
    state.voiceTranscriptPending = false;
    const continuousToggle = byId("chatContinuousVoiceToggle");
    if (continuousToggle) continuousToggle.checked = false;
    if (state.voiceController) state.voiceController.abort();
    if (state.capture) void stopVoiceCapture({ transcribe: false });
    releaseSpeechAudio();
    setVoiceStatus("Voice session stopped.");
    updateVoiceControls();
  }

  async function loadVoiceStatus() {
    if (state.voiceStatusPromise) return state.voiceStatusPromise;
    if (state.voiceStatusCheckedAt && Date.now() - state.voiceStatusCheckedAt < STATUS_CACHE_MS) return state.voiceStatus;
    state.voiceStatusPromise = (async () => {
      try {
        const status = await apiJSON(route("/api/chat/voice/status"));
        state.voiceStatus = status;
        setVoiceStatus(status.message || "Local voice status loaded.", status.voice_ready ? "" : "error");
        updateVoiceControls();
        if (state.messages.length) renderMessages();
      } catch (error) {
        const message = error?.status === 404 ? STALE_API_MESSAGE : (error.message || "Local voice status is unavailable.");
        state.voiceStatus = { provider: "local-only", voice_ready: false, transcription_ready: false, tts_ready: false, message, cloud_fallback: false, audio_retained: false };
        setVoiceStatus(message, "error");
        updateVoiceControls();
        if (state.messages.length) renderMessages();
      } finally {
        state.voiceStatusCheckedAt = Date.now();
        state.voiceStatusPromise = null;
      }
      return state.voiceStatus;
    })();
    return state.voiceStatusPromise;
  }

  function memoryStatus(message = "", tone = "") {
    const node = byId("chatMemoryStatus");
    if (!node) return;
    node.textContent = message;
    if (tone) node.dataset.tone = tone;
    else delete node.dataset.tone;
  }

  function renderMemories() {
    const list = byId("chatMemoryList");
    if (!list) return;
    list.replaceChildren();
    if (!state.memories.length) {
      list.append(el("p", "chat-memory-empty", "No saved memories yet. Add a note above when you want DeepGuard AI to use it."));
      return;
    }
    for (const memory of state.memories) {
      const item = el("article", "chat-memory-item");
      item.append(el("header", "", memory.category));
      item.append(el("p", "", memory.content));
      const actions = el("div", "chat-memory-item-actions");
      const edit = el("button", "", "Edit");
      edit.type = "button";
      edit.addEventListener("click", () => {
        state.editingMemoryId = memory.id;
        byId("chatMemoryCategory").value = memory.category;
        byId("chatMemoryContent").value = memory.content;
        byId("chatMemoryForm").querySelector("button[type=submit]").textContent = "Update memory";
        byId("chatMemoryCancelEdit").hidden = false;
        byId("chatMemoryContent").focus();
      });
      const remove = el("button", "", "Forget");
      remove.type = "button";
      remove.addEventListener("click", async () => {
        try {
          await apiJSON(route(`${ROUTES.memories}/${encodeURIComponent(memory.id)}`), { method: "DELETE" });
          await loadMemories();
          memoryStatus("Memory deleted.");
        } catch (error) { memoryStatus(error.message || "Could not delete this memory.", "error"); }
      });
      actions.append(edit, remove); item.append(actions); list.append(item);
    }
  }

  async function loadMemories() {
    const payload = await apiJSON(route(ROUTES.memories));
    state.memories = Array.isArray(payload?.memories) ? payload.memories : [];
    renderMemories();
  }

  function resetMemoryEditor() {
    state.editingMemoryId = "";
    byId("chatMemoryForm")?.reset();
    const submit = byId("chatMemoryForm")?.querySelector("button[type=submit]");
    if (submit) submit.textContent = "Save memory";
    if (byId("chatMemoryCancelEdit")) byId("chatMemoryCancelEdit").hidden = true;
  }

  async function openMemoryPanel() {
    byId("chatMemoryOverlay").hidden = false;
    memoryStatus("Loading saved memories…");
    try { await loadMemories(); memoryStatus(""); }
    catch (error) { memoryStatus(error.message || "Could not load saved memories.", "error"); }
    byId("chatMemoryContent")?.focus();
  }
  const setBusy = (busy) => {
    state.busy = busy;
    byId("chatSendButton").disabled = busy;
    byId("chatStopButton").hidden = !busy;
    byId("chatAttachButton").disabled = busy;
    byId("chatAnalysisMode").disabled = busy;
  };

  function updateThemeButton() {
    document.documentElement.dataset.theme = state.theme;
    const button = byId("themeToggleButton");
    if (!button) return;
    const dark = state.theme === "dark";
    button.setAttribute("aria-label", `Switch to ${dark ? "light" : "dark"} theme`);
    button.replaceChildren(el("span", "theme-icon", dark ? "☼" : "◐"), el("span", "", "Theme"));
  }

  function setTheme(next) {
    state.theme = next === "dark" ? "dark" : "light";
    try { window.localStorage.setItem("deepguard_theme", state.theme); } catch {}
    updateThemeButton();
  }

  function renderCaseOptions() {
    const select = byId("chatCaseSelect");
    if (!select) return;
    const selected = getActiveCase()?.id || "";
    select.replaceChildren();
    select.append(new Option("General conversation", ""));
    for (const record of (getCases() || []).filter((item) => item && item.id && !item.archived_at)) {
      select.append(new Option(`${record.case_number || "Case"} · ${record.title || "Untitled"}`, record.id));
    }
    select.value = state.current?.case_id || selected;
    select.disabled = Boolean(state.current);
    const context = state.current?.case_id
      ? (getCases() || []).find((item) => item.id === state.current.case_id)
      : null;
    const title = byId("chatConversationTitle");
    if (title) title.textContent = state.current?.title || (context ? `Case · ${context.case_number}` : "Forensic assistant");
  }

  async function loadConversations(query = "") {
    const path = `${ROUTES.conversations}${query ? `?q=${encodeURIComponent(query)}` : ""}`;
    const payload = await apiJSON(route(path));
    state.conversations = Array.isArray(payload?.conversations) ? payload.conversations : [];
    renderHistory();
  }

  function renderProviderStatus(result) {
    state.diagnostics = result;
    state.externalProvider = result?.external_provider !== false;
    state.providerConfigured = Boolean(result?.configured);
    const wrap = byId("chatExternalConsentWrap");
    if (wrap) wrap.hidden = !state.externalProvider || !state.providerConfigured;
    const status = byId("chatProviderStatus");
    if (!status) return;
    const provider = result?.provider || "configured provider";
    const model = result?.model || "model unavailable";
    if (result?.error_code === "missing_credentials") status.textContent = `${provider} · credentials missing`;
    else if (result?.error_code === "sdk_missing") status.textContent = `${provider} · SDK not installed`;
    else if (!result?.configured) status.textContent = `${provider} · configuration incomplete`;
    else if (result?.connectivity === "available") status.textContent = `${provider} · ${model} · connected`;
    else if (result?.error_code && result?.connectivity !== "not_checked") status.textContent = `${provider} · ${result.message || result.error_code}`;
    else if (result?.connectivity === "failed") status.textContent = `${provider} · ${result.message || result.error_code || "unavailable"}`;
    else status.textContent = `${provider} · ${model} · configured, not checked`;
  }

  async function loadProviderStatus({ force = false } = {}) {
    if (state.providerStatusPromise) return state.providerStatusPromise;
    if (!force && state.providerStatusCheckedAt && Date.now() - state.providerStatusCheckedAt < STATUS_CACHE_MS) return state.diagnostics;
    state.providerStatusPromise = (async () => {
      try {
        const result = await apiJSON(route("/api/chat/diagnostics"));
        renderProviderStatus(result);
      } catch (error) {
        const missingRoute = error?.status === 404;
        const message = missingRoute ? STALE_API_MESSAGE : (error.message || "Provider status could not be loaded.");
        renderProviderStatus({
          provider: "AI provider",
          model: "status unavailable",
          configured: true,
          external_provider: true,
          sdk_installed: true,
          connectivity: "failed",
          error_code: missingRoute ? "diagnostics_route_missing" : "diagnostics_unavailable",
          message,
        });
      } finally {
        state.providerStatusCheckedAt = Date.now();
        state.providerStatusPromise = null;
      }
      return state.diagnostics;
    })();
    return state.providerStatusPromise;
  }

  async function checkProvider() {
    if (state.providerCheckInFlight) return;
    if (state.providerCheckCooldownUntil > Date.now()) {
      setStatus(STALE_API_MESSAGE, "error");
      return;
    }
    state.providerCheckInFlight = true;
    const button = byId("chatProviderCheckButton");
    if (button) { button.disabled = true; button.textContent = "Checking…"; }
    try {
      const result = await apiJSON(route("/api/chat/diagnostics/check"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ test_generation: true }),
      });
      state.providerCheckCooldownUntil = 0;
      renderProviderStatus(result);
      setStatus(result.message || "Provider diagnostic completed.", result.error_code ? "error" : "");
    } catch (error) {
      const missingRoute = error?.status === 404;
      const message = missingRoute ? STALE_API_MESSAGE : (error.message || "Provider diagnostic failed.");
      if (missingRoute) {
        state.providerCheckCooldownUntil = Date.now() + STATUS_CACHE_MS;
        renderProviderStatus({
          ...(state.diagnostics || {}),
          provider: state.diagnostics?.provider || "AI provider",
          model: state.diagnostics?.model || "status unavailable",
          configured: state.diagnostics?.configured ?? true,
          external_provider: state.diagnostics?.external_provider ?? true,
          connectivity: "failed",
          connectivity_checked: false,
          test_generation: "not_requested",
          error_code: "diagnostics_route_missing",
          message,
        });
      }
      setStatus(message, "error");
    } finally {
      state.providerCheckInFlight = false;
      if (button) { button.disabled = false; button.textContent = "Test AI connection"; }
    }
  }

  function renderHistory() {
    const list = byId("chatHistoryList");
    if (!list) return;
    list.replaceChildren();
    if (!state.conversations.length) {
      list.append(el("p", "chat-history-empty", "No conversations found. Start a new chat to begin an investigation."));
      return;
    }
    const groups = new Map();
    const today = new Date();
    const yesterday = new Date(today);
    yesterday.setDate(today.getDate() - 1);
    const weekAgo = new Date(today);
    weekAgo.setDate(today.getDate() - 7);
    for (const conversation of state.conversations) {
      const updated = new Date(conversation.updated_at);
      const sameDay = (left, right) => left.getFullYear() === right.getFullYear() && left.getMonth() === right.getMonth() && left.getDate() === right.getDate();
      const group = Number.isNaN(updated.getTime()) ? "Older" : sameDay(updated, today) ? "Today" : sameDay(updated, yesterday) ? "Yesterday" : updated >= weekAgo ? "Previous 7 days" : "Older";
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(conversation);
    }
    const order = ["Today", "Yesterday", "Previous 7 days", "Older"];
    for (const group of order) {
      if (!groups.has(group)) continue;
      list.append(el("span", "chat-section-label chat-history-group", group.toUpperCase()));
      for (const conversation of groups.get(group)) {
      const item = el("div", `chat-history-item${state.current?.id === conversation.id ? " is-active" : ""}`);
      const open = el("button", "chat-history-main");
      open.type = "button";
      open.setAttribute("aria-current", String(state.current?.id === conversation.id));
      open.addEventListener("click", () => { void loadConversation(conversation.id); closeMobileSidebar(); });
      open.append(el("strong", "", conversation.title || "New conversation"));
      open.append(el("small", "", formatDate(conversation.updated_at)));
      const actions = el("div", "chat-history-actions");
      const rename = el("button", "chat-history-action", "···");
      rename.type = "button";
      rename.setAttribute("aria-label", `Rename ${conversation.title || "conversation"}`);
      rename.title = "Rename conversation";
      rename.addEventListener("click", () => showRename(conversation));
      const remove = el("button", "chat-history-action", "×");
      remove.type = "button";
      remove.setAttribute("aria-label", `Delete ${conversation.title || "conversation"}`);
      remove.title = "Delete conversation";
      remove.addEventListener("click", () => { void deleteConversation(conversation); });
      actions.append(rename, remove);
      item.append(open, actions);
      list.append(item);
      }
    }
  }

  async function newConversation() {
    if (state.busy) return;
    setStatus("");
    const response = await apiJSON(route(ROUTES.conversations), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ case_id: getActiveCase()?.id || null }),
    });
    state.current = response;
    state.messages = [];
    state.editingMessageId = "";
    state.pendingClientMessageId = "";
    state.pendingClientMessageContent = "";
    state.pendingEvidenceIds = [];
    renderCaseOptions();
    renderMessages();
    await loadConversations(byId("chatHistorySearch")?.value || "");
    input?.focus();
    closeMobileSidebar();
  }

  async function loadConversation(conversationId) {
    if (state.busy) return;
    setStatus("");
    try {
      const payload = await apiJSON(route(`${ROUTES.conversations}/${encodeURIComponent(conversationId)}`));
      state.current = payload;
      state.messages = Array.isArray(payload?.messages) ? payload.messages : [];
      state.editingMessageId = "";
      renderCaseOptions();
      renderMessages();
      renderHistory();
    } catch (error) {
      setStatus(error.message || "Could not load this conversation.", "error");
    }
  }

  function showRename(conversation) {
    const item = [...(byId("chatHistoryList")?.children || [])].find((node) => node.querySelector("strong")?.textContent === conversation.title);
    if (!item) return;
    const button = item.querySelector(".chat-history-main");
    button.replaceChildren();
    const field = el("input", "chat-rename-input");
    field.value = conversation.title || "";
    field.setAttribute("aria-label", "Conversation title");
    const save = el("button", "chat-history-action", "✓");
    save.type = "button";
    save.setAttribute("aria-label", "Save conversation title");
    const cancel = el("button", "chat-history-action", "×");
    cancel.type = "button";
    cancel.setAttribute("aria-label", "Cancel rename");
    const actions = item.querySelector(".chat-history-actions");
    actions.replaceChildren(save, cancel);
    save.addEventListener("click", async () => {
      const title = field.value.trim();
      if (!title) { field.focus(); return; }
      try {
        await apiJSON(route(`${ROUTES.conversations}/${encodeURIComponent(conversation.id)}`), {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title }),
        });
        if (state.current?.id === conversation.id) state.current.title = title;
        await loadConversations(byId("chatHistorySearch")?.value || "");
        renderCaseOptions();
      } catch (error) { setStatus(error.message || "Could not rename this conversation.", "error"); }
    });
    cancel.addEventListener("click", () => renderHistory());
    field.addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault(); save.click(); }
      if (event.key === "Escape") renderHistory();
    });
    field.addEventListener("click", (event) => event.stopPropagation());
    button.addEventListener("click", (event) => event.stopPropagation(), { once: true });
    field.focus();
    field.select();
  }

  async function deleteConversation(conversation) {
    if (state.busy) return;
    if (!window.confirm(`Delete “${conversation.title || "New conversation"}” and its chat messages? Evidence and case records will remain.`)) return;
    try {
      await apiJSON(route(`${ROUTES.conversations}/${encodeURIComponent(conversation.id)}`), { method: "DELETE" });
      if (state.current?.id === conversation.id) {
        state.current = null;
        state.messages = [];
        renderCaseOptions();
        renderMessages();
      }
      await loadConversations(byId("chatHistorySearch")?.value || "");
    } catch (error) { setStatus(error.message || "Could not delete this conversation.", "error"); }
  }

  function renderMessageAttachments(container, attachments) {
    if (!Array.isArray(attachments) || !attachments.length) return;
    const row = el("div", "chat-message-attachments");
    for (const attachment of attachments) {
      if (!attachment || typeof attachment !== "object") continue;
      const chip = el("span", "chat-attachment-chip");
      chip.append(el("strong", "", attachment.modality || "Evidence"));
      chip.append(document.createTextNode(attachment.filename || attachment.evidence_id || "Linked record"));
      row.append(chip);
    }
    container.append(row);
  }

  function messageAction(label, onClick, title = label) {
    const button = el("button", "chat-message-action", label);
    button.type = "button";
    button.title = title;
    button.addEventListener("click", onClick);
    return button;
  }

  function renderMessage(message, index) {
    const isUser = message.role === "user";
    const article = el("article", `chat-message chat-message-${isUser ? "user" : "assistant"}`);
    article.dataset.messageId = message.id || "";
    const label = el("div", "chat-message-label");
    label.append(el("span", "chat-message-mark", isUser ? "YOU" : "DG"));
    label.append(document.createTextNode(isUser ? "YOU" : "DEEPGUARD AI"));
    if (message.status === "generating") label.append(el("span", "", " · GENERATING"));
    article.append(label);

    if (state.editingMessageId === message.id) {
      const editor = el("textarea", "chat-message-edit");
      editor.value = message.content || "";
      const controls = el("div", "chat-message-edit-actions");
      controls.append(messageAction("Save and resubmit", () => { void sendMessage({ content: editor.value, editMessageId: message.id }); }));
      controls.append(messageAction("Cancel", () => { state.editingMessageId = ""; renderMessages(); }));
      article.append(editor, controls);
      return article;
    }

    const body = el("div", "chat-message-body");
    if (isUser) {
      body.textContent = message.content || "";
    } else if (message.status === "generating" && !message.content) {
      const typing = el("span", "chat-typing");
      typing.setAttribute("aria-label", "DeepGuard AI is generating a response");
      typing.append(el("span"), el("span"), el("span"));
      body.append(typing);
    } else {
      const markdown = el("div", "chat-md");
      renderMarkdown(markdown, message.content || "");
      body.append(markdown);
    }
    renderMessageAttachments(body, message.attachments);
    if (message.status === "failed") body.append(el("p", "chat-message-error", message.errorMessage || "The response could not be completed. Retry when the provider is available."));
    if (message.status === "interrupted") body.append(el("p", "chat-message-error", "Generation stopped before the response was complete."));
    article.append(body);

    const actions = el("div", "chat-message-actions");
    if (isUser) {
      actions.append(messageAction("Edit", () => { state.editingMessageId = message.id; renderMessages(); }, "Edit and resubmit this message"));
    } else if (message.content) {
      actions.append(messageAction("Copy", async () => {
        try { await navigator.clipboard.writeText(message.content); setStatus("Response copied."); }
        catch { setStatus("Clipboard access is unavailable in this browser.", "error"); }
      }));
      if (message.status !== "generating") {
        if (state.voiceStatus?.tts_ready !== false) {
          actions.append(messageAction("Speak", () => { void speakLocally(message.content); }, "Read this response using local Windows speech"));
        }
      }
    }
    const isLatestAssistant = !isUser && !state.messages.slice(index + 1).some((item) => item.role === "assistant");
    if (!isUser && isLatestAssistant && message.status !== "generating") {
      actions.append(messageAction("Regenerate", () => { void regenerate(); }, "Regenerate this response"));
    }
    if (actions.childElementCount) article.append(actions);
    return article;
  }

  function renderMessages({ scroll = false } = {}) {
    const list = byId("chatMessages");
    if (!list) return;
    list.replaceChildren();
    state.messages.forEach((message, index) => list.append(renderMessage(message, index)));
    byId("chatWelcome").hidden = state.messages.length > 0;
    const scroller = byId("chatMessageScroll");
    if (scroll && scroller) scroller.scrollTop = scroller.scrollHeight;
    updateSendState();
  }

  function updateSendState() {
    const hasText = Boolean(input?.value.trim());
    byId("chatSendButton").disabled = state.busy || (!hasText && !state.selectedFile);
  }

  function currentMode() {
    return ANALYSIS_MODES[modeSelect?.value] || ANALYSIS_MODES.image;
  }

  function renderAttachmentPreview() {
    const preview = byId("chatAttachmentPreview");
    preview.replaceChildren();
    preview.hidden = !state.selectedFile;
    if (!state.selectedFile) return;
    const mode = currentMode();
    preview.append(el("span", "chat-message-mark", mode.label.slice(0, 2).toUpperCase()));
    preview.append(el("strong", "", state.selectedFile.name));
    preview.append(el("small", "", `${mode.label} · ${formatBytes(state.selectedFile.size)}`));
    const remove = el("button", "chat-attachment-remove", "×");
    remove.type = "button";
    remove.setAttribute("aria-label", "Remove selected evidence file");
    remove.addEventListener("click", () => {
      state.selectedFile = null;
      fileInput.value = "";
      renderAttachmentPreview();
      updateSendState();
    });
    preview.append(remove);
  }

  function validateSelectedFile(file) {
    const mode = currentMode();
    const extension = file.name.split(".").pop()?.toLowerCase() || "";
    if (!mode.extensions.includes(extension)) return `Choose a ${mode.label} file with one of these extensions: ${mode.extensions.join(", ")}.`;
    if (!file.size) return "The selected file is empty.";
    if (file.size > mode.maxBytes) return `The selected file exceeds this analyzer's ${formatBytes(mode.maxBytes)} limit.`;
    return "";
  }

  async function uploadEvidence(file, conversation) {
    const modeKey = modeSelect.value;
    const mode = ANALYSIS_MODES[modeKey];
    if (!conversation.case_id) throw new Error("Attach a case to this conversation before uploading forensic evidence. Start a new chat after selecting a case.");
    const selectedCase = (getCases() || []).find((item) => item.id === conversation.case_id);
    if (selectedCase?.archived_at) throw new Error("This case is archived. Restore it before analyzing new evidence.");
    const validation = validateSelectedFile(file);
    if (validation) throw new Error(validation);
    const formData = new FormData();
    formData.append("file", file, file.name);
    formData.append("case_id", conversation.case_id);
    setStatus(`Running the existing ${mode.label} analysis service…`);
    const result = await apiJSON(route(ROUTES[modeKey]), { method: "POST", body: formData });
    if (typeof result?.evidence_id !== "string" || !result.evidence_id) {
      throw new Error("The analyzer response did not include a stored evidence reference.");
    }
    return result.evidence_id;
  }

  async function ensureConversation() {
    if (state.current) return state.current;
    const response = await apiJSON(route(ROUTES.conversations), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ case_id: getActiveCase()?.id || null }),
    });
    state.current = response;
    renderCaseOptions();
    return response;
  }

  async function sendMessage({ content = input?.value || "", editMessageId = "" } = {}) {
    if (state.busy) return;
    let messageText = String(content || "").trim();
    if (!messageText && !state.selectedFile) return;
    if (!messageText && state.selectedFile) {
      messageText = `Please explain the stored ${currentMode().label.toLowerCase()} analysis findings and their limitations.`;
    }
    if (messageText.length > 8000) {
      setStatus("Message exceeds the configured 8,000-character chat limit.", "error");
      return;
    }
    const externalConsent = Boolean(byId("chatExternalConsent")?.checked);
    if (state.providerConfigured && state.externalProvider && !externalConsent) {
      setStatus("Confirm external AI processing before sending this message.", "error");
      byId("chatExternalConsent")?.focus();
      return;
    }
    if (!editMessageId && (!state.pendingClientMessageId || state.pendingClientMessageContent !== messageText)) {
      state.pendingClientMessageId = typeof window.crypto?.randomUUID === "function"
        ? window.crypto.randomUUID()
        : `dg-${Date.now()}-${Math.random().toString(16).slice(2)}`;
      state.pendingClientMessageContent = messageText;
    }
    setStatus("");
    setBusy(true);
    try {
      if (state.selectedFile && !state.current && !getActiveCase()?.id) {
        throw new Error("Select a case before attaching forensic evidence, then start a new chat.");
      }
      const conversation = await ensureConversation();
      let evidenceIds = [...state.pendingEvidenceIds];
      if (state.selectedFile) {
        const file = state.selectedFile;
        const evidenceId = await uploadEvidence(file, conversation);
        evidenceIds = [evidenceId];
        state.pendingEvidenceIds = evidenceIds;
        state.selectedFile = null;
        fileInput.value = "";
        renderAttachmentPreview();
      } else if (editMessageId) {
        const previous = state.messages.find((message) => message.id === editMessageId);
        evidenceIds = (previous?.attachments || []).map((item) => item?.evidence_id).filter(Boolean);
      }
      if (editMessageId) state.editingMessageId = "";
      const accepted = await streamRequest(
        `${ROUTES.conversations}/${encodeURIComponent(conversation.id)}/messages`,
        {
          content: messageText,
          evidence_ids: evidenceIds,
          external_provider_consent: externalConsent,
          ...(editMessageId ? { edit_message_id: editMessageId } : { client_message_id: state.pendingClientMessageId }),
        },
      );
      if (accepted) {
        state.pendingClientMessageId = "";
        state.pendingClientMessageContent = "";
        state.pendingEvidenceIds = [];
        if (input && !editMessageId) { input.value = ""; autoSizeInput(); }
        const latestAssistant = [...state.messages].reverse().find((item) => item.role === "assistant" && item.status === "complete");
        if (state.voiceReplies && state.voiceStatus?.tts_ready !== false && latestAssistant?.content) {
          void speakLocally(latestAssistant.content, { continueAfter: state.continuousVoice && state.voiceTranscriptPending });
          state.voiceTranscriptPending = false;
        }
      }
    } catch (error) {
      setStatus(error.message || "The message could not be sent.", "error");
    } finally {
      setBusy(false);
      updateSendState();
    }
  }

  function handleEvent(eventName, payload, assistant) {
    if (eventName === "meta" && typeof payload?.message_id === "string") {
      assistant.id = payload.message_id;
    } else if (eventName === "status") {
      setStatus(payload?.message || "DeepGuard AI is working…");
    } else if (eventName === "delta") {
      if (typeof payload?.text === "string") assistant.content += payload.text;
      assistant.status = "generating";
      renderMessages({ scroll: true });
    } else if (eventName === "tool_status") {
      setStatus(payload?.message || "Retrieving authorized evidence records…");
    } else if (eventName === "done") {
      assistant.status = "complete";
      assistant.id = payload?.message_id || assistant.id;
      setStatus("");
      renderMessages({ scroll: true });
    } else if (eventName === "error") {
      assistant.status = "failed";
      assistant.errorMessage = payload?.message || "AI generation failed. Retry when the provider is available.";
      setStatus(assistant.errorMessage, "error");
      renderMessages({ scroll: true });
    }
  }

  async function streamRequest(path, body = null, method = "POST") {
    const userMessage = body && typeof body.content === "string" && !body.edit_message_id
      ? { id: body.client_message_id || `local-user-${Date.now()}`, client_message_id: body.client_message_id || null, role: "user", content: body.content, status: "complete", attachments: [] }
      : null;
    if (body?.edit_message_id) {
      const targetIndex = state.messages.findIndex((item) => item.id === body.edit_message_id);
      if (targetIndex >= 0) {
        state.messages[targetIndex].content = body.content;
        state.messages.splice(targetIndex + 1);
      }
    } else if (userMessage) {
      const existingIndex = body.client_message_id
        ? state.messages.findIndex((item) => item.role === "user" && item.client_message_id === body.client_message_id)
        : -1;
      if (existingIndex >= 0) {
        userMessage.id = state.messages[existingIndex].id;
        state.messages[existingIndex].content = body.content;
        state.messages = state.messages.filter((item) => !String(item.id).startsWith("local-assistant-"));
      } else {
        state.messages.push(userMessage);
      }
    }
    state.messages = state.messages.filter((item) => !String(item.id).startsWith("local-assistant-"));
    let assistant = userMessage
      ? state.messages.find((item) => item.role === "assistant" && item.reply_to_message_id === userMessage.id)
      : null;
    if (assistant) {
      assistant.content = "";
      assistant.status = "generating";
      delete assistant.errorMessage;
    } else {
      assistant = { id: `local-assistant-${Date.now()}`, role: "assistant", content: "", status: "generating", attachments: [] };
      state.messages.push(assistant);
    }
    renderMessages({ scroll: true });
    state.controller = new AbortController();
    let accepted = false;

    try {
      const token = getToken();
      const response = await fetch(route(path), {
        method,
        headers: {
          Accept: "text/event-stream",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
          ...(body ? { "Content-Type": "application/json" } : {}),
        },
        ...(body ? { body: JSON.stringify(body) } : {}),
        credentials: "omit",
        signal: state.controller.signal,
      });
      if (!response.ok) {
        let payload = null;
        try { payload = await response.json(); } catch {}
        if (response.status === 401 || response.status === 403) onUnauthorized();
        throw new Error(payload?.detail || `Chat request failed (HTTP ${response.status}).`);
      }
      accepted = true;
      if (body && input && !body.edit_message_id && input.value.trim() === body.content) {
        input.value = "";
        autoSizeInput();
      }
      if (!response.body) throw new Error("The browser did not provide a streaming response body.");

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let receivedDone = false;
      const consumeBlock = (block) => {
        if (!block.trim()) return;
        let eventName = "message";
        const data = [];
        for (const line of block.split(/\r?\n/)) {
          if (line.startsWith("event:")) eventName = line.slice(6).trim();
          else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
        }
        if (!data.length) return;
        let payload;
        try { payload = JSON.parse(data.join("\n")); }
        catch { payload = { message: data.join("\n") }; }
        handleEvent(eventName, payload, assistant);
        if (eventName === "done") receivedDone = true;
      };

      while (true) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
        let boundary = buffer.search(/\r?\n\r?\n/);
        while (boundary >= 0) {
          const block = buffer.slice(0, boundary);
          const boundaryMatch = buffer.slice(boundary).match(/^\r?\n\r?\n/);
          buffer = buffer.slice(boundary + (boundaryMatch?.[0].length || 2));
          consumeBlock(block);
          boundary = buffer.search(/\r?\n\r?\n/);
        }
        if (done) break;
      }
      if (buffer.trim()) consumeBlock(buffer);
      if (!receivedDone && assistant.status === "generating") {
        assistant.status = "interrupted";
        setStatus("The response ended before completion.", "error");
      }
    } catch (error) {
      if (error?.name === "AbortError") {
        assistant.status = "interrupted";
        setStatus("Generation stopped.");
      } else {
        assistant.status = "failed";
        assistant.errorMessage = error.message || "The chat request could not be completed.";
        setStatus(assistant.errorMessage, "error");
      }
      if (userMessage && !state.current) state.messages = state.messages.filter((item) => item !== userMessage);
    } finally {
      state.controller = null;
      if (state.current) {
        try {
          const loaded = await apiJSON(route(`${ROUTES.conversations}/${encodeURIComponent(state.current.id)}`));
          state.current = loaded;
          state.messages = Array.isArray(loaded.messages) ? loaded.messages : state.messages;
          renderCaseOptions();
        } catch {}
        try { await loadConversations(byId("chatHistorySearch")?.value || ""); } catch {}
      }
      renderMessages({ scroll: true });
    }
    return accepted;
  }

  async function regenerate() {
    if (!state.current || state.busy) return;
    const previous = [...state.messages].reverse().find((message) => message.role === "assistant");
    if (previous) state.messages = state.messages.filter((message) => message.id !== previous.id);
    setBusy(true);
    setStatus("");
    try {
      await streamRequest(`${ROUTES.conversations}/${encodeURIComponent(state.current.id)}/regenerate`, {
        external_provider_consent: Boolean(byId("chatExternalConsent")?.checked),
      }, "POST");
    } catch (error) { setStatus(error.message || "Could not regenerate the response.", "error"); }
    finally { setBusy(false); updateSendState(); }
  }

  function closeMobileSidebar() {
    const sidebar = byId("chatSidebar");
    sidebar?.classList.remove("is-open");
    byId("chatSidebarToggle")?.setAttribute("aria-expanded", "false");
  }

  function autoSizeInput() {
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
    updateSendState();
  }

  function initialize() {
    try { state.theme = window.localStorage.getItem("deepguard_theme") === "dark" ? "dark" : "light"; } catch {}
    try {
      state.voiceReplies = window.localStorage.getItem("deepguard_voice_replies") === "true";
      state.continuousVoice = window.localStorage.getItem("deepguard_continuous_voice") === "true";
    } catch {}
    if (byId("chatSpeakRepliesToggle")) byId("chatSpeakRepliesToggle").checked = state.voiceReplies;
    if (byId("chatContinuousVoiceToggle")) byId("chatContinuousVoiceToggle").checked = state.continuousVoice;
    updateThemeButton();
    byId("themeToggleButton")?.addEventListener("click", () => setTheme(state.theme === "dark" ? "light" : "dark"));
    byId("chatProviderCheckButton")?.addEventListener("click", () => { void checkProvider(); });
    byId("chatVoiceButton")?.addEventListener("click", () => {
      if (state.capture) void stopVoiceCapture();
      else void startVoiceCapture();
    });
    byId("chatLiveCallButton")?.addEventListener("click", () => { void startLiveCallMonitor(); });
    byId("chatStopLiveCallButton")?.addEventListener("click", () => { void stopLiveCallMonitor(); });
    byId("chatStopVoiceButton")?.addEventListener("click", stopVoiceSession);
    byId("chatPauseVoiceButton")?.addEventListener("click", () => {
      if (!state.speechAudio) return;
      if (state.speechAudio.paused) {
        void state.speechAudio.play().then(() => setVoiceStatus("Speaking with local Windows voice…")).catch(() => setVoiceStatus("Browser audio playback failed.", "error"));
      } else {
        state.speechAudio.pause();
        setVoiceStatus("Speech paused.");
      }
      updateVoiceControls();
    });
    byId("chatSpeakRepliesToggle")?.addEventListener("change", (event) => {
      state.voiceReplies = Boolean(event.currentTarget.checked);
      try { window.localStorage.setItem("deepguard_voice_replies", String(state.voiceReplies)); } catch {}
      if (!state.voiceReplies) releaseSpeechAudio();
    });
    byId("chatContinuousVoiceToggle")?.addEventListener("change", (event) => {
      state.continuousVoice = Boolean(event.currentTarget.checked);
      try { window.localStorage.setItem("deepguard_continuous_voice", String(state.continuousVoice)); } catch {}
      if (state.continuousVoice) setVoiceStatus("Continuous voice is enabled. Press Voice input to start the mic; transcripts remain reviewable before sending.");
      else setVoiceStatus("Continuous voice is off.");
      updateVoiceControls();
    });
    byId("chatMemoriesButton")?.addEventListener("click", () => { void openMemoryPanel(); });
    byId("chatMemoryClose")?.addEventListener("click", () => { byId("chatMemoryOverlay").hidden = true; resetMemoryEditor(); });
    byId("chatMemoryOverlay")?.addEventListener("click", (event) => {
      if (event.target === byId("chatMemoryOverlay")) { byId("chatMemoryOverlay").hidden = true; resetMemoryEditor(); }
    });
    byId("chatMemoryCancelEdit")?.addEventListener("click", () => { resetMemoryEditor(); memoryStatus("Editing cancelled."); });
    byId("chatMemoryForm")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const payload = { category: byId("chatMemoryCategory").value, content: byId("chatMemoryContent").value.trim() };
      const editing = Boolean(state.editingMemoryId);
      memoryStatus(editing ? "Updating memory…" : "Saving memory…");
      try {
        await apiJSON(route(editing ? `${ROUTES.memories}/${encodeURIComponent(state.editingMemoryId)}` : ROUTES.memories), {
          method: editing ? "PATCH" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        resetMemoryEditor();
        await loadMemories();
        memoryStatus(editing ? "Memory updated." : "Memory saved.");
      } catch (error) { memoryStatus(error.message || "Could not save this memory.", "error"); }
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && byId("chatMemoryOverlay") && !byId("chatMemoryOverlay").hidden) {
        byId("chatMemoryOverlay").hidden = true;
        resetMemoryEditor();
      }
    });
    byId("chatNewButton")?.addEventListener("click", () => { void newConversation().catch((error) => setStatus(error.message || "Could not start a new chat.", "error")); });
    byId("chatDeskButton")?.addEventListener("click", () => onOpenWorkspace("casesPanel"));
    byId("chatCaseSelect")?.addEventListener("change", (event) => onCaseChange(event.currentTarget.value || null));
    byId("chatSidebarToggle")?.addEventListener("click", () => {
      const sidebar = byId("chatSidebar");
      const open = !sidebar.classList.contains("is-open");
      sidebar.classList.toggle("is-open", open);
      byId("chatSidebarToggle").setAttribute("aria-expanded", String(open));
    });
    byId("chatHistorySearch")?.addEventListener("input", () => {
      if (state.searchTimer) window.clearTimeout(state.searchTimer);
      state.searchTimer = window.setTimeout(() => { void loadConversations(byId("chatHistorySearch").value.trim()).catch((error) => setStatus(error.message, "error")); }, 180);
    });
    for (const prompt of document.querySelectorAll(".chat-prompt")) {
      prompt.addEventListener("click", () => {
        input.value = prompt.dataset.prompt || "";
        autoSizeInput();
        input.focus();
      });
    }
    byId("chatAttachButton")?.addEventListener("click", () => {
      fileInput.accept = currentMode().accept;
      fileInput.click();
    });
    modeSelect?.addEventListener("change", () => {
      fileInput.accept = currentMode().accept;
      renderAttachmentPreview();
    });
    fileInput?.addEventListener("change", () => {
      const file = fileInput.files?.[0] || null;
      const error = file ? validateSelectedFile(file) : "";
      if (error) {
        fileInput.value = "";
        state.selectedFile = null;
        renderAttachmentPreview();
        setStatus(error, "error");
      } else {
        state.selectedFile = file;
        setStatus("");
        renderAttachmentPreview();
      }
      updateSendState();
    });
    input?.addEventListener("input", autoSizeInput);
    input?.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        form?.requestSubmit();
      }
    });
    form?.addEventListener("submit", (event) => {
      event.preventDefault();
      const edited = state.editingMessageId;
      void sendMessage({ content: edited ? byId("chatMessages").querySelector(".chat-message-edit")?.value || "" : input.value, editMessageId: edited });
    });
    byId("chatStopButton")?.addEventListener("click", () => state.controller?.abort());
    fileInput.accept = currentMode().accept;
    renderCaseOptions();
    renderMessages();
  }

  initialize();

  return {
    async load() {
      renderCaseOptions();
      await loadProviderStatus();
      await loadVoiceStatus();
      try { await loadConversations(); }
      catch (error) { setStatus(error.message || "Could not load conversation history.", "error"); }
    },
    reset() {
      state.controller?.abort();
      stopVoiceSession();
      void stopLiveCallMonitor();
      state.current = null;
      state.messages = [];
      state.conversations = [];
      state.selectedFile = null;
      state.busy = false;
      state.editingMessageId = "";
      state.pendingClientMessageId = "";
      state.pendingClientMessageContent = "";
      state.pendingEvidenceIds = [];
      state.memories = [];
      state.editingMemoryId = "";
      if (byId("chatMemoryOverlay")) byId("chatMemoryOverlay").hidden = true;
      if (fileInput) fileInput.value = "";
      if (input) input.value = "";
      renderAttachmentPreview();
      renderCaseOptions();
      renderHistory();
      renderMessages();
      setStatus("");
      closeMobileSidebar();
    },
    refreshContext() { renderCaseOptions(); },
    switchWorkspace(panel) { onOpenWorkspace(panel); },
  };
}

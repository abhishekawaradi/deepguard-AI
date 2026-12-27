const byId = (id) => document.getElementById(id);
const el = (tag, className = "", text = "") => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
};

function encodePcm16(chunks, sourceRate) {
  const sampleCount = chunks.reduce((sum, chunk) => sum + chunk.length, 0);
  const samples = new Float32Array(sampleCount);
  let offset = 0;
  for (const chunk of chunks) { samples.set(chunk, offset); offset += chunk.length; }
  const result = new Int16Array(Math.floor(sampleCount * 16000 / sourceRate));
  for (let index = 0; index < result.length; index += 1) {
    const position = index * sourceRate / 16000;
    const left = Math.floor(position);
    const fraction = position - left;
    const value = (samples[left] || 0) * (1 - fraction)
      + (samples[Math.min(left + 1, samples.length - 1)] || 0) * fraction;
    const bounded = Math.max(-1, Math.min(1, value));
    result[index] = bounded < 0 ? bounded * 0x8000 : bounded * 0x7fff;
  }
  return result;
}

export function createLiveShieldUI({ apiUrl, apiJSON, getToken, getCases, getActiveCaseId, onUnauthorized }) {
  const state = {
    mounted: false,
    monitor: null,
    session: null,
    sessionId: "",
    audioLevel: 0,
    consecutive: { audio: 0, video: 0 },
    alertKeys: new Set(),
    events: [],
    refreshingEvents: false,
    latestResults: { audio: null, video: null },
  };

  function setMessage(message, tone = "") {
    const node = byId("liveShieldMessage");
    if (!node) return;
    node.textContent = message;
    if (tone) node.dataset.tone = tone;
    else delete node.dataset.tone;
  }

  function renderStatusCard(id, title, detail, tone = "neutral") {
    const node = byId(id);
    if (!node) return;
    node.replaceChildren(el("strong", "", title), el("span", "", detail));
    node.dataset.state = tone;
  }

  function renderCases() {
    const select = byId("liveShieldCase");
    if (!select) return;
    const previous = select.value;
    select.replaceChildren(new Option("No case linked", ""));
    for (const item of getCases() || []) {
      if (!item?.id || item.archived_at) continue;
      const option = new Option(`${item.case_number || "Case"} · ${item.title || "Untitled"}`, item.id);
      select.add(option);
    }
    select.value = (getCases() || []).some((item) => item.id === previous) ? previous : (getActiveCaseId() || "");
  }

  function build() {
    const mount = byId("liveShieldMount");
    if (!mount) return;
    mount.innerHTML = `
      <header class="liveshield-heading">
        <div><span class="eyebrow">LIVE MEDIA TRIAGE · EXPERIMENTAL</span><h2>LiveShield</h2>
          <p>Analyze only media you are authorized to share. This prototype samples the selected stream and sends audio/video to the configured DeepGuard API.</p></div>
        <span class="liveshield-experimental">EXPERIMENTAL<br>NOT INDEPENDENTLY VALIDATED</span>
      </header>
      <div class="liveshield-disclaimer" role="note">A warning is an uncalibrated cue; no warning does not prove a call is genuine. LiveShield does not identify a person or determine fraud. Lip-sync analysis is unavailable.</div>
      <div class="liveshield-setup">
        <label class="liveshield-field" for="liveShieldSource">Input source
          <select id="liveShieldSource"><option value="browser_share">Select a call tab/window</option><option value="local_device">My camera and microphone</option></select>
        </label>
        <label class="liveshield-field liveshield-device-field" for="liveShieldCamera">Camera
          <select id="liveShieldCamera"><option value="">System default</option></select>
        </label>
        <label class="liveshield-field liveshield-device-field" for="liveShieldMicrophone">Microphone
          <select id="liveShieldMicrophone"><option value="">System default</option></select>
        </label>
        <label class="liveshield-field" for="liveShieldCase">Attach to case
          <select id="liveShieldCase"><option value="">No case linked</option></select>
        </label>
        <label class="liveshield-consent"><input id="liveShieldAuthorize" type="checkbox"><span>I am authorized to analyze this call/media and have any required participant consent.</span></label>
        <label class="liveshield-consent"><input id="liveShieldDisclosure" type="checkbox"><span>I understand selected live media is sent to the configured DeepGuard backend and is not retained by LiveShield. Uploaded recordings are preserved in the case evidence vault.</span></label>
        <div class="liveshield-actions"><button id="liveShieldStart" class="button button-primary" type="button">Start authorized analysis</button><button id="liveShieldStop" class="button button-quiet" type="button" disabled>Stop analysis and release media</button><button id="liveShieldExport" class="button button-quiet" type="button" disabled>Export session report</button></div>
      </div>
      <p id="liveShieldMessage" class="liveshield-message" role="status" aria-live="polite">Ready. Choose a source and provide the required consent acknowledgements.</p>
      <div class="liveshield-workspace">
        <section class="liveshield-video-card" aria-label="Selected media preview"><header><strong>Selected stream preview</strong><span id="liveShieldPreviewStatus">No stream connected</span></header><video id="liveShieldPreview" playsinline autoplay muted></video><div class="liveshield-audio-meter"><span>Audio activity</span><progress id="liveShieldAudioLevel" max="100" value="0">0</progress></div></section>
        <section class="liveshield-status-grid" aria-label="Detector status">
          <article id="liveShieldConnection" class="liveshield-status" data-state="neutral"><strong>Connection</strong><span>Not started</span></article>
          <article id="liveShieldVideoStatus" class="liveshield-status" data-state="neutral"><strong>Video</strong><span>Waiting for authorized stream</span></article>
          <article id="liveShieldAudioStatus" class="liveshield-status" data-state="neutral"><strong>Audio</strong><span>Waiting for authorized stream</span></article>
          <article id="liveShieldFaceStatus" class="liveshield-status" data-state="neutral"><strong>Face samples</strong><span>Not assessed</span></article>
          <article id="liveShieldSyncStatus" class="liveshield-status" data-state="unavailable"><strong>Audio/video sync</strong><span>Unavailable: no validated lip-sync detector</span></article>
          <article id="liveShieldLatency" class="liveshield-status" data-state="neutral"><strong>Server processing</strong><span>No measurement yet</span></article>
        </section>
      </div>
      <section id="liveShieldCallVerdict" class="liveshield-verdict" data-state="neutral" aria-live="polite">
        <div><span class="eyebrow">LIVE CALL ASSESSMENT · PRELIMINARY</span><strong id="liveShieldVerdictLabel">Waiting for detector results</strong><p id="liveShieldVerdictDetail">Share a call stream and wait for audio/video model samples.</p></div>
        <span id="liveShieldVerdictCalibration" class="liveshield-verdict-badge">CALIBRATION NOT AVAILABLE</span>
      </section>
      <section class="liveshield-card"><header><div><span class="eyebrow">SESSION FINDINGS</span><h3>Alert history</h3></div><span class="liveshield-badge">Uncalibrated signals</span></header><ol id="liveShieldAlerts" class="liveshield-list"><li data-empty-state="true">Waiting for the first detector result.</li></ol></section>
      <section class="liveshield-card"><header><div><span class="eyebrow">HASH-LINKED SESSION EVENTS</span><h3>Evidence timeline</h3></div><div class="liveshield-refresh-tools"><span id="liveShieldRefreshStatus" role="status" aria-live="polite"></span><button id="liveShieldRefreshEvents" class="button button-quiet button-small" type="button">Refresh</button></div></header><p id="liveShieldIntegrity" class="liveshield-integrity">No session report is loaded.</p><ol id="liveShieldTimeline" class="liveshield-list"><li>Session events appear after an authorized session begins.</li></ol></section>
      <section class="liveshield-card"><header><div><span class="eyebrow">HUMAN EXAMINER REVIEW</span><h3>Record an interpretation</h3></div></header><p>Appends your interpretation to the session chain. It does not modify model output or establish identity, authenticity, or fraud.</p><label class="liveshield-field" for="liveShieldReviewDecision">Decision<select id="liveShieldReviewDecision"><option value="inconclusive">Inconclusive</option><option value="potential_manipulation">Potential manipulation requires review</option><option value="no_indicator_in_samples">No indicator in analyzed samples</option></select></label><label class="liveshield-field" for="liveShieldReviewEvent">Related event<select id="liveShieldReviewEvent"><option value="">No specific event</option></select></label><label class="liveshield-field" for="liveShieldReviewNote">Examiner note<textarea id="liveShieldReviewNote" rows="3" maxlength="2000" placeholder="Describe what was reviewed, the scope, and remaining uncertainty."></textarea></label><button id="liveShieldSubmitReview" class="button button-quiet" type="button" disabled>Append examiner review</button></section>
      <section class="liveshield-card liveshield-upload-card"><header><div><span class="eyebrow">OFFLINE RECORDING TEST</span><h3>Analyze an authorized video file</h3></div></header><p>Uses DeepGuard’s existing uploaded-video analysis route. The original is preserved in the case evidence vault and is not a live stream.</p><label for="liveShieldVideoFile">Video file</label><input id="liveShieldVideoFile" type="file" accept="video/mp4,video/webm,video/quicktime,.mp4,.webm,.mov,.avi,.mkv"><button id="liveShieldAnalyzeFile" class="button button-quiet" type="button">Analyze recording and link evidence</button><pre id="liveShieldUploadResult" class="liveshield-result" aria-live="polite"></pre></section>
      <small class="liveshield-footnote">Third-party capture uses the browser’s own tab/window sharing prompt; encrypted or protected call streams are not bypassed. The current repository has no native DeepGuard WebRTC call service. Face counts are per sampled frame only; face tracking, facial landmarks, lip-sync, calibrated risk levels, and live-call validation are not available.</small>`;
    renderCases();
    byId("liveShieldStart")?.addEventListener("click", () => { void startFromBrowser(); });
    byId("liveShieldStop")?.addEventListener("click", () => { void stop(); });
    byId("liveShieldExport")?.addEventListener("click", () => { void exportReport(); });
    byId("liveShieldRefreshEvents")?.addEventListener("click", () => { void refreshEvents({ userInitiated: true }); });
    byId("liveShieldSubmitReview")?.addEventListener("click", () => { void submitReview(); });
    byId("liveShieldAnalyzeFile")?.addEventListener("click", () => { void analyzeUploadedVideo(); });
    byId("liveShieldSource")?.addEventListener("change", updateSourceControls);
    byId("liveShieldSource")?.addEventListener("change", () => { void refreshDevices(); });
    void refreshDevices();
    updateSourceControls();
    state.mounted = true;
  }

  function updateButtons() {
    const active = Boolean(state.monitor || (state.session?.status === "ACTIVE"));
    const start = byId("liveShieldStart");
    const stopButton = byId("liveShieldStop");
    const exportButton = byId("liveShieldExport");
    if (start) start.disabled = active;
    if (stopButton) stopButton.disabled = !active;
    if (exportButton) exportButton.disabled = !state.sessionId;
    const reviewButton = byId("liveShieldSubmitReview");
    if (reviewButton) reviewButton.disabled = !state.sessionId;
  }

  async function startFromBrowser() {
    if (state.monitor || state.session?.status === "ACTIVE") return;
    if (!byId("liveShieldAuthorize")?.checked || !byId("liveShieldDisclosure")?.checked) {
      setMessage("Confirm authorization and the processing disclosure before sharing media.", "error");
      return;
    }
    const source = byId("liveShieldSource")?.value || "browser_share";
    let stream = null;
    try {
      setMessage(source === "browser_share"
        ? "Use the browser prompt to choose a call tab, window, or screen and enable its audio if supported."
        : "Waiting for explicit camera and microphone permission.");
      stream = source === "browser_share"
        ? await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true })
        : await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15, max: 24 }, ...(byId("liveShieldCamera")?.value ? { deviceId: { exact: byId("liveShieldCamera").value } } : {}) },
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true, ...(byId("liveShieldMicrophone")?.value ? { deviceId: { exact: byId("liveShieldMicrophone").value } } : {}) },
        });
      if (source === "local_device") await refreshDevices();
      await beginSession(stream, source, true);
    } catch (error) {
      if (state.session?.status === "ACTIVE" && state.monitor) await stop({ message: "LiveShield could not connect all selected analysis streams; the session was stopped." });
      stream?.getTracks().forEach((track) => track.stop());
      setMessage(error?.name === "NotAllowedError" ? "Media sharing was cancelled or denied. No session was started." : (error.message || "LiveShield could not start."), "error");
    }
  }

  async function beginSession(inputStream, source, ownsStream) {
    const tracks = inputStream.getTracks().filter((track) => track.readyState === "live");
    const audioEnabled = tracks.some((track) => track.kind === "audio");
    const videoEnabled = tracks.some((track) => track.kind === "video");
    if (!audioEnabled && !videoEnabled) throw new Error("The selected stream has no live audio or video track.");
    if (source === "uploaded_recording") throw new Error("Uploaded videos use the separate recording workflow.");

    const sessionResponse = await apiJSON(`${apiUrl}/api/liveshield/session/start`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        case_id: byId("liveShieldCase")?.value || null,
        capture_source: source,
        audio_enabled: audioEnabled,
        video_enabled: videoEnabled,
        user_authorized: true,
        processing_disclosure_acknowledged: true,
        browser_capture_granted: true,
      }),
    });
    state.session = sessionResponse.session;
    state.sessionId = state.session.session_id;
    sessionStorage.setItem("deepguard_liveshield_session_id", state.sessionId);
    state.events = [];
    state.latestResults = { audio: null, video: null };
    renderCallVerdict();
    state.alertKeys.clear();
    state.consecutive = { audio: 0, video: 0 };
    const alertList = byId("liveShieldAlerts");
    if (alertList) {
      const empty = el("li", "", "Waiting for the first detector result.");
      empty.dataset.emptyState = "true";
      alertList.replaceChildren(empty);
    }
    const monitor = {
      stream: inputStream,
      ownsStream,
      sessionId: state.sessionId,
      audioContext: null,
      sourceNode: null,
      processor: null,
      silentOutput: null,
      audioSocket: null,
      videoSocket: null,
      video: byId("liveShieldPreview"),
      canvas: document.createElement("canvas"),
      videoTimer: 0,
      chunks: [],
      queuedSamples: 0,
      stopping: false,
      videoAuthenticated: false,
      audioAuthenticated: false,
      droppedFrames: 0,
    };
    state.monitor = monitor;
    monitor.video.srcObject = inputStream;
    monitor.video.play().catch(() => {});
    byId("liveShieldPreviewStatus").textContent = "Authorized stream connected";
    renderStatusCard("liveShieldConnection", "Connection", "Starting authenticated analysis streams…", "working");
    renderStatusCard("liveShieldVideoStatus", "Video", videoEnabled ? "Connecting sampled-frame detector" : "No video track was shared", videoEnabled ? "working" : "unavailable");
    renderStatusCard("liveShieldAudioStatus", "Audio", audioEnabled ? "Connecting 4-second window detector" : "No audio track was shared", audioEnabled ? "working" : "unavailable");
    setMessage("Session created. Raw call audio/video is not stored; server-side model outputs will be recorded in the event timeline.");
    updateButtons();

    try {
      if (audioEnabled) await connectAudio(monitor);
      if (videoEnabled) connectVideo(monitor);
      for (const track of tracks) {
        track.addEventListener("ended", () => {
          if (state.monitor === monitor && !monitor.stopping) void stop({ message: "The shared media track ended; analysis stopped and resources were released." });
        }, { once: true });
      }
      await refreshEvents();
    } catch (error) {
      await stop({ message: "LiveShield could not initialize a detector; the session and media tracks were stopped." });
      throw error;
    }
  }

  function updateSourceControls() {
    const local = byId("liveShieldSource")?.value === "local_device";
    document.querySelectorAll(".liveshield-device-field").forEach((node) => { node.hidden = !local; });
  }

  async function refreshDevices() {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      for (const [id, kind, label] of [["liveShieldCamera", "videoinput", "Camera"], ["liveShieldMicrophone", "audioinput", "Microphone"]]) {
        const select = byId(id);
        if (!select) continue;
        const selected = select.value;
        select.replaceChildren(new Option("System default", ""));
        devices.filter((device) => device.kind === kind).forEach((device, index) => {
          select.add(new Option(device.label || `${label} ${index + 1} (grant permission to identify)`, device.deviceId));
        });
        if ([...select.options].some((option) => option.value === selected)) select.value = selected;
      }
    } catch { /* Device discovery is optional; the browser chooses the system default. */ }
  }

  function socketUrl(route) {
    return `${apiUrl.replace(/^http:/i, "ws:").replace(/^https:/i, "wss:")}${route}`;
  }

  function connectSocket(monitor, modality) {
    const socket = new WebSocket(socketUrl(`/api/${modality}/live/ws`));
    socket.binaryType = "arraybuffer";
    if (modality === "audio") monitor.audioSocket = socket;
    else monitor.videoSocket = socket;
    socket.onopen = () => {
      if (state.monitor !== monitor) return;
      socket.send(JSON.stringify({ type: "auth", token: getToken(), session_id: monitor.sessionId }));
    };
    socket.onmessage = (event) => {
      let message;
      try { message = JSON.parse(event.data); } catch { return; }
      if (message.type === "ready") {
        if (modality === "audio") {
          monitor.audioAuthenticated = true;
          renderStatusCard("liveShieldAudioStatus", "Audio", "Analyzing rolling 4-second windows", "working");
        } else {
          monitor.videoAuthenticated = true;
          renderStatusCard("liveShieldVideoStatus", "Video", "Sampling a JPEG face crop every 3 seconds", "working");
        }
        const audioReady = !monitor.stream.getAudioTracks().length || monitor.audioAuthenticated;
        const videoReady = !monitor.stream.getVideoTracks().length || monitor.videoAuthenticated;
        if (audioReady && videoReady) renderStatusCard("liveShieldConnection", "Connection", "Authenticated analysis streams active", "working");
      } else if (message.type === "result") {
        ingestSessionEvents(message.session_events);
        if (modality === "audio") showAudioResult(message);
        else showVideoResult(message);
      } else if (message.type === "error" || message.type === "stopped") {
        renderStatusCard(modality === "audio" ? "liveShieldAudioStatus" : "liveShieldVideoStatus", modality, message.message || "Stream stopped", message.type === "error" ? "error" : "neutral");
        if (!monitor.stopping) void stop({ message: message.message || `${modality} analysis stopped.` });
      }
    };
    socket.onerror = () => {
      renderStatusCard(modality === "audio" ? "liveShieldAudioStatus" : "liveShieldVideoStatus", modality, "Could not connect to detector", "error");
      if (!monitor.stopping) void stop({ message: `LiveShield ${modality} connection failed. Check that the current DeepGuard backend is running.` });
    };
    socket.onclose = (event) => {
      if (state.monitor !== monitor || monitor.stopping) return;
      const message = event.code === 4401 ? "Sign in again before monitoring a call." : (event.reason || `${modality} stream disconnected.`);
      renderStatusCard(modality === "audio" ? "liveShieldAudioStatus" : "liveShieldVideoStatus", modality, message, "error");
      void stop({ message });
    };
    return socket;
  }

  async function connectAudio(monitor) {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) throw new Error("This browser does not support audio stream processing.");
    monitor.audioSocket = connectSocket(monitor, "audio");
    monitor.audioContext = new AudioContextClass();
    await monitor.audioContext.resume();
    const audioStream = new MediaStream(monitor.stream.getAudioTracks());
    monitor.sourceNode = monitor.audioContext.createMediaStreamSource(audioStream);
    monitor.processor = monitor.audioContext.createScriptProcessor(4096, 1, 1);
    monitor.silentOutput = monitor.audioContext.createGain();
    monitor.silentOutput.gain.value = 0;
    monitor.processor.onaudioprocess = (event) => {
      if (state.monitor !== monitor || !monitor.audioAuthenticated || monitor.audioSocket?.readyState !== WebSocket.OPEN) return;
      const data = new Float32Array(event.inputBuffer.getChannelData(0));
      monitor.chunks.push(data);
      monitor.queuedSamples += data.length;
      let energy = 0;
      for (let index = 0; index < data.length; index += 1) energy += data[index] * data[index];
      state.audioLevel = Math.min(100, Math.round(Math.sqrt(energy / Math.max(data.length, 1)) * 850));
      const meter = byId("liveShieldAudioLevel");
      if (meter) meter.value = state.audioLevel;
      if (monitor.queuedSamples < monitor.audioContext.sampleRate) return;
      const pcm = encodePcm16(monitor.chunks, monitor.audioContext.sampleRate);
      monitor.chunks = [];
      monitor.queuedSamples = 0;
      if (!pcm.length) return;
      if (monitor.audioSocket.bufferedAmount > 96_000) {
        void stop({ message: "Audio analysis is falling behind. LiveShield stopped to bound its queue." });
        return;
      }
      try { monitor.audioSocket.send(pcm.buffer); }
      catch { void stop({ message: "The audio window could not be sent to DeepGuard." }); }
    };
    monitor.sourceNode.connect(monitor.processor);
    monitor.processor.connect(monitor.silentOutput);
    monitor.silentOutput.connect(monitor.audioContext.destination);
  }

  function connectVideo(monitor) {
    monitor.videoSocket = connectSocket(monitor, "video");
    const context = monitor.canvas.getContext("2d", { alpha: false });
    if (!context) throw new Error("Canvas frame sampling is unavailable.");
    monitor.videoTimer = window.setInterval(() => {
      const video = monitor.video;
      const socket = monitor.videoSocket;
      if (state.monitor !== monitor || !monitor.videoAuthenticated || socket?.readyState !== WebSocket.OPEN) return;
      if (!video.videoWidth || !video.videoHeight) { monitor.droppedFrames += 1; return; }
      if (socket.bufferedAmount > 1024 * 1024) {
        void stop({ message: "Video sampling is falling behind. LiveShield stopped to bound its queue." });
        return;
      }
      const scale = Math.min(1, 640 / video.videoWidth);
      monitor.canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
      monitor.canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
      context.drawImage(video, 0, 0, monitor.canvas.width, monitor.canvas.height);
      const capturedAt = Date.now();
      monitor.canvas.toBlob(async (blob) => {
        if (!blob || state.monitor !== monitor || socket.readyState !== WebSocket.OPEN) return;
        if (blob.size > 512 * 1024) {
          setMessage("A sampled frame exceeded the 512 KB limit and was skipped.", "warning");
          return;
        }
        try {
          socket.send(JSON.stringify({ type: "frame_meta", captured_at_ms: capturedAt, dropped_frames: monitor.droppedFrames }));
          socket.send(await blob.arrayBuffer());
        }
        catch { void stop({ message: "A sampled video frame could not be sent." }); }
      }, "image/jpeg", 0.62);
    }, 3000);
  }

  function updateLatency(result) {
    const latency = Number(result.processing_latency_ms);
    if (Number.isFinite(latency)) renderStatusCard("liveShieldLatency", "Server processing", `${latency.toFixed(1)} ms for the latest model request`, "neutral");
  }

  function probabilityValue(value) {
    if (value === null || value === undefined || value === "") return null;
    const probability = Number(value);
    return Number.isFinite(probability) && probability >= 0 && probability <= 1 ? probability : null;
  }

  function calibratedFakeProbability(result) {
    return result?.calibrated === true ? probabilityValue(result.calibrated_fake_probability) : null;
  }

  function rawScoreDescription(result) {
    const score = probabilityValue(result?.fake_probability);
    const calibratedScore = calibratedFakeProbability(result);
    if (calibratedScore !== null) {
      const scope = result?.calibration_scope === "image_frame" ? "image-frame " : "";
      return `Calibrated ${scope}fake probability ${(calibratedScore * 100).toFixed(1)}%${score !== null ? `; raw score ${(score * 100).toFixed(1)}%` : ""}.`;
    }
    return score !== null ? `Raw classifier score ${(score * 100).toFixed(1)}%; uncalibrated.` : "Raw classifier score not reported.";
  }

  function ingestSessionEvents(events) {
    if (!Array.isArray(events) || !events.length) return;
    const known = new Set(state.events.map((event) => event.event_id));
    for (const event of events) {
      if (event && typeof event.event_id === "string" && !known.has(event.event_id)) {
        state.events.push(event);
        known.add(event.event_id);
      }
    }
    state.events.sort((left, right) => left.sequence_no - right.sequence_no);
    restoreLatestResultsFromEvents();
    renderTimeline(state.events);
    const integrity = byId("liveShieldIntegrity");
    if (integrity) integrity.textContent = `LIVE UPDATES · ${state.events.length} event rows · refresh to verify the complete stored chain`;
  }

  function showAudioResult(result) {
    if (!state.monitor) return;
    state.latestResults.audio = result;
    renderCallVerdict();
    markAnalyzedWithoutAlert();
    updateLatency(result);
    const signal = String(result.signal || "inconclusive");
    const isHigh = signal === "possible_synthetic";
    state.consecutive.audio = isHigh ? state.consecutive.audio + 1 : 0;
    const detail = isHigh
      ? `Possible synthetic-voice signal in sampled audio. ${rawScoreDescription(result)}`
      : signal === "no_strong_synthetic_signal"
        ? "No strong signal in this window; this does not verify the caller or prove genuine audio."
        : signal === "insufficient_audio" ? "Insufficient speech-level audio in this window." : `Audio result inconclusive. ${rawScoreDescription(result)}`;
    renderStatusCard("liveShieldAudioStatus", isHigh ? "Potential signal · uncalibrated" : "Audio", detail, isHigh ? "warning" : "neutral");
    if (result.alert_event_id) addAlert("audio", "Repeated high raw synthetic-voice scores", detail, result);
  }

  function showVideoResult(result) {
    if (!state.monitor) return;
    state.latestResults.video = result;
    renderCallVerdict();
    markAnalyzedWithoutAlert();
    updateLatency(result);
    const signal = String(result.signal || "inconclusive");
    const isHigh = signal === "possible_visual_synthetic";
    state.consecutive.video = isHigh ? state.consecutive.video + 1 : 0;
    const count = Number.isFinite(Number(result.face_count)) ? Number(result.face_count) : null;
    const faceUnavailable = signal === "detector_unavailable";
    const faceDetail = faceUnavailable
      ? `Face detector unavailable${result.model_status ? ` (${result.model_status})` : ""}`
      : count === null ? "No count returned" : `${count} face(s) found in the latest sampled frame; no tracking is performed`;
    renderStatusCard("liveShieldFaceStatus", "Face samples", faceDetail, faceUnavailable || count === null ? "unavailable" : "neutral");
    const detail = isHigh
      ? `Potential visual synthetic-media indicator in a sampled frame. ${rawScoreDescription(result)}`
      : signal === "no_strong_visual_synthetic_signal"
        ? "No strong signal in this sampled frame; this does not verify the caller or prove genuine video."
        : signal === "insufficient_visual_evidence" ? "No face detected in the latest sampled frame." : signal === "detector_unavailable"
          ? `Video detector unavailable${result.model_status ? ` (${result.model_status})` : ""}. ${result.diagnostic || "No visual assessment is available."}`
          : `Video result inconclusive. ${rawScoreDescription(result)}`;
    renderStatusCard("liveShieldVideoStatus", isHigh ? "Potential signal · uncalibrated" : "Video", detail, isHigh ? "warning" : "neutral");
    if (result.alert_event_id) addAlert("video", "Repeated high raw visual scores", detail, result);
  }

  function markAnalyzedWithoutAlert() {
    const list = byId("liveShieldAlerts");
    const empty = list?.querySelector("[data-empty-state='true']");
    if (empty) empty.textContent = "No alert was created. Check detector status and the evidence timeline; inconclusive or unavailable results do not verify authenticity.";
  }

  function modelLean(result) {
    if (!result || result.signal === "detector_unavailable" || result.signal === "insufficient_audio" || result.signal === "insufficient_visual_evidence") return null;
    const probability = calibratedFakeProbability(result) ?? probabilityValue(result.fake_probability);
    if (probability !== null) return probability >= 0.5 ? "FAKE" : "REAL";
    const prediction = String(result.prediction || "").trim().toUpperCase();
    if (prediction === "REAL" || prediction === "FAKE") return prediction;
    return null;
  }

  function modelSummary(modality, result) {
    const calibrated = calibratedFakeProbability(result) !== null;
    const score = calibrated ? calibratedFakeProbability(result) : probabilityValue(result?.fake_probability);
    const scoreKind = calibrated
      ? (result?.calibration_scope === "image_frame" ? "calibrated image-frame fake probability" : "calibrated fake probability")
      : "raw fake score";
    const scoreText = score !== null
      ? ` · ${scoreKind} ${(score * 100).toFixed(1)}%`
      : "";
    return `${modality} model leans ${modelLean(result) || "inconclusive"}${scoreText}${calibrated ? "" : " (uncalibrated)"}`;
  }

  function restoreLatestResultsFromEvents() {
    const latest = { audio: null, video: null };
    for (const modality of ["audio", "video"]) {
      const event = [...state.events].reverse().find((item) => item.event_type === "analysis_result" && item.modality === modality);
      if (event?.payload) latest[modality] = event.payload;
    }
    state.latestResults = latest;
    renderCallVerdict();
  }

  function renderCallVerdict() {
    const card = byId("liveShieldCallVerdict");
    const label = byId("liveShieldVerdictLabel");
    const detail = byId("liveShieldVerdictDetail");
    const calibrationBadge = byId("liveShieldVerdictCalibration");
    if (!card || !label || !detail) return;

    const enabled = [];
    if (state.session?.audio_enabled) enabled.push("audio");
    if (state.session?.video_enabled) enabled.push("video");
    if (!enabled.length) {
      label.textContent = "Waiting for detector results";
      detail.textContent = "Share a call stream and wait for audio/video model samples.";
      card.dataset.state = "neutral";
      if (calibrationBadge) calibrationBadge.textContent = "CALIBRATION NOT AVAILABLE";
      return;
    }

    const available = enabled
      .map((modality) => ({ modality, result: state.latestResults[modality], lean: modelLean(state.latestResults[modality]) }))
      .filter((item) => item.lean);
    const missing = enabled.filter((modality) => !state.latestResults[modality] || !modelLean(state.latestResults[modality]));
    if (!available.length) {
      label.textContent = "INSUFFICIENT EVIDENCE";
      detail.textContent = "No usable real/fake model result is available yet. Check detector status and wait for another sample.";
      card.dataset.state = "unavailable";
      if (calibrationBadge) calibrationBadge.textContent = "NO USABLE SCORES";
      return;
    }

    const frameScoreCalibrated = available.some((item) => item.modality === "video" && calibratedFakeProbability(item.result) !== null);
    if (calibrationBadge) calibrationBadge.textContent = frameScoreCalibrated
      ? "FRAME SCORE CALIBRATED · CALL RESULT NOT CALIBRATED"
      : "CALL-LEVEL CALIBRATION NOT AVAILABLE";

    const distinctLeans = new Set(available.map((item) => item.lean));
    if (distinctLeans.size > 1) {
      label.textContent = "MIXED SIGNAL · NO SINGLE VERDICT";
      detail.textContent = `${available.map((item) => modelSummary(item.modality, item.result)).join("; ")}. The audio and video model outputs disagree; treat the call as unverified and review the evidence.`;
      card.dataset.state = "mixed";
      return;
    }

    const lean = available[0].lean;
    const early = missing.length > 0;
    label.textContent = `${early ? "EARLY READ · " : "MODEL PREDICTION: "}${lean}`;
    detail.textContent = `${available.map((item) => modelSummary(item.modality, item.result)).join("; ")}${early ? `; waiting for ${missing.join(" and ")} result${missing.length === 1 ? "" : "s"}` : "; all enabled modalities currently agree"}. The combined call result has no independent call-level calibration and is not proof that the call is genuine or fake.`;
    card.dataset.state = lean === "FAKE" ? "warning" : "neutral";
  }

  function addAlert(modality, title, detail, result) {
    const key = result.alert_event_id || `${modality}:${result.signal}:${Math.floor(Date.now() / 15_000)}`;
    if (state.alertKeys.has(key)) return;
    state.alertKeys.add(key);
    const list = byId("liveShieldAlerts");
    if (!list) return;
    if (list.children.length === 1 && list.firstElementChild?.dataset.emptyState === "true") list.replaceChildren();
    const item = el("li", "liveshield-alert", "");
    const modelTag = result.model ? `${result.model} ${result.model_version || "version not reported"}` : "model version not reported";
    item.append(el("strong", "", `${new Date().toLocaleTimeString()} · ${title}`), el("span", "", detail), el("small", "", `Session ${state.sessionId} · ${modality.toUpperCase()} · ${modelTag} · event ${result.alert_event_id || "pending"} · examiner verification required`));
    list.prepend(item);
  }

  async function stop({ message = "LiveShield stopped. Media tracks were released.", silent = false } = {}) {
    const monitor = state.monitor;
    const sessionId = state.sessionId;
    const token = getToken();
    const serverStopRequired = Boolean(sessionId && state.session?.status === "ACTIVE");
    let backendStopConfirmed = !serverStopRequired;
    if (monitor) {
      monitor.stopping = true;
      state.monitor = null;
      if (monitor.videoTimer) window.clearInterval(monitor.videoTimer);
      if (monitor.processor) monitor.processor.onaudioprocess = null;
      try { monitor.sourceNode?.disconnect(); monitor.processor?.disconnect(); monitor.silentOutput?.disconnect(); } catch {}
      if (monitor.audioSocket?.readyState === WebSocket.OPEN) { try { monitor.audioSocket.send(JSON.stringify({ type: "stop" })); } catch {} }
      if (monitor.videoSocket?.readyState === WebSocket.OPEN) { try { monitor.videoSocket.send(JSON.stringify({ type: "stop" })); } catch {} }
      for (const socket of [monitor.audioSocket, monitor.videoSocket]) {
        if (socket && socket.readyState < WebSocket.CLOSING) { try { socket.close(1000, "LiveShield stopped by user."); } catch {} }
      }
      if (monitor.ownsStream) monitor.stream.getTracks().forEach((track) => track.stop());
      try { await monitor.audioContext?.close(); } catch {}
      if (monitor.video) monitor.video.srcObject = null;
      const preview = byId("liveShieldPreviewStatus");
      if (preview) preview.textContent = "Media released";
    }
    if (serverStopRequired && token) {
      try {
        const response = await fetch(`${apiUrl}/api/liveshield/session/${encodeURIComponent(sessionId)}/stop`, {
          method: "POST", headers: { Authorization: `Bearer ${token}`, Accept: "application/json" }, credentials: "omit",
        });
        if (response.ok) {
          state.session = (await response.json()).session;
          backendStopConfirmed = true;
        }
      } catch {}
    }
    renderStatusCard(
      "liveShieldConnection",
      "Connection",
      backendStopConfirmed ? "Media released · session stopped" : "Media released · backend stop unconfirmed",
      backendStopConfirmed ? "neutral" : "error",
    );
    if (state.session?.audio_enabled) renderStatusCard("liveShieldAudioStatus", "Audio", "Analysis stopped", "neutral");
    if (state.session?.video_enabled) renderStatusCard("liveShieldVideoStatus", "Video", "Analysis stopped", "neutral");
    const meter = byId("liveShieldAudioLevel");
    if (meter) meter.value = 0;
    updateButtons();
    if (!silent) {
      setMessage(backendStopConfirmed ? message : "Media was released locally, but the backend could not confirm session stop. Reconnect and retry stopping the session.", backendStopConfirmed ? "" : "error");
      if (sessionId) await refreshEvents().catch(() => {});
    }
  }

  async function loadStoredSession(sessionId) {
    const result = await apiJSON(`${apiUrl}/api/liveshield/session/${encodeURIComponent(sessionId)}/status`);
    state.session = result.session;
    state.sessionId = result.session.session_id;
    updateButtons();
    await refreshEvents();
    if (state.session.status === "ACTIVE" && !state.monitor) {
      setMessage("A previous session record is still active, but its browser stream is not attached here. Stop the session record before starting a new one.", "warning");
    }
  }

  async function load() {
    if (!state.mounted) build();
    if (!getToken()) return;
    renderCases();
    const saved = sessionStorage.getItem("deepguard_liveshield_session_id");
    if (saved && !state.sessionId) {
      try { await loadStoredSession(saved); }
      catch (error) {
        sessionStorage.removeItem("deepguard_liveshield_session_id");
        if (error.status !== 404) setMessage(error.message || "Could not load the previous LiveShield session.", "error");
      }
    }
  }

  async function refreshEvents({ userInitiated = false } = {}) {
    if (state.refreshingEvents) return;
    if (!state.sessionId || !getToken()) {
      if (userInitiated) {
        const message = !getToken() ? "Sign in to refresh the evidence timeline." : "Start or load a LiveShield session before refreshing its timeline.";
        setTimelineRefreshStatus(message, true);
        setMessage(message, "warning");
      }
      return;
    }

    state.refreshingEvents = true;
    const button = byId("liveShieldRefreshEvents");
    const integrity = byId("liveShieldIntegrity");
    if (button) {
      button.disabled = true;
      button.textContent = "Refreshing…";
    }
    if (userInitiated) setTimelineRefreshStatus("Loading stored events and verifying the hash chain…");
    if (integrity) integrity.textContent = "Refreshing stored event chain…";

    try {
      const response = await apiJSON(`${apiUrl}/api/liveshield/session/${encodeURIComponent(state.sessionId)}/events`);
      state.events = Array.isArray(response.events) ? response.events : [];
      restoreLatestResultsFromEvents();
      const chain = response.integrity || {};
      if (integrity) integrity.textContent = `${chain.status || "NOT_CHECKED"} · ${chain.event_count ?? state.events.length} events · ${chain.problem_count ?? 0} integrity issues · external checkpoint ${chain.external_checkpoint || "NOT_CONFIGURED"}`;
      renderTimeline(state.events);
      const reviewTarget = byId("liveShieldReviewEvent");
      if (reviewTarget) {
        const selected = reviewTarget.value;
        reviewTarget.replaceChildren(new Option("No specific event", ""));
        state.events.filter((event) => event.event_type === "analysis_result").forEach((event) => {
          const detail = event.payload?.signal ? ` · ${event.payload.signal}` : "";
          reviewTarget.add(new Option(`${event.modality} · ${new Date(event.occurred_at).toLocaleTimeString()}${detail}`, event.event_id));
        });
        if ([...reviewTarget.options].some((option) => option.value === selected)) reviewTarget.value = selected;
      }
      updateButtons();
      if (userInitiated) {
        const checkedAt = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
        const hasIssues = chain.status === "INTEGRITY_ISSUE";
        const verified = chain.status === "VERIFIED";
        const status = hasIssues ? "Integrity issue found" : verified ? "Updated and verified" : `Updated · chain ${chain.status || "NOT_CHECKED"}`;
        setTimelineRefreshStatus(`${status} · ${checkedAt}`, !verified);
        setMessage(
          hasIssues
            ? "The stored event chain has integrity issues. Preserve the report and review the listed events."
            : verified
              ? "Evidence timeline refreshed and its stored hash chain was verified."
              : "Evidence events refreshed, but the API did not confirm chain integrity.",
          hasIssues || !verified ? "warning" : "",
        );
      }
    } catch (error) {
      if (integrity) integrity.textContent = `Refresh failed · showing ${state.events.length} previously loaded event${state.events.length === 1 ? "" : "s"}.`;
      if (userInitiated) {
        const message = error.message || "Could not refresh the LiveShield evidence timeline.";
        setTimelineRefreshStatus(message, true);
        setMessage(message, "error");
      }
      if (!userInitiated) throw error;
    } finally {
      state.refreshingEvents = false;
      if (button) {
        button.disabled = false;
        button.textContent = "Refresh";
      }
    }
  }

  function setTimelineRefreshStatus(message, isError = false) {
    const node = byId("liveShieldRefreshStatus");
    if (!node) return;
    node.textContent = message;
    node.classList.toggle("is-error", isError);
  }

  async function submitReview() {
    const note = byId("liveShieldReviewNote")?.value?.trim();
    if (!state.sessionId || !note) { setMessage("Select a session and enter an examiner note.", "error"); return; }
    try {
      await apiJSON(`${apiUrl}/api/liveshield/session/${encodeURIComponent(state.sessionId)}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision: byId("liveShieldReviewDecision")?.value || "inconclusive",
          note,
          event_id: byId("liveShieldReviewEvent")?.value || null,
        }),
      });
      byId("liveShieldReviewNote").value = "";
      setMessage("Examiner interpretation appended to the hash-linked event timeline.");
      await refreshEvents();
    } catch (error) { setMessage(error.message || "Could not append the examiner review.", "error"); }
  }

  function renderTimeline(events) {
    const list = byId("liveShieldTimeline");
    if (!list) return;
    list.replaceChildren();
    if (!events.length) { list.append(el("li", "", "No stored session events.")); return; }
    for (const event of [...events].reverse().slice(0, 100)) {
      const item = el("li", "liveshield-timeline-item");
      const payload = event.payload && typeof event.payload === "object" ? event.payload : {};
      const model = payload.model ? ` · ${payload.model} ${payload.model_version || "version not reported"}` : "";
      const rawScore = Number(payload.fake_probability);
      const score = Number.isFinite(rawScore) ? ` · raw score ${(rawScore * 100).toFixed(1)}% (uncalibrated)` : "";
      const detail = `${payload.title || payload.signal || payload.message || payload.evidence_id || (event.event_type === "analysis_result" ? "Model result stored" : "Session event")}${model}${score}`;
      item.append(el("strong", "", `${new Date(event.occurred_at).toLocaleTimeString()} · ${event.event_type.replaceAll("_", " ")}`), el("span", "", `${event.modality.toUpperCase()} · ${String(detail)}`), el("small", "", `${event.integrity_valid ? "hash valid" : "HASH ISSUE"} · ${event.event_hash.slice(0, 16)}…`));
      list.append(item);
    }
  }

  async function exportReport() {
    if (!state.sessionId) return;
    try {
      const report = await apiJSON(`${apiUrl}/api/liveshield/session/${encodeURIComponent(state.sessionId)}/report`);
      const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `liveshield-${state.sessionId}.json`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { setMessage(error.message || "Could not export the LiveShield session report.", "error"); }
  }

  async function analyzeUploadedVideo() {
    const file = byId("liveShieldVideoFile")?.files?.[0];
    const resultNode = byId("liveShieldUploadResult");
    if (!file) { setMessage("Choose a supported recording first.", "error"); return; }
    if (!byId("liveShieldAuthorize")?.checked || !byId("liveShieldDisclosure")?.checked) {
      setMessage("Confirm authorization and the processing disclosure before uploading.", "error"); return;
    }
    if (state.session?.status === "ACTIVE") { setMessage("Stop the current LiveShield session before analyzing a recording.", "error"); return; }
    const token = getToken();
    let newSessionId = "";
    try {
      const created = await apiJSON(`${apiUrl}/api/liveshield/session/start`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ case_id: byId("liveShieldCase")?.value || null, capture_source: "uploaded_recording", audio_enabled: false, video_enabled: true, user_authorized: true, processing_disclosure_acknowledged: true, browser_capture_granted: false }),
      });
      state.session = created.session;
      state.sessionId = created.session.session_id;
      newSessionId = state.sessionId;
      sessionStorage.setItem("deepguard_liveshield_session_id", newSessionId);
      updateButtons();
      setMessage("Uploading the preserved original and running the existing video-forensics pipeline…");
      const form = new FormData();
      form.append("file", file, file.name);
      if (created.session.case_id) form.append("case_id", created.session.case_id);
      const response = await fetch(`${apiUrl}/api/video/upload`, { method: "POST", headers: { Authorization: `Bearer ${token}`, Accept: "application/json" }, body: form, credentials: "omit" });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body?.detail || `Video analysis failed (HTTP ${response.status}).`);
      await apiJSON(`${apiUrl}/api/liveshield/session/${encodeURIComponent(newSessionId)}/link-evidence`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ evidence_id: body.evidence_id, analysis_id: body.analysis_id }),
      });
      if (resultNode) resultNode.textContent = JSON.stringify({ status: body.status, evidence_id: body.evidence_id, analysis_id: body.analysis_id, sha256: body.report?.sha256, prediction: body.prediction, risk_level: body.risk_level, calibration: body.forensic_result?.confidence?.calibration_status || "NOT_REPORTED", notice: "Raw classifier outputs are uncalibrated and are not a verdict." }, null, 2);
      setMessage("The actual video-analysis result was attached to the LiveShield session.");
    } catch (error) {
      if (resultNode) resultNode.textContent = error.message || "Video recording analysis failed.";
      setMessage(error.message || "Video recording analysis failed.", "error");
    } finally {
      if (newSessionId && state.session?.status === "ACTIVE") await stop({ message: "Recording analysis session ended." });
    }
  }

  async function attachMediaStream(stream) {
    if (state.monitor || state.session?.status === "ACTIVE") throw new Error("A LiveShield session is already active.");
    if (!stream || typeof stream.getTracks !== "function") throw new TypeError("A live MediaStream is required.");
    if (!byId("liveShieldAuthorize")?.checked || !byId("liveShieldDisclosure")?.checked) throw new Error("Obtain the examiner’s explicit LiveShield consent before attaching a call stream.");
    const clonedTracks = stream.getTracks().filter((track) => track.readyState === "live").map((track) => track.clone());
    if (!clonedTracks.length) throw new Error("The incoming WebRTC stream has no live tracks.");
    const analysisStream = new MediaStream(clonedTracks);
    await beginSession(analysisStream, "native_webrtc", true);
    return { session_id: state.sessionId, status: "ACTIVE" };
  }

  return { load, stop, attachMediaStream };
}

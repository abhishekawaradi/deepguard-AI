"use strict";

/*
 * ============================================================
 * DEEPGUARD AI
 * Multimodal Deepfake, Scam & Digital Forensics System
 * Frontend Controller
 * ============================================================
 */

const API_URL = "http://127.0.0.1:8000";

const IMAGE_ENDPOINT = `${API_URL}/api/analysis/upload`;
const VIDEO_ENDPOINT = `${API_URL}/api/video/upload`;
const AUDIO_ENDPOINT = `${API_URL}/api/audio/upload`;
const URL_ENDPOINT = `${API_URL}/api/url/analyze`;


/* ============================================================
   DOM ELEMENTS
   ============================================================ */

const fileInput = document.getElementById("fileInput");
const browseButton = document.getElementById("browseButton");
const dropZone = document.getElementById("dropZone");
const fileName = document.getElementById("fileName");

const imagePreview = document.getElementById("imagePreview");
const videoPreview = document.getElementById("videoPreview");
const audioPreview = document.getElementById("audioPreview");
const previewContainer = document.getElementById("previewContainer");

const removeButton = document.getElementById("removeButton");
const analyzeButton = document.getElementById("analyzeButton");

const loadingSection = document.getElementById("loadingSection");
const loadingText = document.getElementById("loadingText");

const resultsSection = document.getElementById("resultsSection");

const prediction = document.getElementById("prediction");
const fakeProbability = document.getElementById("fakeProbability");
const realProbability = document.getElementById("realProbability");

const faceCount = document.getElementById("faceCount");
const landmarkCount = document.getElementById("landmarkCount");

const mediaModelInfo = document.getElementById("mediaModelInfo");

const digitalForensicsStatus =
    document.getElementById("digitalForensicsStatus");

const gradcamImage =
    document.getElementById("gradcamImage");

const gradcamPlaceholder =
    document.getElementById("gradcamPlaceholder");

const evidenceList =
    document.getElementById("evidenceList");

const reportHash =
    document.getElementById("reportHash");

const probabilityLabel1 =
    document.getElementById("probabilityLabel1");

const probabilityLabel2 =
    document.getElementById("probabilityLabel2");


/* ============================================================
   MODE BUTTONS
   ============================================================ */

const imageModeButton =
    document.getElementById("imageModeButton");

const videoModeButton =
    document.getElementById("videoModeButton");

const audioModeButton =
    document.getElementById("audioModeButton");

const urlModeButton =
    document.getElementById("urlModeButton");


/* ============================================================
   UPLOAD / URL UI
   ============================================================ */

const uploadDescription =
    document.getElementById("uploadDescription");

const urlInputPanel =
    document.getElementById("urlInputPanel");

const urlInput =
    document.getElementById("urlInput");

const analyzeUrlBtn =
    document.getElementById("analyzeUrlBtn");


/* ============================================================
   URL RESULT ELEMENTS
   ============================================================ */

const urlResultsPanel =
    document.getElementById("urlResultsPanel");

const urlStatusBadge =
    document.getElementById("urlStatusBadge");

const urlPrediction =
    document.getElementById("urlPrediction");

const urlRiskScore =
    document.getElementById("urlRiskScore");

const urlRiskLevel =
    document.getElementById("urlRiskLevel");

const urlConfidence =
    document.getElementById("urlConfidence");

const urlModel =
    document.getElementById("urlModel");

const urlCalibration =
    document.getElementById("urlCalibration");

const urlIndicators =
    document.getElementById("urlIndicators");

const urlFeatures =
    document.getElementById("urlFeatures");

const urlEvidence =
    document.getElementById("urlEvidence");


/* ============================================================
   VIDEO ELEMENTS
   ============================================================ */

const videoForensicsPanel =
    document.getElementById("videoForensicsPanel");

const videoMetadataPanel =
    document.getElementById("videoMetadataPanel");

const videoFramesAnalyzed =
    document.getElementById("videoFramesAnalyzed");

const videoFaceCoverage =
    document.getElementById("videoFaceCoverage");

const videoLandmarkCoverage =
    document.getElementById("videoLandmarkCoverage");

const videoMaximumLandmarks =
    document.getElementById("videoMaximumLandmarks");

const videoMeanFakeProbability =
    document.getElementById("videoMeanFakeProbability");

const videoPredictionChange =
    document.getElementById("videoPredictionChange");

const videoResolution =
    document.getElementById("videoResolution");

const videoFPS =
    document.getElementById("videoFPS");

const videoDuration =
    document.getElementById("videoDuration");

const videoTotalFrames =
    document.getElementById("videoTotalFrames");


/* ============================================================
   AUDIO ELEMENTS
   ============================================================ */

const audioForensicsPanel =
    document.getElementById("audioForensicsPanel");

const audioVisualizationsPanel =
    document.getElementById("audioVisualizationsPanel");

const audioWaveform =
    document.getElementById("audioWaveform");

const audioSpectrogram =
    document.getElementById("audioSpectrogram");

const audioMFCC =
    document.getElementById("audioMFCC");

const audioDuration =
    document.getElementById("audioDuration");

const audioSampleRate =
    document.getElementById("audioSampleRate");

const audioChannels =
    document.getElementById("audioChannels");

const audioModel =
    document.getElementById("audioModel");

const audioConfidence =
    document.getElementById("audioConfidence");

const audioCalibration =
    document.getElementById("audioCalibration");


/* ============================================================
   IMAGE FORENSIC MODULES
   ============================================================ */

const faceDetectionStatus =
    document.getElementById("faceDetectionStatus");

const facialGeometryStatus =
    document.getElementById("facialGeometryStatus");

const facialSymmetryStatus =
    document.getElementById("facialSymmetryStatus");

const landmarkDisplacementStatus =
    document.getElementById("landmarkDisplacementStatus");

const facialTextureStatus =
    document.getElementById("facialTextureStatus");

const facialArtifactsStatus =
    document.getElementById("facialArtifactsStatus");


/* ============================================================
   STATE
   ============================================================ */

let selectedFile = null;
let analysisMode = "image";

/* ============================================================
   CROSS-MODAL FUSION STATE
   ============================================================ */

const fusionSession = {
    IMAGE: null,
    VIDEO: null,
    AUDIO: null,
    URL: null
};

let fusionRequestInProgress = false;
let fusionPanel = null;


/* ============================================================
   FUSION MODALITY DETECTION
   ============================================================ */

function getResultModality(report) {
    if (!report || typeof report !== "object") {
        return null;
    }

    if (
        report.analysis_type === "URL" ||
        report.status === "URL_ANALYSIS_COMPLETED" ||
        report.ai_classification?.model_type ===
            "Rule-based prototype"
    ) {
        return "URL";
    }

    if (
        report.analysis_type === "VIDEO" ||
        report.video ||
        report.temporal_analysis
    ) {
        return "VIDEO";
    }

    if (
        report.analysis_type === "AUDIO" ||
        report.audio
    ) {
        return "AUDIO";
    }

    return "IMAGE";
}


/* ============================================================
   NORMALIZE RESULT FOR FUSION BACKEND
   ============================================================ */

function normalizeFusionReport(report) {
    if (!report || typeof report !== "object") {
        return null;
    }

    const modality = getResultModality(report);

    if (!modality) {
        return null;
    }

    /*
     * Clone the report so the original analysis result
     * displayed by the UI is never modified.
     */
    const normalized = {
        ...report
    };

    /*
     * IMAGE:
     * Image analysis uses deepfake_classification.
     * Fusion backend expects ai_classification.
     */
    if (
        modality === "IMAGE" &&
        !normalized.ai_classification &&
        normalized.deepfake_classification
    ) {
        normalized.ai_classification = {
            ...normalized.deepfake_classification
        };
    }

    /*
     * VIDEO:
     * Fusion backend expects:
     *
     * temporal_analysis.mean_fake_probability
     *
     * The backend already returns this structure, so
     * nothing needs to be changed.
     */

    /*
     * AUDIO:
     * Audio already exposes ai_classification.
     */

    /*
     * URL:
     * URL already exposes ai_classification.
     */

    return normalized;
}


/* ============================================================
   STORE MODALITY RESULT
   ============================================================ */

function storeFusionResult(report) {
    const modality = getResultModality(report);

    if (!modality) {
        console.warn(
            "DeepGuard Fusion: Unable to determine modality."
        );
        return;
    }

    const normalized = normalizeFusionReport(report);

    if (!normalized) {
        console.warn(
            "DeepGuard Fusion: Unable to normalize result."
        );
        return;
    }

    fusionSession[modality] = normalized;

    console.log(
        `DeepGuard Fusion: Stored ${modality} result.`,
        normalized
    );
}


/* ============================================================
   AVAILABLE FUSION MODALITIES
   ============================================================ */

function getAvailableFusionModalities() {
    return Object.keys(fusionSession).filter(
        modality =>
            fusionSession[modality] !== null
    );
}


/* ============================================================
   BUILD FUSION PAYLOAD
   ============================================================ */

function buildFusionPayload() {
    const payload = {};

    if (fusionSession.IMAGE) {
        payload.image = fusionSession.IMAGE;
    }

    if (fusionSession.VIDEO) {
        payload.video = fusionSession.VIDEO;
    }

    if (fusionSession.AUDIO) {
        payload.audio = fusionSession.AUDIO;
    }

    if (fusionSession.URL) {
        payload.url = fusionSession.URL;
    }

    return payload;
}


/* ============================================================
   SAFE HTML ESCAPE
   ============================================================ */

function escapeFusionHTML(value) {
    return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}


/* ============================================================
   CREATE FUSION PANEL
   ============================================================ */

function ensureFusionPanel() {
    if (fusionPanel) {
        return fusionPanel;
    }

    if (!resultsSection) {
        return null;
    }

    fusionPanel =
        document.createElement("section");

    fusionPanel.id =
        "crossModalFusionPanel";

    fusionPanel.className =
        "fusion-panel";

    fusionPanel.innerHTML = `
        <div class="fusion-panel-header">
            <div>
                <h2>Cross-Modal Fusion</h2>
                <p>
                    Combined forensic assessment across
                    available modalities.
                </p>
            </div>

            <button
                type="button"
                id="clearFusionButton"
                class="secondary-button"
            >
                Clear Fusion Session
            </button>
        </div>

        <div
            id="fusionWaiting"
            class="fusion-waiting"
        >
            Analyze at least two modalities to
            generate a cross-modal assessment.
        </div>

        <div
            id="fusionResultContent"
            class="fusion-result-content hidden"
        ></div>
    `;

    resultsSection.insertAdjacentElement(
        "afterend",
        fusionPanel
    );

    const clearButton =
        document.getElementById(
            "clearFusionButton"
        );

    clearButton?.addEventListener(
        "click",
        clearFusionSession
    );

    return fusionPanel;
}


/* ============================================================
   FUSION WAITING STATE
   ============================================================ */

function renderFusionWaiting(message) {
    const panel =
        ensureFusionPanel();

    if (!panel) {
        return;
    }

    const waiting =
        document.getElementById(
            "fusionWaiting"
        );

    const resultContent =
        document.getElementById(
            "fusionResultContent"
        );

    if (waiting) {
        waiting.textContent =
            message ||
            "Analyze at least two modalities to generate a cross-modal assessment.";

        waiting.classList.remove("hidden");
    }

    resultContent?.classList.add(
        "hidden"
    );
}


/* ============================================================
   DISPLAY FUSION RESULT
   ============================================================ */

function displayFusionResult(result) {
    const panel =
        ensureFusionPanel();

    if (!panel) {
        return;
    }

    const waiting =
        document.getElementById(
            "fusionWaiting"
        );

    const resultContent =
        document.getElementById(
            "fusionResultContent"
        );

    if (!resultContent) {
        return;
    }

    waiting?.classList.add(
        "hidden"
    );

    resultContent.classList.remove(
        "hidden"
    );

    if (
        !result ||
        result.status !== "FUSION_COMPLETED"
    ) {
        resultContent.innerHTML = `
            <div class="fusion-error">
                <strong>Fusion unavailable</strong>
                <p>
                    ${
                        escapeFusionHTML(
                            result?.message ||
                            "Cross-modal fusion could not be completed."
                        )
                    }
                </p>
            </div>
        `;
        return;
    }

    const combinedScore =
        result.combined_suspicion_score;

    const assessment =
        result.overall_assessment ||
        "UNKNOWN";

    const modalities =
        Array.isArray(
            result.modalities_used
        )
            ? result.modalities_used
            : [];

    const modalityResults =
        Array.isArray(
            result.modality_results
        )
            ? result.modality_results
            : [];

    const weights =
        result.weights || {};

    const calibrated =
        result.calibrated === true;

    const limitations =
        Array.isArray(
            result.limitations
        )
            ? result.limitations
            : [];

    const assessmentClass =
        assessment === "HIGH_RISK"
            ? "fusion-high-risk"
            : assessment === "SUSPICIOUS"
                ? "fusion-suspicious"
                : "fusion-low-risk";

    const modalityRows =
        modalityResults
            .map(item => {
                const score =
                    item.suspicion_score;

                const weight =
                    weights[item.modality];

                return `
                    <div class="fusion-modality-row">

                        <div class="fusion-modality-name">
                            <strong>
                                ${escapeFusionHTML(
                                    item.modality
                                )}
                            </strong>

                            <span>
                                ${escapeFusionHTML(
                                    item.status ||
                                    "UNKNOWN"
                                )}
                            </span>
                        </div>

                        <div class="fusion-modality-score">
                            ${
                                score !== null &&
                                score !== undefined
                                    ? `${Number(score).toFixed(2)}`
                                    : "—"
                            }
                        </div>

                        <div class="fusion-modality-weight">
                            ${
                                weight !== undefined
                                    ? `${(
                                        Number(weight) *
                                        100
                                    ).toFixed(2)}%`
                                    : "—"
                            }
                        </div>
                    </div>
                `;
            })
            .join("");

    const limitationHTML =
        limitations.length > 0
            ? `
                <ul class="fusion-limitations">
                    ${limitations
                        .map(
                            limitation =>
                                `<li>${escapeFusionHTML(
                                    limitation
                                )}</li>`
                        )
                        .join("")}
                </ul>
              `
            : `
                <p>
                    No additional limitations reported.
                </p>
              `;

    resultContent.innerHTML = `
        <div class="fusion-summary">

            <div class="fusion-score-card">
                <span class="fusion-label">
                    Combined Suspicion Score
                </span>

                <strong class="fusion-score">
                    ${
                        combinedScore !== null &&
                        combinedScore !== undefined
                            ? `${Number(
                                combinedScore
                            ).toFixed(2)} / 100`
                            : "—"
                    }
                </strong>
            </div>

            <div
                class="fusion-assessment-card ${assessmentClass}"
            >
                <span class="fusion-label">
                    Overall Assessment
                </span>

                <strong>
                    ${escapeFusionHTML(
                        assessment
                    )}
                </strong>
            </div>

            <div class="fusion-count-card">
                <span class="fusion-label">
                    Modalities Used
                </span>

                <strong>
                    ${modalities.length}
                </strong>
            </div>

        </div>

        <div class="fusion-modalities-used">
            <h3>Modalities Included</h3>

            <div class="fusion-chip-container">
                ${
                    modalities
                        .map(
                            modality =>
                                `<span class="fusion-chip">
                                    ${escapeFusionHTML(
                                        modality
                                    )}
                                </span>`
                        )
                        .join("")
                }
            </div>
        </div>

        <div class="fusion-modality-table">
            <h3>Modality Contributions</h3>

            <div class="fusion-modality-header">
                <span>Modality</span>
                <span>Score</span>
                <span>Weight</span>
            </div>

            ${modalityRows}
        </div>

        <div class="fusion-method">
            <h3>Fusion Method</h3>

            <p>
                ${escapeFusionHTML(
                    result.fusion_method ||
                    "Equal-weight fusion"
                )}
            </p>
        </div>

        <div class="fusion-calibration">
            <h3>Calibration Status</h3>

            <p>
                ${
                    calibrated
                        ? "CALIBRATED"
                        : "NOT CALIBRATED"
                }
            </p>
        </div>

        <div class="fusion-limitations-section">
            <h3>Research / Prototype Limitations</h3>

            ${limitationHTML}
        </div>
    `;
}


/* ============================================================
   RUN CROSS-MODAL FUSION
   ============================================================ */

async function runCrossModalFusion() {
    if (fusionRequestInProgress) {
        return;
    }

    const available =
        getAvailableFusionModalities();

    /*
     * Fusion is meaningful only when at least
     * two independent modalities are available.
     */
    if (available.length < 2) {
        renderFusionWaiting(
            `Fusion waiting: ${available.length} modality ` +
            `${
                available.length === 1
                    ? "is"
                    : "are"
            } currently available. Analyze another modality.`
        );
        return;
    }

    const payload =
        buildFusionPayload();

    if (
        !payload.image &&
        !payload.video &&
        !payload.audio &&
        !payload.url
    ) {
        renderFusionWaiting(
            "No valid modality results are available."
        );
        return;
    }

    fusionRequestInProgress = true;

    const panel =
        ensureFusionPanel();

    const waiting =
        document.getElementById(
            "fusionWaiting"
        );

    const resultContent =
        document.getElementById(
            "fusionResultContent"
        );

    waiting?.classList.remove(
        "hidden"
    );

    resultContent?.classList.add(
        "hidden"
    );

    if (waiting) {
        waiting.textContent =
            `Combining ${available.length} modalities...`;
    }

    try {
        const response =
            await fetch(
                FUSION_ENDPOINT,
                {
                    method: "POST",

                    headers: {
                        "Content-Type":
                            "application/json",

                        "Accept":
                            "application/json"
                    },

                    body:
                        JSON.stringify(
                            payload
                        )
                }
            );

        if (!response.ok) {
            const errorText =
                await response.text();

            throw new Error(
                `Fusion backend error ${response.status}: ${errorText}`
            );
        }

        const result =
            await response.json();

        console.log(
            "DEEPGUARD AI FUSION RESPONSE",
            result
        );

        displayFusionResult(
            result
        );

    } catch (error) {
        console.error(
            "DeepGuard AI fusion error:",
            error
        );

        if (waiting) {
            waiting.textContent =
                `Fusion failed: ${error.message}`;
        }

        resultContent?.classList.add(
            "hidden"
        );

    } finally {
        fusionRequestInProgress =
            false;
    }
}


/* ============================================================
   UPDATE FUSION AFTER MODALITY ANALYSIS
   ============================================================ */

function updateFusionAfterAnalysis(report) {
    if (!report) {
        return;
    }

    storeFusionResult(
        report
    );

    const available =
        getAvailableFusionModalities();

    if (available.length < 2) {
        renderFusionWaiting(
            `Fusion waiting for another modality. ` +
            `Currently available: ${available.join(
                ", "
            ) || "None"}.`
        );
        return;
    }

    runCrossModalFusion();
}


/* ============================================================
   CLEAR FUSION SESSION
   ============================================================ */

function clearFusionSession() {
    fusionSession.IMAGE = null;
    fusionSession.VIDEO = null;
    fusionSession.AUDIO = null;
    fusionSession.URL = null;

    renderFusionWaiting(
        "Fusion session cleared. Analyze at least two modalities to begin a new cross-modal assessment."
    );

    console.log(
        "DeepGuard Fusion: Session cleared."
    );
}


/* ============================================================
   INITIALIZE FUSION PANEL
   ============================================================ */

ensureFusionPanel();

renderFusionWaiting(
    "Analyze at least two modalities to generate a cross-modal assessment."
);


/* ============================================================
   FORMAT HELPERS
   ============================================================ */

function formatProbability(value) {

    if (
        value === null ||
        value === undefined ||
        value === "" ||
        !Number.isFinite(Number(value))
    ) {
        return "—";
    }

    return `${(Number(value) * 100).toFixed(2)}%`;
}


function formatPercentage(value) {

    if (
        value === null ||
        value === undefined ||
        value === "" ||
        !Number.isFinite(Number(value))
    ) {
        return "—";
    }

    return `${Number(value).toFixed(2)}%`;
}


function formatDuration(seconds) {

    if (
        seconds === null ||
        seconds === undefined ||
        !Number.isFinite(Number(seconds))
    ) {
        return "—";
    }

    const total = Math.round(Number(seconds));

    const minutes = Math.floor(total / 60);
    const remaining = total % 60;

    return `${minutes}m ${remaining}s`;
}


/* ============================================================
   STATUS HELPERS
   ============================================================ */

function setModuleStatus(element, text) {

    if (element) {
        element.textContent = text;
    }
}


/* ============================================================
   BACKEND URL RESOLVER
   ============================================================ */

function resolveBackendURL(path) {

    if (!path) {
        return null;
    }

    const url = String(path).replace(/\\/g, "/");

    if (
        url.startsWith("http://") ||
        url.startsWith("https://")
    ) {
        return url;
    }

    if (url.startsWith("/")) {
        return `${API_URL}${url}`;
    }

    return `${API_URL}/${url}`;
}


/* ============================================================
   RECURSIVE NUMERIC VALUE FINDER
   ============================================================ */

function findNumericValue(
    object,
    possibleKeys,
    visited = new WeakSet()
) {

    if (
        object === null ||
        object === undefined ||
        typeof object !== "object"
    ) {
        return null;
    }

    if (visited.has(object)) {
        return null;
    }

    visited.add(object);

    const wanted = possibleKeys.map(key =>
        String(key)
            .toLowerCase()
            .replace(/[_\-\s]/g, "")
    );

    if (!Array.isArray(object)) {

        for (const key of Object.keys(object)) {

            const normalized =
                String(key)
                    .toLowerCase()
                    .replace(/[_\-\s]/g, "");

            const value = object[key];

            if (
                wanted.includes(normalized) &&
                typeof value === "number" &&
                Number.isFinite(value)
            ) {
                return value;
            }
        }

        for (const key of Object.keys(object)) {

            const value = object[key];

            if (
                value &&
                typeof value === "object"
            ) {

                const result =
                    findNumericValue(
                        value,
                        possibleKeys,
                        visited
                    );

                if (result !== null) {
                    return result;
                }
            }
        }

        return null;
    }

    for (const item of object) {

        if (
            item &&
            typeof item === "object"
        ) {

            const result =
                findNumericValue(
                    item,
                    possibleKeys,
                    visited
                );

            if (result !== null) {
                return result;
            }
        }
    }

    return null;
}


/* ============================================================
   EVIDENCE DISPLAY
   ============================================================ */

function displayEvidence(report) {

    if (!evidenceList) {
        return;
    }

    evidenceList.innerHTML = "";

    const evidence =
        Array.isArray(report.evidence)
            ? report.evidence
            : [];

    if (evidence.length === 0) {

        const item =
            document.createElement("div");

        item.className = "evidence-item";

        item.textContent =
            "Forensic analysis completed successfully.";

        evidenceList.appendChild(item);

        return;
    }

    evidence.forEach(entry => {

        const item =
            document.createElement("div");

        item.className = "evidence-item";

        if (typeof entry === "string") {

            item.textContent = entry;

        } else {

            const category =
                entry.category
                    ? `[${entry.category}] `
                    : "";

            const signal =
                entry.signal || "";

            const observation =
                entry.observation || "";

            item.textContent =
                category +
                signal +
                (
                    observation
                        ? `: ${observation}`
                        : ""
                );
        }

        evidenceList.appendChild(item);
    });
}


/* ============================================================
   URL EVIDENCE DISPLAY
   ============================================================ */

function displayURLEvidence(data) {

    if (!urlIndicators) {
        return;
    }

    urlIndicators.innerHTML = "";

    const indicators =
        Array.isArray(data.suspicious_indicators)
            ? data.suspicious_indicators
            : [];

    if (indicators.length === 0) {

        const item =
            document.createElement("div");

        item.className = "evidence-item";

        item.textContent =
            "No suspicious indicators detected.";

        urlIndicators.appendChild(item);

    } else {

        indicators.forEach(indicator => {

            const item =
                document.createElement("div");

            item.className = "evidence-item";

            if (typeof indicator === "string") {

                item.textContent = indicator;

            } else {

                const name =
                    indicator.indicator ||
                    indicator.name ||
                    indicator.signal ||
                    "Indicator";

                const value =
                    indicator.observation ??
                    indicator.value ??
                    indicator.description ??
                    "";

                const points =
                    indicator.points !== undefined
                        ? ` (${indicator.points} points)`
                        : "";

                item.textContent =
                    `${name}: ${value}${points}`;
            }

            urlIndicators.appendChild(item);
        });
    }


    /* URL evidence */

    if (urlEvidence) {

        urlEvidence.innerHTML = "";

        const evidence =
            Array.isArray(data.evidence)
                ? data.evidence
                : [];

        evidence.forEach(entry => {

            const item =
                document.createElement("div");

            item.className = "evidence-item";

            if (typeof entry === "string") {

                item.textContent = entry;

            } else {

                const category =
                    entry.category
                        ? `[${entry.category}] `
                        : "";

                const signal =
                    entry.signal ||
                    "";

                const observation =
                    entry.observation ||
                    "";

                item.textContent =
                    category +
                    signal +
                    (
                        observation
                            ? `: ${observation}`
                            : ""
                    );
            }

            urlEvidence.appendChild(item);
        });
    }
}


/* ============================================================
   URL FEATURE DISPLAY
   ============================================================ */

function displayURLFeatures(features) {

    if (!urlFeatures) {
        return;
    }

    urlFeatures.innerHTML = "";

    if (
        !features ||
        typeof features !== "object"
    ) {

        const item =
            document.createElement("div");

        item.className = "module";

        item.textContent =
            "No URL features available.";

        urlFeatures.appendChild(item);

        return;
    }


    const preferredKeys = [
        "scheme",
        "hostname",
        "port",
        "path",
        "query_count",
        "url_length",
        "hostname_length",
        "path_length",
        "subdomain_count",
        "hyphen_count",
        "digit_count",
        "special_character_count",
        "https",
        "at_symbol",
        "double_slash_path",
        "percent_encoding",
        "ip_address",
        "shortener",
        "suspicious_tld",
        "tld",
        "hostname_entropy"
    ];


    const keys =
        preferredKeys.filter(
            key =>
                Object.prototype.hasOwnProperty.call(
                    features,
                    key
                )
        );


    const remaining =
        Object.keys(features).filter(
            key =>
                !keys.includes(key)
        );


    const orderedKeys =
        [...keys, ...remaining];


    orderedKeys.forEach(key => {

        const module =
            document.createElement("div");

        module.className = "module";


        const label =
            document.createElement("span");

        label.textContent =
            key
                .replace(/_/g, " ")
                .replace(/\b\w/g, char =>
                    char.toUpperCase()
                );


        const value =
            document.createElement("strong");

        const raw =
            features[key];


        if (Array.isArray(raw)) {

            value.textContent =
                raw.length
                    ? raw.join(", ")
                    : "None";

        } else if (
            typeof raw === "boolean"
        ) {

            value.textContent =
                raw
                    ? "YES"
                    : "NO";

        } else if (
            raw === null ||
            raw === undefined ||
            raw === ""
        ) {

            value.textContent = "—";

        } else {

            value.textContent =
                String(raw);
        }


        module.appendChild(label);
        module.appendChild(value);

        urlFeatures.appendChild(module);
    });
}


/* ============================================================
   FORENSIC MODULE STATUS
   ============================================================ */

function updateForensicModules(
    report,
    detectedFaces,
    isVideo
) {

    if (isVideo) {

        const video =
            report.video || {};

        const vf =
            video.video_forensics || {};

        setModuleStatus(
            faceDetectionStatus,
            vf.frames_with_faces > 0
                ? "COMPLETED"
                : "NO DATA"
        );

        setModuleStatus(
            facialGeometryStatus,
            vf.frames_with_geometry > 0
                ? "COMPLETED"
                : "NO DATA"
        );

        setModuleStatus(
            facialSymmetryStatus,
            vf.frames_with_symmetry > 0
                ? "COMPLETED"
                : "NO DATA"
        );

        setModuleStatus(
            landmarkDisplacementStatus,
            vf.frames_with_displacement > 0
                ? "COMPLETED"
                : "NO DATA"
        );

        setModuleStatus(
            facialTextureStatus,
            vf.frames_with_texture > 0
                ? "COMPLETED"
                : "NO DATA"
        );

        setModuleStatus(
            facialArtifactsStatus,
            vf.frames_with_artifacts > 0
                ? "COMPLETED"
                : "NO DATA"
        );

        return;
    }


    setModuleStatus(
        faceDetectionStatus,
        Number(detectedFaces) > 0
            ? "COMPLETED"
            : "—"
    );


    const text =
        JSON.stringify(report).toLowerCase();


    setModuleStatus(
        facialGeometryStatus,
        text.includes("facial_geometry")
            ? "COMPLETED"
            : "—"
    );

    setModuleStatus(
        facialSymmetryStatus,
        text.includes("facial_symmetry")
            ? "COMPLETED"
            : "—"
    );

    setModuleStatus(
        landmarkDisplacementStatus,
        text.includes("landmark_displacement")
            ? "COMPLETED"
            : "—"
    );

    setModuleStatus(
        facialTextureStatus,
        text.includes("facial_texture")
            ? "COMPLETED"
            : "—"
    );

    setModuleStatus(
        facialArtifactsStatus,
        text.includes("facial_artifacts")
            ? "COMPLETED"
            : "—"
    );
}


/* ============================================================
   RESET SPECIAL PANELS
   ============================================================ */

function hideSpecialPanels() {

    urlResultsPanel?.classList.add("hidden");

    videoForensicsPanel?.classList.add("hidden");

    videoMetadataPanel?.classList.add("hidden");

    audioForensicsPanel?.classList.add("hidden");

    audioVisualizationsPanel?.classList.add("hidden");
}


/* ============================================================
   RESET URL RESULTS
   ============================================================ */

function resetURLResults() {

    urlResultsPanel?.classList.add("hidden");

    if (urlPrediction) {
        urlPrediction.textContent = "—";
    }

    if (urlRiskScore) {
        urlRiskScore.textContent = "—";
    }

    if (urlRiskLevel) {
        urlRiskLevel.textContent = "—";
    }

    if (urlConfidence) {
        urlConfidence.textContent = "—";
    }

    if (urlModel) {
        urlModel.textContent = "—";
    }

    if (urlCalibration) {
        urlCalibration.textContent = "—";
    }

    if (urlIndicators) {
        urlIndicators.innerHTML = "";
    }

    if (urlFeatures) {
        urlFeatures.innerHTML = "";
    }

    if (urlEvidence) {
        urlEvidence.innerHTML = "";
    }
}


/* ============================================================
   ANALYSIS MODE
   ============================================================ */

function setAnalysisMode(mode) {

    analysisMode = mode;


    imageModeButton?.classList.toggle(
        "active",
        mode === "image"
    );

    videoModeButton?.classList.toggle(
        "active",
        mode === "video"
    );

    audioModeButton?.classList.toggle(
        "active",
        mode === "audio"
    );

    urlModeButton?.classList.toggle(
        "active",
        mode === "url"
    );


    /* URL MODE */

    if (mode === "url") {

        resetSelection();

        hideSpecialPanels();

        if (uploadDescription) {
            uploadDescription.textContent =
                "URL analysis selected";
        }

        dropZone?.classList.add("hidden");

        previewContainer?.classList.add("hidden");

        audioPreview?.classList.add("hidden");

        analyzeButton?.classList.add("hidden");

        urlInputPanel?.classList.remove("hidden");

        resultsSection?.classList.add("hidden");

        urlInput?.focus();

        return;
    }


    /* FILE MODES */

    dropZone?.classList.remove("hidden");

    analyzeButton?.classList.remove("hidden");

    urlInputPanel?.classList.add("hidden");

    resetURLResults();


    if (mode === "video") {

        if (fileInput) {

            fileInput.accept =
                "video/mp4," +
                "video/webm," +
                "video/quicktime," +
                "video/x-msvideo," +
                "video/x-matroska";
        }

        if (uploadDescription) {

            uploadDescription.textContent =
                "Drag & drop a video here or select a video file";
        }

    } else if (mode === "audio") {

        if (fileInput) {

            fileInput.accept =
                "audio/wav," +
                "audio/x-wav," +
                "audio/mpeg," +
                "audio/mp4," +
                "audio/x-m4a," +
                "audio/flac," +
                "audio/ogg";
        }

        if (uploadDescription) {

            uploadDescription.textContent =
                "Drag & drop an audio file here or select an audio file";
        }

    } else {

        if (fileInput) {

            fileInput.accept =
                "image/jpeg," +
                "image/png," +
                "image/webp";
        }

        if (uploadDescription) {

            uploadDescription.textContent =
                "Drag & drop an image here or select a file";
        }
    }


    resetSelection();
}


/* ============================================================
   MODE BUTTON EVENTS
   ============================================================ */

imageModeButton?.addEventListener(
    "click",
    () => setAnalysisMode("image")
);

videoModeButton?.addEventListener(
    "click",
    () => setAnalysisMode("video")
);

audioModeButton?.addEventListener(
    "click",
    () => setAnalysisMode("audio")
);

urlModeButton?.addEventListener(
    "click",
    () => setAnalysisMode("url")
);


/* ============================================================
   FILE HANDLING
   ============================================================ */

function handleFile(file) {

    if (!file) {
        return;
    }


    /* IMAGE */

    if (analysisMode === "image") {

        const allowed = [
            "image/jpeg",
            "image/png",
            "image/webp"
        ];

        if (!allowed.includes(file.type)) {

            alert(
                "Please upload a JPEG, PNG or WebP image."
            );

            return;
        }

        if (file.size > 20 * 1024 * 1024) {

            alert(
                "Image exceeds the 20 MB limit."
            );

            return;
        }
    }


    /* VIDEO */

    else if (analysisMode === "video") {

        const allowed = [
            "video/mp4",
            "video/webm",
            "video/quicktime",
            "video/x-msvideo",
            "video/x-matroska"
        ];

        const extension =
            file.name
                .split(".")
                .pop()
                .toLowerCase();

        const allowedExtensions = [
            "mp4",
            "webm",
            "mov",
            "avi",
            "mkv"
        ];

        if (
            !allowed.includes(file.type) &&
            !allowedExtensions.includes(extension)
        ) {

            alert(
                "Please upload MP4, WebM, MOV, AVI or MKV video."
            );

            return;
        }

        if (file.size > 200 * 1024 * 1024) {

            alert(
                "Video exceeds the 200 MB limit."
            );

            return;
        }
    }


    /* AUDIO */

    else if (analysisMode === "audio") {

        const allowed = [
            "audio/wav",
            "audio/x-wav",
            "audio/wave",
            "audio/mpeg",
            "audio/mp3",
            "audio/mp4",
            "audio/x-m4a",
            "audio/flac",
            "audio/ogg",
            "audio/vorbis"
        ];

        const extension =
            file.name
                .split(".")
                .pop()
                .toLowerCase();

        const allowedExtensions = [
            "wav",
            "mp3",
            "m4a",
            "flac",
            "ogg"
        ];

        if (
            !allowed.includes(file.type) &&
            !allowedExtensions.includes(extension)
        ) {

            alert(
                "Please upload WAV, MP3, M4A, FLAC or OGG audio."
            );

            return;
        }

        if (file.size > 100 * 1024 * 1024) {

            alert(
                "Audio exceeds the 100 MB limit."
            );

            return;
        }
    }


    selectedFile = file;


    if (fileName) {
        fileName.textContent = file.name;
    }


    const objectURL =
        URL.createObjectURL(file);


    /* IMAGE PREVIEW */

    if (analysisMode === "image") {

        if (imagePreview) {

            imagePreview.src =
                objectURL;

            imagePreview.classList.remove(
                "hidden"
            );
        }

        videoPreview?.classList.add("hidden");

        audioPreview?.classList.add("hidden");
    }


    /* VIDEO PREVIEW */

    else if (analysisMode === "video") {

        if (videoPreview) {

            videoPreview.src =
                objectURL;

            videoPreview.classList.remove(
                "hidden"
            );
        }

        imagePreview?.classList.add("hidden");

        audioPreview?.classList.add("hidden");
    }


    /* AUDIO PREVIEW */

    else if (analysisMode === "audio") {

        imagePreview?.classList.add("hidden");

        videoPreview?.classList.add("hidden");

        if (audioPreview) {

            audioPreview.src =
                objectURL;

            audioPreview.classList.remove(
                "hidden"
            );
        }
    }


    previewContainer?.classList.remove(
        "hidden"
    );


    if (analyzeButton) {
        analyzeButton.disabled = false;
    }
}


/* ============================================================
   RESET FILE SELECTION
   ============================================================ */

function resetSelection() {

    selectedFile = null;


    if (fileInput) {
        fileInput.value = "";
    }


    if (imagePreview) {

        imagePreview.src = "";

        imagePreview.classList.add(
            "hidden"
        );
    }


    if (videoPreview) {

        videoPreview.pause();

        videoPreview.src = "";

        videoPreview.classList.add(
            "hidden"
        );
    }


    if (audioPreview) {

        audioPreview.pause();

        audioPreview.src = "";

        audioPreview.classList.add(
            "hidden"
        );
    }


    if (fileName) {

        fileName.textContent =
            "No file selected";
    }


    previewContainer?.classList.add(
        "hidden"
    );


    if (analyzeButton) {

        analyzeButton.disabled =
            true;
    }
}


/* ============================================================
   FILE UI EVENTS
   ============================================================ */

removeButton?.addEventListener(
    "click",
    resetSelection
);


browseButton?.addEventListener(
    "click",
    () => fileInput?.click()
);


fileInput?.addEventListener(
    "change",
    event => {

        const file =
            event.target.files?.[0];

        if (file) {
            handleFile(file);
        }
    }
);


dropZone?.addEventListener(
    "dragover",
    event => {

        event.preventDefault();

        dropZone.classList.add(
            "dragover"
        );
    }
);


dropZone?.addEventListener(
    "dragleave",
    () => {

        dropZone.classList.remove(
            "dragover"
        );
    }
);


dropZone?.addEventListener(
    "drop",
    event => {

        event.preventDefault();

        dropZone.classList.remove(
            "dragover"
        );

        const file =
            event.dataTransfer.files?.[0];

        if (file) {
            handleFile(file);
        }
    }
);


/* ============================================================
   GRAD-CAM
   ============================================================ */

function displayGradCAM(data) {

    let heatmap = null;

    if (data) {

        heatmap =
            data.gradcam?.result?.heatmap ||
            data.gradcam?.image ||
            null;
    }


    if (!heatmap) {

        gradcamImage?.classList.add(
            "hidden"
        );

        gradcamPlaceholder?.classList.remove(
            "hidden"
        );

        if (gradcamPlaceholder) {

            gradcamPlaceholder.textContent =
                "Grad-CAM visualization unavailable.";
        }

        return;
    }


    const url =
        resolveBackendURL(heatmap);


    if (!url || !gradcamImage) {
        return;
    }


    gradcamImage.onload = () => {

        gradcamImage.classList.remove(
            "hidden"
        );

        gradcamPlaceholder?.classList.add(
            "hidden"
        );
    };


    gradcamImage.onerror = () => {

        gradcamImage.classList.add(
            "hidden"
        );

        gradcamPlaceholder?.classList.remove(
            "hidden"
        );

        if (gradcamPlaceholder) {

            gradcamPlaceholder.textContent =
                "Grad-CAM visualization could not be loaded.";
        }
    };


    gradcamImage.src =
        `${url}?t=${Date.now()}`;
}


/* ============================================================
   VIDEO RESULTS
   ============================================================ */

function displayVideoResults(report) {

    hideSpecialPanels();

    videoForensicsPanel?.classList.remove(
        "hidden"
    );

    videoMetadataPanel?.classList.remove(
        "hidden"
    );


    const video =
        report.video || {};

    const metadata =
        video.metadata || {};

    const vf =
        video.video_forensics || {};

    const temporal =
        video.temporal_analysis || {};


    if (videoFramesAnalyzed) {

        videoFramesAnalyzed.textContent =
            vf.frames_analyzed ?? "—";
    }


    if (videoFaceCoverage) {

        videoFaceCoverage.textContent =
            formatPercentage(
                vf.face_detection_coverage
            );
    }


    if (videoLandmarkCoverage) {

        videoLandmarkCoverage.textContent =
            formatPercentage(
                vf.landmark_coverage
            );
    }


    if (videoMaximumLandmarks) {

        videoMaximumLandmarks.textContent =
            vf.maximum_landmarks_in_frame ?? "—";
    }


    if (videoMeanFakeProbability) {

        videoMeanFakeProbability.textContent =
            formatProbability(
                temporal.mean_fake_probability
            );
    }


    if (videoPredictionChange) {

        videoPredictionChange.textContent =
            temporal.prediction_change_count ?? "—";
    }


    if (videoResolution) {

        videoResolution.textContent =
            metadata.width &&
            metadata.height
                ? `${metadata.width} × ${metadata.height}`
                : "—";
    }


    if (videoFPS) {

        videoFPS.textContent =
            metadata.fps
                ? `${metadata.fps} FPS`
                : "—";
    }


    if (videoDuration) {

        videoDuration.textContent =
            formatDuration(
                metadata.duration_seconds
            );
    }


    if (videoTotalFrames) {

        videoTotalFrames.textContent =
            metadata.frame_count ?? "—";
    }


    const frames =
        Array.isArray(video.frames)
            ? video.frames
            : [];


    const firstFrame =
        frames[0] || {};


    const summary =
        firstFrame.forensic_summary || {};


    if (faceCount) {

        faceCount.textContent =
            String(
                summary.face_count ?? 0
            );
    }


    if (landmarkCount) {

        landmarkCount.textContent =
            String(
                summary.total_landmarks ?? 0
            );
    }


    const firstClassification =
        firstFrame.classification || {};


    if (prediction) {

        prediction.textContent =
            firstClassification.prediction
                ? String(
                    firstClassification.prediction
                ).toUpperCase()
                : "UNAVAILABLE";
    }


    if (fakeProbability) {

        fakeProbability.textContent =
            formatProbability(
                temporal.mean_fake_probability
            );
    }


    if (realProbability) {

        realProbability.textContent =
            temporal.mean_fake_probability !== null &&
            temporal.mean_fake_probability !== undefined
                ? formatProbability(
                    1 -
                    Number(
                        temporal.mean_fake_probability
                    )
                )
                : "—";
    }


    if (mediaModelInfo) {

        mediaModelInfo.textContent =
            "ResNet-18 Prototype Model";
    }


    if (probabilityLabel1) {
        probabilityLabel1.textContent =
            "Fake Probability";
    }

    if (probabilityLabel2) {
        probabilityLabel2.textContent =
            "Real Probability";
    }


    updateForensicModules(
        report,
        summary.face_count || 0,
        true
    );


    displayGradCAM(video);
}


/* ============================================================
   IMAGE RESULTS
   ============================================================ */

function displayImageResults(report) {

    hideSpecialPanels();


    const classifier =
        report.deepfake_classification || {};


    if (prediction) {

        prediction.textContent =
            classifier.prediction
                ? String(
                    classifier.prediction
                ).toUpperCase()
                : "UNAVAILABLE";
    }


    if (fakeProbability) {

        fakeProbability.textContent =
            formatProbability(
                classifier.fake_probability
            );
    }


    if (realProbability) {

        realProbability.textContent =
            formatProbability(
                classifier.real_probability
            );
    }


    if (probabilityLabel1) {
        probabilityLabel1.textContent =
            "Fake Probability";
    }

    if (probabilityLabel2) {
        probabilityLabel2.textContent =
            "Real Probability";
    }


    if (mediaModelInfo) {

        mediaModelInfo.textContent =
            classifier.model ||
            "ResNet-18 Prototype Model";
    }


    const detectedFaces =
        findNumericValue(
            report,
            [
                "face_count",
                "number_of_faces",
                "faces_detected"
            ]
        ) ?? 0;


    const landmarks =
        findNumericValue(
            report,
            [
                "landmark_count",
                "landmarks_count",
                "number_of_landmarks",
                "total_landmarks"
            ]
        ) ?? 0;


    if (faceCount) {

        faceCount.textContent =
            String(detectedFaces);
    }


    if (landmarkCount) {

        landmarkCount.textContent =
            String(landmarks);
    }


    if (digitalForensicsStatus) {

        digitalForensicsStatus.textContent =
            "COMPLETED";
    }


    updateForensicModules(
        report,
        detectedFaces,
        false
    );


    const explainableAI =
        report.explainable_ai || {};

    const gradcam =
        explainableAI.results || {};


    displayGradCAM({
        gradcam: {
            result: gradcam
        }
    });
}


/* ============================================================
   AUDIO RESULTS
   ============================================================ */

function displayAudioResults(report) {

    hideSpecialPanels();


    audioForensicsPanel?.classList.remove(
        "hidden"
    );

    audioVisualizationsPanel?.classList.remove(
        "hidden"
    );


    const audio =
        report.audio || {};

    const features =
        audio.features || {};

    const visualizations =
        audio.visualizations || {};

    const classifier =
        report.ai_classification || {};


    if (prediction) {

        prediction.textContent =
            classifier.prediction
                ? String(
                    classifier.prediction
                ).toUpperCase()
                : "UNAVAILABLE";
    }


    if (fakeProbability) {

        fakeProbability.textContent =
            formatProbability(
                classifier.fake_probability
            );
    }


    if (realProbability) {

        realProbability.textContent =
            formatProbability(
                classifier.real_probability
            );
    }


    if (probabilityLabel1) {
        probabilityLabel1.textContent =
            "Fake Probability";
    }

    if (probabilityLabel2) {
        probabilityLabel2.textContent =
            "Real Probability";
    }


    if (mediaModelInfo) {

        mediaModelInfo.textContent =
            classifier.model ||
            "Audio Deepfake Classifier";
    }


    if (faceCount) {
        faceCount.textContent = "N/A";
    }


    if (landmarkCount) {
        landmarkCount.textContent = "N/A";
    }


    if (audioDuration) {

        audioDuration.textContent =
            formatDuration(
                features.duration_seconds
            );
    }


    if (audioSampleRate) {

        audioSampleRate.textContent =
            features.sample_rate
                ? `${features.sample_rate} Hz`
                : "—";
    }


    if (audioChannels) {

        audioChannels.textContent =
            features.channels ?? "—";
    }


    if (audioModel) {

        audioModel.textContent =
            classifier.model || "—";
    }


    if (audioConfidence) {

        audioConfidence.textContent =
            formatProbability(
                classifier.confidence
            );
    }


    if (audioCalibration) {

        audioCalibration.textContent =
            classifier.calibrated === false
                ? "NOT CALIBRATED"
                : "CALIBRATED";
    }


    if (digitalForensicsStatus) {

        digitalForensicsStatus.textContent =
            "COMPLETED";
    }


    loadAudioVisualization(
        audioWaveform,
        visualizations.waveform
    );

    loadAudioVisualization(
        audioSpectrogram,
        visualizations.spectrogram
    );

    loadAudioVisualization(
        audioMFCC,
        visualizations.mfcc
    );


    setModuleStatus(
        faceDetectionStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        facialGeometryStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        facialSymmetryStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        landmarkDisplacementStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        facialTextureStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        facialArtifactsStatus,
        "NOT APPLICABLE"
    );


    gradcamImage?.classList.add(
        "hidden"
    );

    gradcamPlaceholder?.classList.remove(
        "hidden"
    );


    if (gradcamPlaceholder) {

        gradcamPlaceholder.textContent =
            "Grad-CAM is not applicable to audio analysis.";
    }
}


/* ============================================================
   AUDIO VISUALIZATION
   ============================================================ */

function loadAudioVisualization(
    element,
    path
) {

    if (!element) {
        return;
    }


    if (!path) {

        element.removeAttribute("src");

        element.classList.add(
            "hidden"
        );

        return;
    }


    const url =
        resolveBackendURL(path);


    if (!url) {

        element.classList.add(
            "hidden"
        );

        return;
    }


    element.onload = () => {

        element.classList.remove(
            "hidden"
        );
    };


    element.onerror = () => {

        element.classList.add(
            "hidden"
        );
    };


    element.src =
        `${url}?t=${Date.now()}`;
}


/* ============================================================
   URL RESULTS
   ============================================================ */

function displayURLResults(data) {

    hideSpecialPanels();


    /* Show URL-specific panel */

    urlResultsPanel?.classList.remove(
        "hidden"
    );


    const classification =
        data.ai_classification || {};


    /* URL status */

    if (urlStatusBadge) {

        urlStatusBadge.textContent =
            data.status === "URL_ANALYSIS_COMPLETED"
                ? "COMPLETED"
                : "ANALYZED";
    }


    /* Prediction */

    if (urlPrediction) {

        urlPrediction.textContent =
            classification.prediction
                ? String(
                    classification.prediction
                ).toUpperCase()
                : "UNAVAILABLE";
    }


    /* Risk score */

    if (urlRiskScore) {

        const score =
            classification.risk_score;

        urlRiskScore.textContent =
            score !== undefined &&
            score !== null
                ? `${Number(score).toFixed(2)} / 100`
                : "—";
    }


    /* Risk level */

    if (urlRiskLevel) {

        urlRiskLevel.textContent =
            classification.risk_level
                ? String(
                    classification.risk_level
                ).toUpperCase()
                : "—";
    }


    /* Confidence */

    if (urlConfidence) {

        const confidence =
            classification.confidence;

        urlConfidence.textContent =
            confidence !== undefined &&
            confidence !== null
                ? formatProbability(
                    confidence
                )
                : "—";
    }


    /* Model */

    if (urlModel) {

        urlModel.textContent =
            classification.model ||
            "Explainable URL Risk Engine";
    }


    /* Calibration */

    if (urlCalibration) {

        urlCalibration.textContent =
            classification.calibrated === false
                ? "NOT CALIBRATED"
                : "CALIBRATED";
    }


    /* Main generic classification card */

    if (prediction) {

        prediction.textContent =
            classification.prediction
                ? String(
                    classification.prediction
                ).toUpperCase()
                : "UNAVAILABLE";
    }


    /*
     * IMPORTANT:
     * Do NOT call URL risk score fake probability.
     */

    if (fakeProbability) {
        fakeProbability.textContent = "N/A";
    }

    if (realProbability) {
        realProbability.textContent = "N/A";
    }


    if (probabilityLabel1) {
        probabilityLabel1.textContent =
            "Fake Probability";
    }

    if (probabilityLabel2) {
        probabilityLabel2.textContent =
            "Real Probability";
    }


    if (mediaModelInfo) {

        mediaModelInfo.textContent =
            classification.model ||
            "Explainable URL Risk Engine";
    }


    /* No face analysis for URL */

    if (faceCount) {
        faceCount.textContent = "N/A";
    }

    if (landmarkCount) {
        landmarkCount.textContent = "N/A";
    }


    /* Digital forensics */

    if (digitalForensicsStatus) {

        digitalForensicsStatus.textContent =
            "COMPLETED";
    }


    /* Grad-CAM */

    if (gradcamImage) {

        gradcamImage.classList.add(
            "hidden"
        );

        gradcamImage.removeAttribute(
            "src"
        );
    }


    if (gradcamPlaceholder) {

        gradcamPlaceholder.classList.remove(
            "hidden"
        );

        gradcamPlaceholder.textContent =
            "Grad-CAM is not applicable to URL analysis.";
    }


    /* Facial modules */

    setModuleStatus(
        faceDetectionStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        facialGeometryStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        facialSymmetryStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        landmarkDisplacementStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        facialTextureStatus,
        "NOT APPLICABLE"
    );

    setModuleStatus(
        facialArtifactsStatus,
        "NOT APPLICABLE"
    );


    /* URL indicators */

    displayURLEvidence(data);


    /* URL structural features */

    displayURLFeatures(
        data.url_features || {}
    );
}


/* ============================================================
   REPORT HASH / URL DISPLAY
   ============================================================ */

function displayReportReference(data) {

    if (!reportHash) {
        return;
    }


    const isURL =
        data?.analysis_type === "URL" ||
        data?.status === "URL_ANALYSIS_COMPLETED" ||
        data?.ai_classification?.model_type ===
            "Rule-based prototype";


    if (isURL) {

        reportHash.textContent =
            `Analyzed URL: ${data.url || "Unavailable"}`;

        return;
    }


    const hash =
        data?.sha256 ||
        data?.file_hash ||
        data?.hash ||
        data?.report_hash ||
        "Unavailable";


    reportHash.textContent =
        `SHA-256: ${hash}`;
}


/* ============================================================
   DISPLAY RESULTS
   ============================================================ */

function displayResults(data) {
    const report =
        data?.report ||
        data ||
        {};

    resultsSection?.classList.remove(
        "hidden"
    );

    /*
     * Detect URL before image/video/audio.
     */

    if (
        report.analysis_type === "URL" ||
        report.status === "URL_ANALYSIS_COMPLETED" ||
        report.ai_classification?.model_type ===
            "Rule-based prototype"
    ) {
        displayURLResults(report);

    } else if (
        report.analysis_type === "VIDEO"
    ) {
        displayVideoResults(report);

    } else if (
        report.analysis_type === "AUDIO"
    ) {
        displayAudioResults(report);

    } else {
        displayImageResults(report);
    }

    /*
     * Generic evidence list.
     */
    displayEvidence(report);

    /*
     * Report hash / URL reference.
     */
    displayReportReference(report);

    /*
     * ========================================================
     * CROSS-MODAL FUSION
     * ========================================================
     *
     * Store this successful analysis and automatically
     * attempt fusion if another modality is already available.
     */
    updateFusionAfterAnalysis(report);

    resultsSection?.scrollIntoView({
        behavior: "smooth",
        block: "start"
    });
}


/* ============================================================
   FILE ANALYSIS
   ============================================================ */

analyzeButton?.addEventListener(
    "click",
    async () => {

        if (!selectedFile) {
            return;
        }


        analyzeButton.disabled = true;

        loadingSection?.classList.remove(
            "hidden"
        );

        resultsSection?.classList.add(
            "hidden"
        );


        try {

            const formData =
                new FormData();

            formData.append(
                "file",
                selectedFile
            );


            let endpoint;


            if (analysisMode === "video") {

                endpoint =
                    VIDEO_ENDPOINT;

                if (loadingText) {

                    loadingText.textContent =
                        "Preparing video forensic analysis...";
                }

            } else if (analysisMode === "audio") {

                endpoint =
                    AUDIO_ENDPOINT;

                if (loadingText) {

                    loadingText.textContent =
                        "Preparing audio forensic analysis...";
                }

            } else {

                endpoint =
                    IMAGE_ENDPOINT;

                if (loadingText) {

                    loadingText.textContent =
                        "Preparing image forensic analysis...";
                }
            }


            const response =
                await fetch(
                    endpoint,
                    {
                        method: "POST",
                        body: formData
                    }
                );


            if (!response.ok) {

                const errorText =
                    await response.text();

                throw new Error(
                    `Backend error ${response.status}: ${errorText}`
                );
            }


            if (loadingText) {

                if (analysisMode === "video") {

                    loadingText.textContent =
                        "Running temporal and facial forensic analysis...";

                } else if (analysisMode === "audio") {

                    loadingText.textContent =
                        "Running synthetic-speech classification and audio forensics...";

                } else {

                    loadingText.textContent =
                        "Processing forensic evidence...";
                }
            }


            const data =
                await response.json();


            console.log(
                "DEEPGUARD AI API RESPONSE",
                data
            );


            displayResults(data);

        } catch (error) {

            console.error(
                "DeepGuard AI analysis error:",
                error
            );

            alert(
                "Analysis failed.\n\n" +
                error.message
            );

        } finally {

            loadingSection?.classList.add(
                "hidden"
            );

            analyzeButton.disabled =
                !selectedFile;
        }
    }
);


/* ============================================================
   URL ANALYSIS
   ============================================================ */

analyzeUrlBtn?.addEventListener(
    "click",
    async () => {

        const url =
            urlInput?.value.trim();


        if (!url) {

            alert(
                "Please enter a URL to analyze."
            );

            urlInput?.focus();

            return;
        }


        if (!/^https?:\/\//i.test(url)) {

            alert(
                "Please enter a complete URL beginning with http:// or https://"
            );

            urlInput?.focus();

            return;
        }


        analyzeUrlBtn.disabled = true;


        loadingSection?.classList.remove(
            "hidden"
        );

        resultsSection?.classList.add(
            "hidden"
        );


        if (loadingText) {

            loadingText.textContent =
                "Analyzing URL structure and scam indicators...";
        }


        try {

            const response =
                await fetch(
                    URL_ENDPOINT,
                    {
                        method: "POST",

                        headers: {
                            "Content-Type":
                                "application/json",
                            "Accept":
                                "application/json"
                        },

                        body: JSON.stringify({
                            url: url
                        })
                    }
                );


            if (!response.ok) {

                const errorText =
                    await response.text();

                throw new Error(
                    `URL backend error ${response.status}: ${errorText}`
                );
            }


            if (loadingText) {

                loadingText.textContent =
                    "Evaluating security indicators and explainable risk...";
            }


            const data =
                await response.json();


            console.log(
                "DEEPGUARD AI URL RESPONSE",
                data
            );


            displayResults(data);

        } catch (error) {

            console.error(
                "DeepGuard AI URL analysis error:",
                error
            );

            alert(
                "URL analysis failed.\n\n" +
                error.message
            );

        } finally {

            loadingSection?.classList.add(
                "hidden"
            );

            analyzeUrlBtn.disabled =
                false;
        }
    }
);


/* ============================================================
   ENTER KEY FOR URL
   ============================================================ */

urlInput?.addEventListener(
    "keydown",
    event => {

        if (event.key === "Enter") {

            event.preventDefault();

            analyzeUrlBtn?.click();
        }
    }
);


/* ============================================================
   INITIALIZE
   ============================================================ */

setAnalysisMode("image");
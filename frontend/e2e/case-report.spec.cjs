const { test, expect } = require("@playwright/test");

const CASE_ID = "case-e2e-001";
const REPORT_ID = "DG-FORENSIC-E2E-001";

function caseRecord() {
  return {
    id: CASE_ID,
    case_number: "DG-E2E-001",
    title: "Browser flow verification",
    description: "Playwright-only test record",
    status: "OPEN",
    priority: "MEDIUM",
    owner_id: "analyst-e2e",
    archived_at: null,
    created_at: "2026-10-07T09:00:00Z",
    updated_at: "2026-10-07T09:00:00Z",
    analysis_count: 0,
  };
}

async function installApiMocks(page, { rejectLogin = false, withHistory = false } = {}) {
  const state = {
    cases: [],
    analyses: withHistory ? [{ id: "analysis-e2e-001", analysis_type: "IMAGE", filename: "sample.png" }] : [],
    calls: [],
    reportExports: [],
    caseExports: [],
  };
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    state.calls.push({ method, path: url.pathname, search: url.search });

    const json = async (body, status = 200) => route.fulfill({
      status,
      contentType: "application/json",
      body: JSON.stringify(body),
    });

    if (url.pathname === "/auth/login" && method === "POST") {
      if (rejectLogin) return json({ detail: "Invalid credentials." }, 401);
      return json({
        access_token: "e2e-token",
        token_type: "bearer",
        user_id: "analyst-e2e",
        username: "e2e-analyst",
        email: "e2e@example.test",
        role: "analyst",
      });
    }
    if (url.pathname === "/api/calibration/status" && method === "GET") {
      const unavailable = (reason, next_action) => ({
        status: "NOT_CONFIGURED",
        artifact_compatible: false,
        evaluation_complete: false,
        metrics: null,
        reason,
        next_action,
      });
      return json({
        status: "available",
        modalities: {
          IMAGE: {
            ...unavailable("No image calibration artifact is configured for the active checkpoint.", "Provide separate rights-reviewed manifests."),
            method: "temperature_scaling",
            model_identifier: "DeepGuard ResNet-18 image classifier",
            model_version: "NOT_REPORTED",
            checkpoint_sha256: "a".repeat(64),
          },
          VIDEO: unavailable("Video output is a temporal aggregate without a video-level calibrator.", "Provide held-out labeled videos."),
          AUDIO: unavailable("Audio calibration is not configured.", "Provide speaker-disjoint calibration and evaluation splits."),
          URL: unavailable("URL findings are heuristic indicators.", "Use a validated probabilistic model before reporting probabilities."),
          APK: unavailable("APK findings are static indicators.", "Use a validated probabilistic model before reporting probabilities."),
          TEXT: unavailable("Text findings are heuristic indicators.", "Provide a labeled calibration dataset."),
          PROVENANCE: unavailable("Provenance reports observed metadata.", "Do not convert metadata observations into probabilities."),
          CASE_FUSION: unavailable("No calibrated joint case model is configured.", "Collect independent multimodal case labels."),
        },
        disclaimer: "Calibration does not establish forensic validity.",
      });
    }
    if (url.pathname === "/api/cases" && method === "GET") {
      const cases = url.searchParams.get("include_archived") === "true"
        ? state.cases
        : state.cases.filter((record) => !record.archived_at);
      return json({ status: "success", count: cases.length, cases });
    }
    if (url.pathname === "/api/cases" && method === "POST") {
      const submitted = request.postDataJSON();
      const record = { ...caseRecord(), title: submitted.title, description: submitted.description };
      state.cases = [record];
      return json({ status: "success", case: record }, 201);
    }
    if (url.pathname === `/api/cases/${CASE_ID}` && method === "DELETE") {
      state.cases = state.cases.map((record) => record.id === CASE_ID ? { ...record, archived_at: "2026-10-07T09:02:00Z" } : record);
      return json({ status: "success", case: state.cases[0] });
    }
    if (url.pathname === `/api/cases/${CASE_ID}/restore` && method === "POST") {
      state.cases = state.cases.map((record) => record.id === CASE_ID ? { ...record, archived_at: null } : record);
      return json({ status: "success", case: state.cases[0] });
    }
    if (url.pathname === `/api/cases/${CASE_ID}` && method === "GET") {
      return json({ status: "success", case: state.cases[0] || caseRecord() });
    }
    if (url.pathname === `/api/reports/case/${CASE_ID}` && method === "GET") {
      return json({ status: "success", case_id: CASE_ID, count: state.analyses.length, analyses: state.analyses });
    }
    if (url.pathname === `/api/reports/case/${CASE_ID}` && method === "DELETE") {
      const deleted = state.analyses.length;
      state.analyses = [];
      return json({ status: "success", deleted_analysis_count: deleted, cleared_evidence_output_count: 0 });
    }
    if (url.pathname === `/api/forensics/cases/${CASE_ID}/evidence`) {
      return json({ status: "success", case_id: CASE_ID, evidence: [] });
    }
    if (url.pathname === `/api/forensics/cases/${CASE_ID}/chain`) {
      return json({ status: "success", case_id: CASE_ID, events: [], verification: { valid: true, event_count: 0 } });
    }
    if (url.pathname === `/api/forensics/cases/${CASE_ID}/export.zip` && method === "GET") {
      state.caseExports.push(url.search);
      return route.fulfill({
        status: 200,
        contentType: "application/zip",
        headers: { "Content-Disposition": "attachment; filename=DG-E2E-001-evidence-package.zip" },
        body: Buffer.from("PK\\x03\\x04e2e-case-package"),
      });
    }
    if (url.pathname === `/api/reports/case/${CASE_ID}/forensic` && method === "POST") {
      return json({
        status: "success",
        report: { report_id: REPORT_ID, case_id: CASE_ID, generated_at: "2026-10-07T09:01:00Z" },
        json_url: `/api/reports/${REPORT_ID}/forensic.json`,
        html_url: `/api/reports/${REPORT_ID}/forensic.html`,
        pdf_url: `/api/reports/${REPORT_ID}/forensic.pdf`,
      });
    }
    if (url.pathname === `/api/reports/${REPORT_ID}/forensic.pdf`) {
      state.reportExports.push(url.search);
      return route.fulfill({
        status: 200,
        contentType: "application/pdf",
        headers: { "Content-Disposition": `attachment; filename="${REPORT_ID}-summary.pdf"` },
        body: Buffer.from("%PDF-1.4\n%%EOF\n"),
      });
    }
    return json({ status: "success", analyses: [], evidence: [], events: [] });
  });
  return state;
}

test("analyst can create a case and download its summary report", async ({ page }) => {
  const api = await installApiMocks(page);
  await page.goto("/");
  await page.locator("#loginUsername").fill("e2e-analyst");
  await page.locator("#loginPassword").fill("e2e-password");
  await page.getByRole("button", { name: /secure login/i }).click();

  await page.locator("#chatDeskButton").click();
  await page.locator("#casesTabButton").click();
  await expect(page.getByRole("heading", { name: "All cases" })).toBeVisible();
  await page.locator("#newCaseButton").click();
  await page.locator("#caseFormTitle").fill("Browser flow verification");
  await page.getByRole("button", { name: "Create case", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Investigation case list" }).getByText(
      "DG-E2E-001 · Browser flow verification",
      { exact: true },
    ),
  ).toBeVisible();

  await page.locator("#reportsTabButton").click();
  await expect(page.getByRole("heading", { name: "Generate forensic report" })).toBeVisible();
  await page.getByRole("button", { name: "Generate report snapshot" }).click();
  await expect(page.getByText(REPORT_ID)).toBeVisible();

  let packageDownloadReady = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download case evidence package" }).click();
  expect((await packageDownloadReady).suggestedFilename()).toBe("DG-E2E-001-evidence-package.zip");
  expect(api.caseExports.at(-1)).toBe("");
  await page.locator("#includeOriginalEvidenceInBundle").check();
  packageDownloadReady = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download case evidence package" }).click();
  expect((await packageDownloadReady).suggestedFilename()).toBe("DG-E2E-001-evidence-package.zip");
  expect(api.caseExports.at(-1)).toBe("?include_originals=true");

  const downloadReady = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download review PDF" }).click();
  const download = await downloadReady;
  expect(download.suggestedFilename()).toBe(`${REPORT_ID}-summary.pdf`);
  expect(api.reportExports).toContain("?view=summary");
  expect(api.calls.some((call) => call.method === "POST" && call.path === `/api/reports/case/${CASE_ID}/forensic`)).toBe(true);
});

test("invalid credentials stay on the sign-in screen with a clear message", async ({ page }) => {
  await installApiMocks(page, { rejectLogin: true });
  await page.goto("/");
  await page.locator("#loginUsername").fill("e2e-analyst");
  await page.locator("#loginPassword").fill("wrong-password");
  await page.getByRole("button", { name: /secure login/i }).click();
  await expect(page.getByRole("alert")).toContainText("Username or password is incorrect.");
  await expect(page.locator("#loginView")).toBeVisible();
});

test("analysis workspace shows truthful modality-specific calibration status", async ({ page }) => {
  const api = await installApiMocks(page);
  await page.goto("/");
  await page.locator("#loginUsername").fill("e2e-analyst");
  await page.locator("#loginPassword").fill("e2e-password");
  await page.getByRole("button", { name: /secure login/i }).click();
  await page.locator("#chatDeskButton").click();
  await page.locator("#analysisTabButton").click();

  const panel = page.locator("#calibrationStatusMount");
  await expect(panel.getByRole("heading", { name: "Probability reliability by modality" })).toBeVisible();
  await expect(panel.getByText("Image classifier", { exact: true })).toBeVisible();
  await expect(panel.getByText("NOT_CONFIGURED", { exact: true }).first()).toBeVisible();
  await expect(panel).toContainText("No image calibration artifact is configured for the active checkpoint.");
  await expect(panel).toContainText("Video output is a temporal aggregate without a video-level calibrator.");
  expect(api.calls.some((call) => call.method === "GET" && call.path === "/api/calibration/status")).toBe(true);
});

test("case owner can archive and restore a case from the archived register", async ({ page }) => {
  const api = await installApiMocks(page);
  page.on("dialog", (dialog) => dialog.accept());
  await page.goto("/");
  await page.locator("#loginUsername").fill("e2e-analyst");
  await page.locator("#loginPassword").fill("e2e-password");
  await page.getByRole("button", { name: /secure login/i }).click();

  await page.locator("#chatDeskButton").click();
  await page.locator("#casesTabButton").click();
  await page.locator("#newCaseButton").click();
  await page.locator("#caseFormTitle").fill("Browser flow verification");
  await page.getByRole("button", { name: "Create case", exact: true }).click();
  const caseTable = page.locator("#caseTableBody");
  await expect(caseTable.getByRole("button", { name: "Archive" })).toBeVisible();
  await caseTable.getByRole("button", { name: "Archive" }).click();
  await expect(caseTable).toBeEmpty();

  await page.locator("#showArchivedCases").check();
  await expect(caseTable.getByText("ARCHIVED")).toBeVisible();
  await caseTable.getByRole("button", { name: "Restore" }).click();
  await expect(caseTable.getByRole("button", { name: "Archive" })).toBeVisible();
  expect(api.calls.some((call) => call.method === "DELETE" && call.path === `/api/cases/${CASE_ID}`)).toBe(true);
  expect(api.calls.some((call) => call.method === "POST" && call.path === `/api/cases/${CASE_ID}/restore`)).toBe(true);
});

test("case owner can clear live history and still generate a report snapshot", async ({ page }) => {
  const api = await installApiMocks(page, { withHistory: true });
  page.on("dialog", (dialog) => dialog.accept());
  await page.goto("/");
  await page.locator("#loginUsername").fill("e2e-analyst");
  await page.locator("#loginPassword").fill("e2e-password");
  await page.getByRole("button", { name: /secure login/i }).click();

  await page.locator("#chatDeskButton").click();
  await page.locator("#casesTabButton").click();
  await page.locator("#newCaseButton").click();
  await page.locator("#caseFormTitle").fill("Browser flow verification");
  await page.getByRole("button", { name: "Create case", exact: true }).click();
  await page.locator("#reportsTabButton").click();
  await expect(page.locator("#clearCaseHistoryButton")).toBeEnabled();
  await page.locator("#clearCaseHistoryButton").click();
  await expect(page.locator("#reportsMount")).toContainText("No saved analysis records");
  expect(api.calls.some((call) => call.method === "DELETE" && call.path === `/api/reports/case/${CASE_ID}`)).toBe(true);
  expect(api.analyses).toHaveLength(0);
  await page.getByRole("button", { name: "Generate report snapshot" }).click();
  await expect(page.getByText(REPORT_ID)).toBeVisible();
  expect(api.calls.some((call) => call.method === "POST" && call.path === `/api/reports/case/${CASE_ID}/forensic`)).toBe(true);
});

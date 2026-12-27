const { test, expect } = require("@playwright/test");

test("AI Automation command center and Explainability lab render live demo results", async ({ page }) => {
  const demoJob = {
    job_id: "auto-e2e-001",
    owner_id: "analyst-e2e",
    case_id: "case-auto-001",
    trigger_source: "demo_seed",
    status: "COMPLETED",
    current_stage: "Autonomous triage completed",
    progress_pct: 100,
    stages: [
      { stage: "INTAKE_AND_MODALITY_CLASSIFICATION", status: "COMPLETED", detail: "Classified 1 binary artifact(s), 1 text block(s), 1 URL(s)." },
      { stage: "THREAT_INTELLIGENCE_AND_URL_SUBTRIAGE", status: "COMPLETED", detail: "Threat tier: HIGH (1 URL(s) inspected)." },
    ],
    ioc_graph: {
      nodes: [
        { id: "case:case-auto-001", label: "DG-AUTO-1", kind: "CASE", severity: "INFO" },
        { id: "url:paypa1", label: "https://paypa1-verify-secure.xyz/login", kind: "URL", severity: "HIGH" },
        { id: "brand:paypal", label: "Impersonated: PAYPAL", kind: "SPOOFED_BRAND", severity: "CRITICAL" },
      ],
      edges: [
        { source: "case:case-auto-001", target: "url:paypa1", relation: "EXTRACTED_IOC" },
        { source: "url:paypa1", target: "brand:paypal", relation: "IMPERSONATES_BRAND" },
      ],
      summary: { node_count: 3, edge_count: 2, qr_count: 1, cross_case_match_count: 0, mitre_count: 2 },
      threat_intelligence: {
        threat_tier: "HIGH",
        heuristic_threat_score: 75,
        spoofed_brands: ["paypal"],
        mitre_attack_techniques: ["T1566.002", "T1656"],
      },
      modality_runs: [
        { modality: "IMAGE", evidence_id: "DG-EV-DEMO01", filename: "synthetic_quishing_notice.png", prediction: "FAKE", risk_level: "NOT_CALIBRATED", raw_fake_probability: 0.78 },
      ],
    },
    playbook: {
      priority_band: "HIGH_PRIORITY_TRIAGE",
      automated_verdict: "INCONCLUSIVE_PENDING_ANALYST_REVIEW",
      actions: [
        { step: 1, action: "Evidence Preservation & Custody Checkpoint", status: "AUTOMATED_COMPLETE", detail: "Preserved 1 evidence item(s) with SHA-256 digests." },
        { step: 2, action: "Domain & Brand Impersonation Takedown Prep", status: "RECOMMENDED_CONTAINMENT", detail: "Detected lookalike brand targeting (paypal)." },
      ],
      scientific_guardrail: "Uncalibrated ML scores remain decision aids.",
    },
    brief_markdown: "## Autonomous Triage Brief — DG-AUTO-1\n- Priority Band: HIGH_PRIORITY_TRIAGE",
    created_at: "2026-12-12T10:00:00Z",
  };

  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const method = req.method();
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

    if (url.pathname === "/auth/login" && method === "POST") {
      return json({ access_token: "e2e-token", user_id: "analyst-e2e", username: "e2e-analyst", role: "analyst" });
    }
    if (url.pathname === "/api/cases" && method === "GET") {
      return json({ status: "success", count: 1, cases: [{ id: "case-auto-001", case_number: "DG-AUTO-1", title: "Live Demo", status: "OPEN", priority: "HIGH", owner_id: "analyst-e2e", created_at: "2026-12-12T10:00:00Z", updated_at: "2026-12-12T10:00:00Z", analysis_count: 1 }] });
    }
    if (url.pathname === "/api/chat/conversations" && method === "GET") return json({ conversations: [], count: 0 });
    if (url.pathname === "/api/chat/diagnostics" && method === "GET") return json({ provider: "ollama", model: "llama3.2:3b", configured: true, external_provider: false });
    if (url.pathname === "/api/chat/voice/status" && method === "GET") return json({ provider: "local-only", voice_ready: false });
    if (url.pathname === "/api/automation/jobs" && method === "GET") {
      return json({ status: "success", count: 1, telemetry: { total_jobs: 1, high_priority_jobs: 1, total_qrs_decoded: 1, total_cross_case_phash_matches: 0 }, jobs: [demoJob] });
    }
    if (url.pathname === "/api/automation/demo/seed" && method === "POST") {
      return json({ status: "success", job: demoJob }, 201);
    }
    if (url.pathname === "/api/automation/lab/benchmark" && method === "GET") {
      return json({
        status: "success",
        scientific_stance: "DeepGuard AI reports recorded prototype evaluation metrics verbatim without inflation.",
        image_model: {
          architecture: "ResNet18",
          splits: { train: 140, validation: 30, test: 30 },
          test_results: { accuracy: 0.5667, precision_fake: 0.6, recall_fake: 0.4, roc_auc: 0.4533, confusion_matrix: [[11, 4], [9, 6]] },
          calibration: { status: "NOT_CONFIGURED" },
          limitations: ["Small 30-image test split."],
        },
        audio_model: {
          architecture: "RandomForestClassifier",
          feature_dimension: 90,
          splits: { train: 160, validation: 20, test: 20 },
          validation_accuracy: 0.65,
          test_accuracy: 0.85,
          confusion_matrix: [[9, 1], [2, 8]],
          limitations: ["Small dataset limits generalization."],
        },
        forensic_layers: [{ name: "Grad-CAM Saliency", modality: "IMAGE", purpose: "Visualizes spatial CNN activations." }],
      });
    }
    return json({ status: "success", analyses: [], evidence: [], events: [] });
  });

  await page.goto("/");
  await page.locator("#loginUsername").fill("e2e-analyst");
  await page.locator("#loginPassword").fill("e2e-password");
  await page.getByRole("button", { name: /secure login/i }).click();

  await page.locator("#chatDeskButton").click();
  await page.locator("#automationTabButton").click();
  await expect(page.locator("#automationPanel")).toBeVisible();
  await page.locator("#autoDemoButton").click();
  await expect(page.locator("#autoJobDetail")).toContainText("HIGH_PRIORITY_TRIAGE");
  await expect(page.locator(".auto-graph-svg")).toBeVisible();
  await expect(page.locator("#autoJobDetail")).toContainText("Domain & Brand Impersonation Takedown Prep");

  await page.locator("#labTabButton").click();
  await expect(page.locator("#labPanel")).toBeVisible();
  await expect(page.locator("#labMount")).toContainText("ResNet18");
  await expect(page.locator("#labMount")).toContainText("RandomForestClassifier");
});

const { test, expect } = require("@playwright/test");

test("extension workspace link opens LiveShield and canceled sharing creates no session", async ({ page }) => {
  const calls = [];
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: {
        getDisplayMedia: async () => {
          const error = new Error("The user canceled the chooser.");
          error.name = "NotAllowedError";
          throw error;
        },
        enumerateDevices: async () => [],
      },
    });
  });
  await page.route("http://127.0.0.1:8000/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    calls.push({ method: request.method(), path: url.pathname });
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (url.pathname === "/auth/login" && request.method() === "POST") {
      return json({ access_token: "liveshield-e2e-token", user_id: "analyst-live", username: "live-examiner", role: "analyst" });
    }
    if (url.pathname === "/api/cases" && request.method() === "GET") return json({ cases: [], count: 0 });
    return json({ status: "success", sessions: [], events: [] });
  });

  await page.goto("/?panel=liveShieldPanel");
  await page.locator("#loginUsername").fill("live-examiner");
  await page.locator("#loginPassword").fill("live-password");
  await page.getByRole("button", { name: /secure login/i }).click();

  await expect(page.locator("#liveShieldPanel")).toBeVisible();
  await expect(page.locator("#liveShieldSyncStatus")).toContainText("Unavailable");
  await page.locator("#liveShieldAuthorize").check();
  await page.locator("#liveShieldDisclosure").check();
  await page.locator("#liveShieldStart").click();
  await expect(page.locator("#liveShieldMessage")).toContainText("cancelled or denied");
  expect(calls.some((call) => call.path === "/api/liveshield/session/start")).toBe(false);
});

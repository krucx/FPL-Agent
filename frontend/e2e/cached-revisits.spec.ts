import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

// #179: a screen seen before renders from the client cache in under 100 ms, even while the
// server is slow, and says it is updating. The app's own page-timing beacon measures it.
const REVISIT_BUDGET_MS = 100;
const SLOW_MS = 1500;
// Screenshots stay local; set FPL_UPDATING_SCREENSHOTS to a directory outside the repo.
const SHOTS = process.env.FPL_UPDATING_SCREENSHOTS;

type Timing = { page: string; navigation: "first" | "revisit"; duration_ms: number };

async function recordTimings(page: Page) {
  const timings: Timing[] = [];
  await page.route("**/api/telemetry/page-timing", async (route) => {
    timings.push(route.request().postDataJSON() as Timing);
    await route.fulfill({ status: 204 });
  });
  return timings;
}

// From now on every read is slow, so only the cache can render quickly.
async function slowReads(page: Page) {
  await page.route("**/api/**", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    await new Promise((resolve) => setTimeout(resolve, SLOW_MS));
    await route.fallback();
  });
}

async function revisit(timings: Timing[], name: string) {
  await expect.poll(() => timings.find((timing) => timing.page === name && timing.navigation === "revisit")).toBeTruthy();
  const timing = timings.find((item) => item.page === name && item.navigation === "revisit")!;
  test.info().annotations.push({ type: "revisit-ms", description: `${name} ${timing.duration_ms.toFixed(1)}` });
  expect(timing.duration_ms, name).toBeLessThan(REVISIT_BUDGET_MS);
}

// Settings tabs share one page, so going through the Workflow mounts it again.
async function reenterSettings(page: Page) {
  // Let the previous slow refresh end first, so the marker seen next belongs to this visit.
  await expect(page.getByRole("status").filter({ hasText: "Updating…" })).toHaveCount(0, { timeout: SLOW_MS * 4 });
  await page.getByRole("link", { name: "Workflow", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "Gameweek stages" })).toBeVisible();
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Strategy and presets" })).toBeVisible();
}

test("a Settings revisit renders from the cache while the server is slow, then shows Updating", async ({ page }) => {
  const timings = await recordTimings(page);
  await page.goto("/settings/strategy");
  await expect(page.getByRole("heading", { name: "Strategy and presets" })).toBeVisible();
  await page.getByRole("link", { name: "Workflow", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "Gameweek stages" })).toBeVisible();

  await slowReads(page);
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Strategy and presets" })).toBeVisible();
  await revisit(timings, "settings.strategy");
  const marker = page.getByRole("status").filter({ hasText: "Updating…" });
  await expect(marker).toBeVisible();

  if (SHOTS) mkdirSync(SHOTS, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
      // Re-enter Settings so a slow refresh, and its marker, are on screen for the capture.
      await reenterSettings(page);
      await expect(marker).toBeVisible();
      await expectNoSeriousA11yIssues(page);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `horizontal overflow at ${width} px (${theme})`).toBeLessThanOrEqual(0);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/updating-${theme}-${width}.png`, animations: "disabled" });
    }
  }
  // The owner scrolls while the refresh runs; the newer data swaps in without moving the page.
  await reenterSettings(page);
  await expect(marker).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 400));
  const scrolled = await page.evaluate(() => window.scrollY);
  expect(scrolled).toBeGreaterThan(0);
  await expect(marker).toHaveCount(0, { timeout: SLOW_MS * 4 });
  expect(await page.evaluate(() => window.scrollY)).toBe(scrolled);
});

test("back from Apply to Approval is instant", async ({ page }) => {
  const timings = await recordTimings(page);
  await page.goto("/?stage=data");
  const stages = page.getByRole("navigation", { name: "Gameweek stages" });
  const start = page.getByRole("button", { name: "Start now" });
  if (await start.isVisible()) {
    const started = page.waitForResponse((response) => response.url().endsWith("/api/runs") && response.request().method() === "POST");
    await start.click();
    await started;
  }
  const strategy = page.getByRole("button", { name: "Continue with this Strategy" });
  await page.getByRole("link", { name: /^Strategy/ }).first().click();
  if (await strategy.isVisible().catch(() => false)) await strategy.click();
  await stages.getByRole("link", { name: /^Plan/ }).click();
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeEnabled({ timeout: 30_000 });
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("button", { name: "Confirm approval" }).click();
  await expect(page.getByRole("region", { name: "Apply", exact: true })).toBeVisible();

  await slowReads(page);
  await stages.getByRole("link", { name: /^Approval/ }).click();
  await expect(page.getByRole("region", { name: "Approval stage" })).toBeVisible();
  await revisit(timings, "workflow.approval");
});

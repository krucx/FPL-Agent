import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const plan = {
  run_id: "run-14",
  gameweek: 14,
  stage: "Plan",
  status: "running",
  detail: "Finding the best legal team changes.",
  attempt: 1,
  completed_tasks: ["Fetched FPL data and team", "Prepared Strategy rules", "Prepared Shortlist"],
  percent: null as number | null,
  estimate: null as { elapsed_s: number; duration_s: number; next_percent: number } | null,
};

test("tracks the running stage across navigation, reconnect and a retry", async ({ page }) => {
  let progress = { ...plan, percent: 65, estimate: { elapsed_s: 0, duration_s: 4, next_percent: 90 } };
  let connected = true;
  await page.route("**/api/workflow/progress", (route) => connected
    ? route.fulfill({ json: [progress] })
    : route.abort("internetdisconnected"));

  await page.goto("/?stage=strategy");
  const panel = page.getByRole("region", { name: "Workflow progress" });
  const bar = panel.getByRole("progressbar", { name: "Plan progress" });
  await expect(panel.getByRole("heading", { name: "Plan · Running" })).toBeVisible();
  await expect.poll(async () => Number(await bar.getAttribute("aria-valuenow"))).toBeGreaterThan(65);
  progress = { ...progress, estimate: { elapsed_s: 90, duration_s: 4, next_percent: 100 } };
  await expect(bar).toHaveAttribute("aria-valuenow", "99");
  const map = page.getByRole("navigation", { name: "Gameweek stages" });
  await map.getByRole("link", { name: /^Data/ }).click();
  await expect(page.getByRole("region", { name: "Data stage" })).toBeVisible();
  await expect(panel.getByRole("heading", { name: "Plan · Running" })).toBeVisible();
  await page.reload();
  await expect(panel.getByText("Latest completed · Prepared Shortlist")).toBeVisible();

  connected = false;
  await expect(panel.getByText("Reconnecting to progress…")).toBeVisible();
  connected = true;
  progress = { ...progress, status: "failed", detail: "Optimisation stopped." };
  await expect(panel.getByRole("heading", { name: "Plan · Failed" })).toBeVisible();
  await expect(panel.getByText("100%")).toHaveCount(0);
  progress = {
    ...progress, status: "running", attempt: 2, percent: 20,
    estimate: { elapsed_s: 0, duration_s: 10, next_percent: 40 },
    completed_tasks: ["Fetched FPL data and team"],
  };
  await expect(panel.getByRole("heading", { name: "Plan · Retrying (attempt 2)" })).toBeVisible();
  expect(Number(await bar.getAttribute("aria-valuenow"))).toBeLessThan(65);
  await expect(panel.getByText("Prepared Shortlist", { exact: false })).toHaveCount(0);

  progress = { ...progress, stage: "Swipes", status: "waiting" };
  await expect(panel.getByRole("heading", { name: "Swipes · Waiting for input" })).toBeVisible();
  progress = { ...progress, stage: "Plan", status: "succeeded", percent: 100 };
  await expect(panel.getByRole("heading", { name: "Plan · Succeeded" })).toBeVisible();
  await expect(bar).toHaveAttribute("aria-valuenow", "100");
});

test("Retrospective work stays visible on another Gameweek's stage after reload", async ({ page }) => {
  await page.route("**/api/workflow/progress", (route) => route.fulfill({ json: [{
    ...plan, run_id: "retro-12", gameweek: 12, stage: "Retrospective",
    detail: "Comparing the Plan with what happened.", completed_tasks: ["Fetched final results"],
  }] }));
  await page.goto("/?stage=strategy");
  await expect(page.getByRole("region", { name: "Strategy stage" })).toBeVisible();
  const panel = page.getByRole("region", { name: "Workflow progress" });
  await expect(panel.getByRole("heading", { name: "Retrospective · Running" })).toBeVisible();
  await expect(panel.getByText("GW 12")).toBeVisible();
  await page.reload();
  await expect(panel.getByText("Latest completed · Fetched final results")).toBeVisible();
});

test("indeterminate progress is readable by keyboard and fits both themes at phone and desktop widths", async ({ page }) => {
  await page.route("**/api/workflow/progress", (route) => route.fulfill({ json: [plan] }));
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: {
    run_id: plan.run_id, gameweek: plan.gameweek, status: "running", stage: "plan", approved: false,
    stages: { data: "done", strategy: "done", swipes: "done", plan: "running" },
    started_at: "2026-12-04T12:00:00Z", plan: null, rules: null, explanation: null,
    notices: [], lessons_applied: [], failure: null, llm_calls: 0, finished_at: null, elapsed_s: null,
  } }));
  const shots = process.env.FPL_PROGRESS_SCREENSHOTS;
  if (shots) mkdirSync(shots, { recursive: true });
  const scans: Record<string, { serious: number; critical: number }> = {};
  await page.goto("/?stage=data");
  const panel = page.getByRole("region", { name: "Workflow progress" });
  await expect(panel.getByRole("progressbar", { name: "Plan progress" })).toBeVisible();
  await expect(panel.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
  await expect(panel.getByText(/\d+%/)).toHaveCount(0);

  const map = page.getByRole("navigation", { name: "Gameweek stages" });
  await expect(map.getByRole("link", { name: "Plan Current" })).toBeVisible();
  await map.getByRole("link").last().focus();
  await page.keyboard.press("Tab");
  await expect(panel.getByText("3 completed tasks")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(panel.getByRole("listitem").filter({ hasText: "Prepared Strategy rules" })).toBeVisible();
  await page.keyboard.press("Enter");

  for (const theme of ["light", "dark"]) {
    await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      const mapBox = await map.boundingBox();
      const panelBox = await panel.boundingBox();
      expect(panelBox!.y).toBeGreaterThanOrEqual(mapBox!.y + mapBox!.height);
      expect(panelBox!.x + panelBox!.width).toBeLessThanOrEqual(width);
      const { violations } = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      scans[`${theme}-${width}`] = {
        serious: violations.filter((violation) => violation.impact === "serious").length,
        critical: violations.filter((violation) => violation.impact === "critical").length,
      };
      expect(scans[`${theme}-${width}`]).toEqual({ serious: 0, critical: 0 });
      if (shots) await page.screenshot({ path: join(shots, `${theme}-${width}.png`), fullPage: true, animations: "disabled" });
    }
  }
  if (shots) writeFileSync(join(shots, "axe-results.json"), JSON.stringify(scans, null, 2));
});

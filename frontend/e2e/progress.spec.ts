import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("Run progress is stage-based, accessible and responsive", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-82", { recursive: true });
  let completeRun = false;
  await page.route("**/api/preferences/options", (route) => route.fulfill({ json: { gameweek: 14, positions: [] } }));
  await page.route("**/api/players", (route) => route.fulfill({ json: { players: [] } }));
  await page.route("**/api/images/warmup", (route) => route.fulfill({ json: { stage: "image warm-up", context: "Preparing images.", percent: 0, state: "idle" } }));
  let started = false;
  await page.route("**/api/runs", async (route) => {
    if (route.request().method() === "POST") { started = true; return route.fulfill({ status: 202, json: { run_id: "progress-run" } }); }
    return route.continue();
  });
  const progressRun = async (route: import("@playwright/test").Route) => {
    const running = !completeRun;
    return route.fulfill({ json: {
      run_id: "progress-run", status: running ? "running" : "done", started_at: new Date().toISOString(),
      gameweek: 14, plan: running ? null : {}, rules: null, explanation: null, notices: [], lessons_applied: [],
      failure: null, llm_calls: 0, finished_at: running ? null : new Date().toISOString(), elapsed_s: null,
      progress: running ? { stage: "project", context: "Working out expected points across your horizon.", percent: 20, state: "running" } : { stage: "grounding check", context: "Checking every claim against the Snapshot.", percent: 100, state: "complete" },
    } });
  };
  await page.route("**/api/runs/progress-run", progressRun);
  await page.route("**/api/runs/latest", (route) => started ? progressRun(route) : route.fulfill({ status: 404, json: { detail: "no Run yet" } }));
  await page.route("**/api/workflow/progress", (route) => route.fulfill({ json: started ? [{
    run_id: "progress-run", stage: "Data", gameweek: 14, attempt: 1,
    status: completeRun ? "succeeded" : "running",
    detail: completeRun ? "Plan ready for review." : "Getting the latest FPL data and your team.",
    percent: completeRun ? 100 : null, estimate: null, completed_tasks: [],
  }] : [] }));

  await page.goto("/run");
  await page.getByRole("button", { name: "Start now" }).click();
  const status = page.getByRole("region", { name: "Workflow progress" });
  await expect(status.getByRole("progressbar", { name: "Data progress" })).toBeVisible();
  await expect(status.getByRole("heading", { name: "Data · Running" })).toBeVisible();
  await expect(status.getByText("Getting the latest FPL data and your team.")).toBeVisible();

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.locator("html").evaluate((element, value) => element.setAttribute("data-theme", value), theme);
      await expectNoSeriousA11yIssues(page);
      const dimensions = await page.evaluate(() => ({ viewport: document.documentElement.clientWidth, content: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
      expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport);
      await page.screenshot({ path: `../docs/screenshots/ui/round3-82/run-${theme}-${width}.png`, fullPage: true });
    }
  }
  await page.setViewportSize({ width: 768, height: 900 });
  const tablet = await page.evaluate(() => ({ viewport: document.documentElement.clientWidth, content: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
  expect(tablet.content).toBeLessThanOrEqual(tablet.viewport);
  completeRun = true;
  await expect(page.getByRole("region", { name: "Plan stage" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Plan Waiting for you" })).toHaveAttribute("aria-current", "step");
});

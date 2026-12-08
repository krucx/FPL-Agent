import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screens refresh quietly in the background (#179); a read still routed when a test ends is dropped.
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); });

// #118 worked example: Gameweek 14's Deadline passes and the app plans Gameweek 15.
// The server keeps its fixed pre-Deadline clock; these routes give the review the answers it
// sends after the Deadline, so the real page renders each state.
const SHOTS = "../docs/screenshots/ui/round3-118";
const runFor = (gameweek: number, status: string) => ({
  run_id: `run-${gameweek}`, status, started_at: "2026-12-05T11:40:00Z", gameweek,
  plan: { transfers: [] }, rules: null, explanation: null, notices: [], lessons_applied: [],
  failure: null, llm_calls: 1, finished_at: null, elapsed_s: null, approved: false,
  progress: status === "running"
    ? { stage: "fetch data", context: "FPL has not opened Gameweek 15 yet, retrying.", percent: 0, state: "running" }
    : { stage: "grounding check", context: "Checking every claim against the Snapshot.", percent: 100, state: "complete" },
});

async function eachLayout(page: Page, name: string, check: () => Promise<void>) {
  mkdirSync(SHOTS, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await check();
      const { client, scroll } = await page.evaluate(() => ({
        client: document.documentElement.clientWidth,
        scroll: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth),
      }));
      expect(scroll).toBeLessThanOrEqual(client);
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `${SHOTS}/${name}-${theme}-${width}.png` });
    }
  }
}

test("during the live Gameweek the Plan is for the next one and the locked one is labelled", async ({ page }) => {
  await page.route("**/api/review", async (route) => {
    const real = await (await route.fetch()).json();
    await route.fulfill({ json: { ...real, gameweek: 15, deadline: "2026-12-12T13:30:00Z", gameweek_in_play: 14, plan: { ...real.plan, gameweek: 15 } } });
  });
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: runFor(15, "done") }));
  await page.route("**/api/preferences/options", async (route) => {
    const real = await (await route.fetch()).json();
    await route.fulfill({ json: { ...real, gameweek: 15 } });
  });
  await page.goto("/?stage=plan");
  await eachLayout(page, "live", async () => {
    await expect(page.getByRole("heading", { name: "Gameweek 15" })).toBeVisible();
    await expect(page.getByText("Gameweek 14 is in play and locked. This Plan is for Gameweek 15.")).toBeVisible();
    await expect(page.getByText(/Projections use the statistics FPL has published so far/)).toBeVisible();
    await expect(page.getByRole("button", { name: /^Approve$/ })).toBeEnabled();
    const lock = await page.locator(".gw-lock-note").boundingBox();
    const status = await page.locator(".run-status").boundingBox();
    expect(lock && status && (lock.y + lock.height <= status.y || status.y + status.height <= lock.y || lock.x + lock.width <= status.x || status.x + status.width <= lock.x)).toBeTruthy();
  });
});

test("while FPL has not opened the next Gameweek the page retries instead of failing", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ status: 503, json: { detail: { code: "gameweek_not_open", gameweek: 15, message: "FPL has not opened Gameweek 15 yet, retrying." } } }));
  await page.goto("/?stage=plan");
  await eachLayout(page, "lagging", async () => {
    await expect(page.getByRole("status").filter({ hasText: "FPL has not opened Gameweek 15 yet, retrying." })).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
  });
});

test("an expired Snapshot refreshes itself with a progress bar", async ({ page }) => {
  let started = 0;
  await page.route("**/api/schedule", (route) => route.fulfill({ json: { checked_gameweek: 15, missed_gameweek: null } }));
  await page.route("**/api/review", (route) => route.fulfill({ status: 409, json: { detail: { code: "snapshot_expired", gameweek_in_play: 14, gameweek: 15, message: "Gameweek 14 is in play and locked. Getting FPL data for Gameweek 15." } } }));
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: runFor(14, "done") }));
  await page.route("**/api/runs", (route) => { started += 1; return route.fulfill({ status: 202, json: { run_id: "run-15" } }); });
  await page.route("**/api/runs/run-15", (route) => route.fulfill({ json: runFor(15, "running") }));
  await page.route("**/api/workflow/progress", (route) => route.fulfill({ json: started ? [{
    run_id: "run-15", gameweek: 15, stage: "Data", status: "running", attempt: 1,
    detail: "FPL has not opened Gameweek 15 yet, retrying.", completed_tasks: [], percent: null, estimate: null,
  }] : [] }));
  await page.goto("/?stage=plan");
  await expect.poll(() => started).toBe(1);
  await eachLayout(page, "refresh", async () => {
    await expect(page.getByText("Gameweek 14 is in play and locked. Getting FPL data for Gameweek 15.")).toBeVisible();
    await expect(page.getByRole("progressbar")).toBeVisible();
    await expect(page.getByRole("region", { name: "Workflow progress" }).getByText("FPL has not opened Gameweek 15 yet, retrying.")).toBeVisible();
  });
  expect(started).toBe(1);
});

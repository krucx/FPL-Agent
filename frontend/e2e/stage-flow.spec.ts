import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screenshots are for the owner's review only: set FPL_SCREENSHOT_DIR to a folder outside the repo
// or under the ignored docs/screenshots/.
const SHOTS = process.env.FPL_SCREENSHOT_DIR;
const card = (player_id: number, name: string) => ({ player_id, name, team: "ARS", position: 3, price: 7.2, form: 5.1, xgi: 3.2, availability: "Available", reason: "form 5.1; available status.", category: "transfer", fixtures: [{ opponent: "CHE", difficulty: 3, home: true }] });
const passed = { data: "done", strategy: "done", swipes: "done" };
const run = (patch: Record<string, unknown>) => ({
  run_id: "flow-e2e", status: "running", started_at: "2026-12-04T11:58:00Z", gameweek: 14, approved: false, plan: null, rules: null,
  explanation: null, notices: [], lessons_applied: [], failure: null, shortlist: [card(201, "Target")], swipes: [], llm_calls: 1,
  finished_at: null, elapsed_s: null, sources: [], strategy_override: null, ...patch,
});
const progress = (stage: string, status: string, detail: string) => ({
  run_id: "flow-e2e", gameweek: 14, stage, status, detail, completed_tasks: ["Fetched FPL data and team", "Prepared Shortlist"],
  attempt: 1, percent: null, estimate: null,
});
const states = {
  "plan-running": {
    run: run({ stage: "plan", stages: { ...passed, plan: "running" } }),
    progress: [progress("Plan", "running", "Finding the best legal team changes.")],
  },
  "swipes-paused": {
    run: run({ status: "paused", stage: "swipes", stages: { data: "done", strategy: "done", swipes: "waiting", plan: "pending" } }),
    progress: [],
  },
  finished: {
    run: run({ status: "done", stage: "plan", stages: { ...passed, plan: "done" }, approved: true, apply_outcome: { plan_id: "p", phase: "verified", status: "matched" } }),
    progress: [],
  },
};

async function show(page: Page, state: keyof typeof states) {
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: states[state].run }));
  await page.route("**/api/workflow/progress", (route) => route.fulfill({ json: states[state].progress }));
  await page.goto("/");
}

const map = (page: Page) => page.getByRole("navigation", { name: "Gameweek stages" });

async function boxes(page: Page) {
  return map(page).getByRole("link").evaluateAll((links) => links.map((link) => link.getBoundingClientRect().toJSON() as DOMRect));
}

async function checkLayouts(page: Page, name: string) {
  if (SHOTS) mkdirSync(SHOTS, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const { client, scroll } = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) }));
      expect(scroll).toBeLessThanOrEqual(client);
      const [first, second] = await boxes(page);
      // Across on desktop, down on phones.
      if (width === 1280) expect(second.left).toBeGreaterThanOrEqual(first.right - 1);
      else expect(second.top).toBeGreaterThanOrEqual(first.bottom - 1);
      await expectNoSeriousA11yIssues(page);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}-${theme}-${width}.png`, fullPage: true });
    }
  }
}

test("the Plan is current, in progress, as soon as the Swipes are done", async ({ page }) => {
  await show(page, "plan-running");
  await expect(map(page).getByRole("link", { name: "Swipes Done" })).toBeVisible();
  await expect(map(page).getByRole("link", { name: "Plan In progress" })).toHaveAttribute("aria-current", "step");
  await expect(page.getByRole("region", { name: "Plan stage" }).getByText("Preparing the Plan…")).toBeVisible();
  await checkLayouts(page, "flow-plan-running");
});

test("a Run paused at Swipes waits for the owner there, and reached stages open by keyboard", async ({ page }) => {
  await show(page, "swipes-paused");
  const swipes = map(page).getByRole("link", { name: "Swipes Waiting for you" });
  await expect(swipes).toHaveAttribute("aria-current", "step");
  await expect(map(page).getByRole("link", { name: "Plan Upcoming" })).toBeVisible();
  await checkLayouts(page, "flow-swipes-paused");

  await swipes.focus();
  await page.keyboard.press("Shift+Tab");
  await expect(map(page).getByRole("link", { name: "Strategy Done" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("region", { name: "Strategy stage" })).toBeVisible();
  await expect(map(page).getByRole("link", { name: "Strategy Done" })).toHaveAttribute("aria-current", "page");
});

test("a finished Gameweek shows every stage done and waits for the results", async ({ page }) => {
  await show(page, "finished");
  for (const name of ["Data", "Strategy", "Swipes", "Plan", "Approval", "Apply"]) {
    await expect(map(page).getByRole("link", { name: `${name} Done` })).toBeVisible();
  }
  await expect(map(page).getByRole("link", { name: "Retrospective Waiting for results" })).toHaveAttribute("aria-current", "step");
  await checkLayouts(page, "flow-finished");
});

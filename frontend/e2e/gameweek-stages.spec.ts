import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screenshots are for the owner's review only: set FPL_SCREENSHOT_DIR to a folder outside the repo.
const SHOTS = process.env.FPL_SCREENSHOT_DIR;
const sources = [
  { id: "fpl", label: "FPL data (players, prices, fixtures)", required: true, status: "ok", detail: "Gameweek 14", fetched_at: "2026-12-04T11:58:00Z" },
  { id: "team", label: "Your FPL team", required: true, status: "ok", detail: "15 players", fetched_at: "2026-12-04T11:58:30Z" },
  { id: "priors", label: "Last season's history", required: false, status: "ok", detail: "120 players", fetched_at: "2026-12-04T11:58:40Z" },
  { id: "odds", label: "Betting odds", required: false, status: "warning", detail: "Betting odds unavailable; the Run continued (TimeoutError).", fetched_at: null },
];
const card = (player_id: number, name: string, category = "transfer") => ({ player_id, name, team: "ARS", position: 3, price: 7.2, form: 5.1, xgi: 3.2, availability: "Available", reason: "form 5.1; available status.", category, fixtures: [{ opponent: "CHE", difficulty: 3, home: true }] });
const run = (patch: Record<string, unknown>) => ({
  run_id: "stages-e2e", status: "paused", started_at: "2026-12-04T11:58:00Z", gameweek: 14, approved: false, plan: null, rules: null,
  explanation: null, notices: [], lessons_applied: [], failure: null, shortlist: [], swipes: [], llm_calls: 1, finished_at: null, elapsed_s: null,
  sources, strategy_override: null, ...patch,
});
const states = {
  strategy: run({ stage: "strategy", stages: { data: "done", strategy: "waiting", swipes: "pending", plan: "pending" } }),
  swipes: run({ stage: "swipes", stages: { data: "done", strategy: "done", swipes: "waiting", plan: "stale" }, plan: { transfers: [] }, shortlist: [card(201, "Target"), card(202, "Bench", "bench")] }),
};

async function show(page: Page, state: keyof typeof states, stage: string) {
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: states[state] }));
  await page.route("**/api/runs?limit=500", (route) => route.fulfill({ json: [states[state]] }));
  await page.goto(`/?stage=${stage}`);
}

async function checkLayouts(page: Page, name: string) {
  if (SHOTS) mkdirSync(SHOTS, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [390, 1280] as const) {
      await page.setViewportSize({ width, height: 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const { client, scroll } = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) }));
      expect(scroll).toBeLessThanOrEqual(client);
      await expectNoSeriousA11yIssues(page);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}-${theme}-${width}.png`, fullPage: true });
    }
  }
}

test("Data shows source status and freshness at phone and desktop widths", async ({ page }) => {
  await show(page, "strategy", "data");
  await expect(page.getByRole("table", { name: "Data sources" })).toBeVisible();
  await expect(page.getByRole("status", { name: "Data warnings" })).toContainText("Betting odds unavailable");
  await checkLayouts(page, "data");
});

test("Strategy shows the active values and a Gameweek-only override form", async ({ page }) => {
  await show(page, "strategy", "strategy");
  await expect(page.getByRole("button", { name: "Continue with this Strategy" })).toBeVisible();
  await checkLayouts(page, "strategy");
  await page.getByRole("button", { name: "Change for this Gameweek" }).click();
  await expect(page.getByLabel("Strategy for this Gameweek")).toBeVisible();
  await checkLayouts(page, "strategy-override");
});

test("Swipes while Strategy waits needs an acknowledged bypass", async ({ page }) => {
  await show(page, "strategy", "swipes");
  await expect(page.getByRole("button", { name: "Continue without Strategy review" })).toBeDisabled();
  await checkLayouts(page, "swipes-bypass-strategy");
});

test("unreviewed Swipes need acknowledgement and a stale Plan says why", async ({ page }) => {
  await show(page, "swipes", "swipes");
  await page.getByRole("button", { name: "Continue with Swipes so far" }).click();
  await expect(page.getByRole("button", { name: "Continue to Plan" })).toBeDisabled();
  await checkLayouts(page, "swipes-acknowledge");
  await page.getByRole("navigation", { name: "Gameweek stages" }).getByRole("link", { name: /^Plan/ }).click();
  await expect(page.getByText(/This Plan is stale/)).toBeVisible();
  await checkLayouts(page, "plan-stale");
});

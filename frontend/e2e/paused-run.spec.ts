import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const pause = {
  reason: "FPL sign-in is missing or expired, so FPL cannot be read back.",
  steps: ["Run `make fpl-login` in your FPL-Agent folder.", "Press Check FPL in Apply. Nothing is written again until FPL is read back."],
  action: { label: "Go to Apply", stage: "apply" },
};
const swipesPause = {
  reason: "It is waiting for your Swipes.",
  steps: ["Review the Shortlist cards, then press Continue to Plan.", "To skip the rest, press Continue with Swipes so far."],
  action: { label: "Go to Swipes", stage: "swipes" },
};

const signInPause = {
  reason: "FPL sign-in needed.",
  steps: ["Run `make fpl-login` in your FPL-Agent folder.", "Then press Continue in Data."],
  action: { label: "Go to Data", stage: "data" },
};

const fplPause = {
  reason: "FPL is limiting requests.",
  steps: ["Check that the FPL website is up, and wait a few minutes.", "Then press Continue in Data."],
  action: { label: "Go to Data", stage: "data" },
};

for (const [name, stage, shown] of [["data-sign-in", "Data", signInPause], ["data-fpl", "Data", fplPause], ["swipes", "Swipes", swipesPause], ["apply-sign-in", "Apply", pause]] as const) {
  test(`a Run paused at ${stage} (${name}) says what unblocks it, in both themes and widths`, async ({ page }) => {
    const detail = `Nothing is running. ${shown.reason}`;
    const apply = stage === "Apply";
    const atData = stage === "Data";
    await page.route("**/api/preferences/options", (route) => route.fulfill({ json: { gameweek: 15, positions: [] } }));
    await page.route("**/api/runs/latest", (route) => route.fulfill({ json: {
      run_id: "paused-run", gameweek: 15, status: "paused", stage: atData ? "data" : apply ? "plan" : "swipes", approved: apply,
      stages: atData ? { data: "waiting", strategy: "pending", swipes: "pending", plan: "pending" }
        : { data: "done", strategy: "done", swipes: apply ? "done" : "waiting", plan: apply ? "done" : "pending" },
      started_at: "2026-12-05T09:00:00Z", plan: null, rules: null, explanation: null,
      notices: [], lessons_applied: [], failure: null, llm_calls: 1, finished_at: null, elapsed_s: null, shortlist: [], swipes: [],
    } }));
    await page.route("**/api/workflow/progress", (route) => route.fulfill({ json: [{
      run_id: "paused-run", gameweek: 15, stage, status: "waiting", detail, attempt: 1,
      completed_tasks: atData ? [] : ["Fetched FPL data and team", "Prepared Shortlist"], percent: null, estimate: null, pause: shown,
    }] }));
    await page.route("**/api/workflow/notifications", (route) => route.fulfill({ json: [{
      id: `run_paused:paused-run:${shown.action.stage}`, kind: "run_paused", gameweek: 15, run_id: "paused-run",
      occurred_at: "2026-12-05T09:05:00Z", stage, detail, pause: shown,
    }] }));

    await page.goto("/?stage=data");
    const panel = page.getByRole("region", { name: "Workflow progress" });
    await expect(panel.getByRole("heading", { name: `Paused at ${stage}` })).toBeVisible();
    await expect(panel.getByText(detail)).toBeVisible();
    await expect(panel.getByRole("progressbar")).toHaveCount(0);
    await expect(page.getByText(/Finding the best|· Running/)).toHaveCount(0);
    const data = page.getByRole("region", { name: "Data stage" });
    await expect(data).toBeVisible();
    if (atData) await expect(data.getByRole("button", { name: "Continue", exact: true })).toBeVisible();

    const shots = process.env.FPL_PAUSED_SCREENSHOTS;
    if (shots) mkdirSync(shots, { recursive: true });
    const scans: Record<string, number> = {};
    const bell = page.getByRole("button", { name: /Notifications/ });
    for (const theme of ["light", "dark"]) {
      await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      for (const width of [390, 1280]) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        for (const view of ["card", "notification"]) {
          if (view === "notification") {
            await bell.click();
            await expect(page.getByRole("region", { name: "Notifications" }).getByText(`Paused at ${stage}`)).toBeVisible();
          }
          expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
          const { violations } = await new AxeBuilder({ page })
            .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
          const key = `${view}-${theme}-${width}`;
          scans[key] = violations.filter((violation) => violation.impact === "serious" || violation.impact === "critical").length;
          expect(scans[key], violations.map((violation) => violation.id).join(", ")).toBe(0);
          if (shots) await page.screenshot({ path: join(shots, `${name}-${key}.png`), animations: "disabled", fullPage: view === "card" });
          if (view === "notification") await bell.click();
        }
      }
    }
    if (shots) writeFileSync(join(shots, `${name}-axe-results.json`), JSON.stringify(scans, null, 2));

    await panel.getByRole("link", { name: shown.action.label }).click();
    await expect(page.getByRole("region", { name: `${stage} stage` })).toBeVisible();
  });
}

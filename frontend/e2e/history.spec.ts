import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

const reviews = [{
  gameweek: 12, actual_points: 60, projected_points: 55, projection_delta: 5, bench_points: 8,
  captain: { chosen: 1, best: 1, points_lost: 0 }, hit: { cost: 0, gain: 3 }, chip: null,
  decision_comparison: { captain: { changed: false }, transfers: { changed: true } },
  players: [{ player_id: 9, name: "Isak", projected_points: 4.2, actual_points: 7, delta: 2.8 }],
  narrative: { went_well: ["Strong return"], went_wrong: [], improve: [], source: "deterministic" },
}];

test.beforeEach(async ({ page }) => {
  await page.route("**/api/runs", (route) => route.fulfill({ json: [{
    run_id: "run-a", status: "done", gameweek: 12, started_at: "2026-12-04T10:00:00Z",
    plan: { captain: 9 }, outcome: { actual_points: 60 }, trace_url: "http://localhost:3000/trace/run-a",
  }] }));
  await page.route("**/api/retrospectives", (route) => route.fulfill({ json: { retrospectives: reviews, lessons: [{
    id: "lesson-a", scope: "position", target: 3, factor: -0.1, evidence_gws: 3, expires_gw: 18, enabled: true, note: "Midfielders underperformed across three Gameweeks.",
  }], auto_error: null } }));
  await page.route("**/api/lessons/lesson-a", (route) => route.fulfill({ json: {
    id: "lesson-a", scope: "position", target: 3, factor: -0.1, evidence_gws: 3, expires_gw: 18, enabled: false, note: "Midfielders underperformed across three Gameweeks.",
  } }));
});

test("History tabs are deep-linkable, keyboard usable and accessible", async ({ page }) => {
  await page.goto("/history");
  await expect(page.getByRole("tab", { name: "Run history" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("rowheader", { name: "Gameweek 12" })).toBeVisible();
  await expectNoSeriousA11yIssues(page);
  await page.getByRole("tab", { name: "Retrospective" }).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/retrospective$/);
  await expect(page.getByRole("heading", { name: "Retrospective" })).toBeVisible();
  await expect(page.getByText("55", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("60", { exact: true }).first()).toBeVisible();
  const lessonSwitch = page.getByRole("switch", { name: "Apply Lesson" });
  await expect(lessonSwitch).toBeChecked();
  await lessonSwitch.focus();
  await page.keyboard.press("Space");
  await expect(lessonSwitch).not.toBeChecked();
  await expectNoSeriousA11yIssues(page);
});

test("captures History at desktop and phone sizes in both themes", async ({ page }) => {
  for (const view of ["history", "retrospective"] as const) {
    for (const theme of ["light", "dark"] as const) {
      for (const width of [1280, 390] as const) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        await page.goto(`/${view}`);
        if (width === 390) {
          const dimensions = await page.evaluate(() => ({ scroll: document.scrollingElement?.scrollWidth, html: document.documentElement.scrollWidth, body: document.body.scrollWidth }));
          const pageWidth = Math.max(dimensions.scroll ?? 0, dimensions.html, dimensions.body);
          expect(pageWidth).toBeLessThanOrEqual(width);
        }
        await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await page.screenshot({ path: `../docs/screenshots/ui/u6/${view}-${theme}-${width}.png`, fullPage: true });
        await expectNoSeriousA11yIssues(page);
      }
    }
  }
});

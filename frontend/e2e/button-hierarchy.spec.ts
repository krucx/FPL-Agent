import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("button hierarchy stays visible, accessible, and responsive in both themes", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/button-hierarchy", { recursive: true });
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: {
    run_id: "button-hierarchy", status: "done", started_at: "2026-12-04T12:00:00Z", gameweek: 14,
    plan: { transfers: [] }, rules: null, explanation: null, notices: [], lessons_applied: [], failure: null,
    llm_calls: 0, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60, approved: false, swipes: [], shortlist: [],
  } }));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const shortlist = page.getByRole("link", { name: "Back to Shortlist" });
      const approve = page.getByRole("button", { name: "Approve", exact: true });
      await expect(shortlist).toHaveClass(/button-secondary/);
      await expect(approve).toHaveClass(/button-primary/);
      await expectNoSeriousA11yIssues(page);
      if (width === 390) {
        const { client, scroll } = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }));
        expect(scroll).toBeLessThanOrEqual(client);
      }
      await page.screenshot({ path: `../docs/screenshots/ui/button-hierarchy/gameweek-${theme}-${width}.png`, fullPage: true });
    }
  }
});

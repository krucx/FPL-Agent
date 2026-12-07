import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";
import { review } from "../src/review/fixtures";

test("phone team switch keeps Proposed editable, reveals Current, and remembers the choice", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: review }));
  await page.route("**/api/players", (route) => route.fulfill({ json: { gameweek: 14, snapshot_time: "2026-12-04T11:00:00Z", players: [] } }));
  let editBody: unknown;
  await page.route("**/api/plans/plan1/edit", async (route) => {
    editBody = route.request().postDataJSON();
    await route.fulfill({ json: { ...review.plan, xi: review.plan.xi.map((player) => player.id === 2 ? review.plan.bench[1]! : player), bench: [review.plan.bench[0]!, review.plan.xi[1]!], edited_by_owner: true } });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?stage=plan");
  const retry = page.getByRole("button", { name: "Retry" });
  if (await retry.isVisible().catch(() => false)) await retry.click();

  const proposed = page.getByRole("region", { name: "Proposed team" });
  const current = page.getByRole("region", { name: "Current team" });
  await expect(proposed).toBeVisible();
  await expect(current).toBeHidden();
  await expect(proposed.locator("[draggable=true]").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeVisible();
  await proposed.locator('[data-testid="player-2"]').click();
  await proposed.locator('[data-testid="player-6"]').click();
  await expect.poll(() => editBody).toEqual({ lineup: { out: 2, in: 6 } });
  await expect(proposed.locator('[data-testid="player-6"]')).toBeVisible();
  await page.getByRole("button", { name: "Current", exact: true }).click();
  await expect(current).toBeVisible();
  await expect(current.getByRole("img", { name: "Out" }).first()).toBeVisible();
  await page.reload();
  await expect(current).toBeVisible();
  await page.getByRole("button", { name: "Proposed", exact: true }).click();
  await expect(proposed).toBeVisible();
  await expect(proposed.getByRole("img", { name: "In" }).first()).toBeVisible();
  await expectNoSeriousA11yIssues(page);
});

test("captures the team comparison at supported widths in light and dark themes", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-98", { recursive: true });
  await page.route("**/api/review", (route) => route.fulfill({ json: review }));
  await page.goto("/?stage=plan");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  for (const theme of ["light", "dark"] as const) {
    await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      const comparison = page.getByRole("region", { name: "Team comparison" });
      const current = page.getByRole("region", { name: "Current team" });
      const proposed = page.getByRole("region", { name: "Proposed team" });
      if (width <= 767) {
        await page.getByRole("button", { name: "Proposed", exact: true }).click();
        await expect(proposed).toBeVisible();
        await expect(current).toBeHidden();
        const bounds = await page.evaluate(() => ({ width: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
        expect(bounds.scroll).toBeLessThanOrEqual(bounds.width);
        await expectNoSeriousA11yIssues(page);
        await page.screenshot({ path: `../docs/screenshots/ui/round3-98/team-comparison-${theme}-${width}.png`, fullPage: true });
        await page.getByRole("button", { name: "Current", exact: true }).click();
        await expect(current).toBeVisible();
        await expectNoSeriousA11yIssues(page);
      } else {
        await expect(current).toBeVisible();
        await expect(proposed).toBeVisible();
        await expect(comparison.locator(".team-pitches")).toHaveCSS("grid-template-columns", /\S+\s+\S+/);
        await expectNoSeriousA11yIssues(page);
        await page.screenshot({ path: `../docs/screenshots/ui/round3-98/team-comparison-${theme}-${width}.png`, fullPage: true });
      }
    }
  }
});

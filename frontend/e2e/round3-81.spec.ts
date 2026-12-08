import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("an edited Plan returns immediately after visiting Settings and refreshes quietly", async ({ page }) => {
  const reviewRequests: string[] = [];
  page.on("request", (request) => { if (new URL(request.url()).pathname === "/api/review") reviewRequests.push(request.method()); });
  await page.goto("/?stage=plan");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  const proposed = page.getByRole("region", { name: "Proposed team" });
  await proposed.getByRole("button", { name: "Pick up captain badge" }).click();
  await proposed.locator('[data-testid="player-10"]').click();
  await expect(proposed.locator('[data-testid="player-10"]').getByTitle("Captain")).toBeVisible();
  const reviewRequestsBeforeReturn = reviewRequests.length;

  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page).toHaveURL(/\/settings\/strategy$/);
  await page.getByRole("link", { name: "Workflow" }).click();
  await page.getByRole("navigation", { name: "Gameweek stages" }).getByRole("link", { name: /^Plan/ }).click();

  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  await expect(page.getByRole("status", { name: "Loading…" })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Proposed team" }).locator('[data-testid="player-10"]').getByTitle("Captain")).toBeVisible();
  // The saved copy rendered first; the server's copy is read again in the background (#179).
  await expect.poll(() => reviewRequests.length).toBe(reviewRequestsBeforeReturn + 1);
  await expect(page.getByRole("region", { name: "Proposed team" }).locator('[data-testid="player-10"]').getByTitle("Captain")).toBeVisible();
});

test("This Gameweek remains accessible and fits the supported widths", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-81", { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.goto("/?stage=plan");
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
      const dimensions = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
      expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.client);
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `../docs/screenshots/ui/round3-81/gameweek-${theme}-${width}.png`, fullPage: true });
    }
  }
  for (const width of [768] as const) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/?stage=plan");
    const dimensions = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
    expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.client);
    await expectNoSeriousA11yIssues(page);
  }
});

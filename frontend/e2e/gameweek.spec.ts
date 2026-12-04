import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("This Gameweek has keyboard steps, accessible contrast, and no phone page overflow", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  const shortlistLink = page.getByRole("link", { name: "1 Shortlist" });
  await shortlistLink.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/swipe$/);
  await page.goto("/");
  await expectNoSeriousA11yIssues(page);

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
      if (width === 390) {
        const sizes = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }));
        expect(sizes.scroll).toBeLessThanOrEqual(sizes.client);
      }
      await expectNoSeriousA11yIssues(page);
      mkdirSync("../docs/screenshots/ui/u5", { recursive: true });
      await page.screenshot({ path: `../docs/screenshots/ui/u5/gameweek-${theme}-${width}.png`, fullPage: true });
    }
  }
});

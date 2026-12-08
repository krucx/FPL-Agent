import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("captures past Runs, Retrospective and Settings at required sizes and themes", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-100", { recursive: true });
  const pages = [
    { path: "/?gw=12&stage=runs", name: "history" },
    { path: "/?gw=12&stage=retrospective", name: "retrospective" },
    { path: "/settings/strategy", name: "settings" },
  ];
  for (const { path, name } of pages) {
    for (const theme of ["light", "dark"] as const) {
      for (const width of [1280, 768, 390] as const) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        await page.goto(path);
        await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
        await expect(page.locator("body")).toBeVisible();
        await expectNoSeriousA11yIssues(page);
        const sizes = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
        expect(sizes.scroll).toBeLessThanOrEqual(sizes.client);
        await page.screenshot({ path: `../docs/screenshots/ui/round3-100/${name}-${theme}-${width}.png`, fullPage: true });
      }
    }
  }
});

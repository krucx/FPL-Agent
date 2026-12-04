import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("Plan summary is keyboard operable, accessible, responsive and captured in both themes", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/polish-p5", { recursive: true });
  await page.goto("/");
  const plan = page.getByRole("region", { name: "Proposed Plan" });
  await expect(plan.getByRole("group", { name: "Plan summary" })).toBeVisible();
  await expect(plan.getByRole("group", { name: /Transfer: out P87, in P99/ })).toBeVisible();
  await expect(plan.getByRole("group", { name: /Captain: P99/ })).toBeVisible();
  await expect(plan.getByRole("group", { name: /Vice-captain: P10/ })).toBeVisible();

  const editToggle = page.getByRole("button", { name: "Edit this Plan" });
  await editToggle.focus();
  await page.keyboard.press("Enter");
  await expect(editToggle).toHaveAttribute("aria-expanded", "true");
  await expectNoSeriousA11yIssues(page);
  await page.keyboard.press("Enter");
  await expect(editToggle).toHaveAttribute("aria-expanded", "false");
  await editToggle.evaluate((element) => (element as HTMLElement).blur());

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(plan.getByRole("group", { name: "Plan summary" })).toBeVisible();
      if (width === 390) {
        const dimensions = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
        expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.client);
      }
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `../docs/screenshots/ui/polish-p5/gameweek-${theme}-${width}.png`, fullPage: true });
    }
  }
});

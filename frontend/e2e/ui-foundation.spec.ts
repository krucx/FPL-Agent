import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("foundation gallery renders and is keyboard operable", async ({ page }) => {
  await page.goto("/components");
  await expect(page.getByRole("heading", { name: "Component reference" })).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "FPL Agent" })).toBeFocused();
  await expectNoSeriousA11yIssues(page);
});

test("captures foundation gallery at desktop and phone sizes in both themes", async ({ page }) => {
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.goto("/components");
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await page.screenshot({ path: `../docs/screenshots/ui/u1/components-${theme}-${width}.png`, fullPage: true });
      await expectNoSeriousA11yIssues(page);
    }
  }
});

test("legacy routes redirect to the three areas", async ({ page }) => {
  await page.goto("/review");
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/swipe");
  await expect(page).toHaveURL(/\/swipe$/);
  await page.goto("/retrospective");
  await expect(page.getByRole("tab", { name: "Retrospective" })).toHaveAttribute("aria-selected", "true");
});

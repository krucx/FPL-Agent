import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("PlayerSearch works from the keyboard, passes axe, and captures U2 screens", async ({ page }) => {
  await page.goto("/settings/bets");
  await page.getByRole("button", { name: "Add a player" }).click();
  const search = page.getByRole("combobox", { name: "Player" });
  await search.fill("P99");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Add bet" }).click();
  await expect(page.getByText("P99", { exact: true })).toBeVisible();
  await expectNoSeriousA11yIssues(page);

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await page.screenshot({ path: `../docs/screenshots/ui/u2/preferences-${theme}-${width}.png`, fullPage: true });
    }
  }

  await page.goto("/");
  await expect(page.getByRole("heading", { name: /Gameweek 14 review/ })).toBeVisible();
  await page.getByText("Edit this Plan").click();
  await expectNoSeriousA11yIssues(page);

  const out = page.getByRole("combobox", { name: "Swap out" });
  await out.fill("P67");
  await page.getByRole("option", { name: /P67/ }).click();
  const incoming = page.getByRole("combobox", { name: "Swap in" });
  await incoming.fill("FWD");
  const available = page.locator('[role="option"]:not([aria-disabled="true"])').first();
  await available.click();
  await expect(page.getByRole("button", { name: /Re-optimise with this swap/ })).toBeEnabled();

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await page.screenshot({ path: `../docs/screenshots/ui/u2/plan-${theme}-${width}.png`, fullPage: true });
      await expectNoSeriousA11yIssues(page);
    }
  }
});

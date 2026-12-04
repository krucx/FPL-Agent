import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("PlayerSearch works from the keyboard, passes axe, and captures U2 screens", async ({ page }) => {
  const search = page.getByRole("combobox", { name: "Player" });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.goto("/settings/bets");
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await page.getByRole("button", { name: "Add a player" }).click();
      await search.fill("P99");
      await expect(page.getByRole("button", { name: "Close search" })).toBeVisible();
      await page.screenshot({ path: `../docs/screenshots/ui/polish-p1/bets-${theme}-${width}.png`, fullPage: true });
      if (width === 390) {
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
      }
      const dropdownBounds = await page.evaluate(() => {
        const dropdown = document.querySelector<HTMLElement>(".settings-dialog .player-popover")!;
        const dialog = document.querySelector<HTMLElement>(".settings-dialog")!;
        return { dropdownBottom: dropdown.getBoundingClientRect().bottom, dialogBottom: dialog.getBoundingClientRect().bottom, viewportBottom: window.innerHeight };
      });
      expect(dropdownBounds.dropdownBottom <= dropdownBounds.dialogBottom || dropdownBounds.dropdownBottom <= dropdownBounds.viewportBottom).toBe(true);
      await expectNoSeriousA11yIssues(page);
    }
  }
  await page.getByText("Choose a player and decide whether to Lock or Ban them.").click();
  await expect(page.getByRole("listbox", { name: "Player results" })).toBeHidden();
  await expect(page.getByRole("dialog")).toBeVisible();
  await search.focus();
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
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  await page.getByText("Edit this Plan").click();
  await expectNoSeriousA11yIssues(page);

  const out = page.getByRole("combobox", { name: "Swap out" });
  await out.fill("P67");
  await page.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("listbox", { name: "Swap out results" })).toBeHidden();
  await out.fill("P67 ");
  await out.fill("P67");
  await expect(page.getByRole("listbox", { name: "Swap out results" })).toBeVisible();
  const swapOut = out;
  await expect(page.getByRole("button", { name: "Close search" })).toBeVisible();
  await expectNoSeriousA11yIssues(page);

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await swapOut.fill("P67 ");
      await swapOut.fill("P67");
      await expect(page.getByRole("button", { name: "Close search" })).toBeVisible();
      await page.screenshot({ path: `../docs/screenshots/ui/polish-p1/plan-${theme}-${width}.png`, fullPage: true });
      if (width === 390) expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
      await expectNoSeriousA11yIssues(page);
    }
  }
});

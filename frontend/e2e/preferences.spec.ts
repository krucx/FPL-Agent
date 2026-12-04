import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

const sections = ["strategy", "bets", "formation", "transfers"] as const;

test("Settings subsections are deep-linkable, keyboard usable, responsive and accessible", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/u4", { recursive: true });
  await page.goto("/settings/strategy");
  await expect(page.getByRole("heading", { name: "Strategy and presets" })).toBeVisible();
  await expect(page.getByText("Each change applies from the next Run.")).toBeVisible();

  // Keyboard-only preset toggling and explanatory popover.
  await page.getByRole("button", { name: "Play it safe", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Play it safe", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "About Play it safe" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("note")).toContainText("Discount doubtful players more heavily.");

  for (const section of sections) {
    for (const theme of ["light", "dark"] as const) {
      for (const width of [1280, 390] as const) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
        await page.goto(`/settings/${section}`);
        const title = { strategy: "Strategy and presets", bets: "Conviction bets", formation: "Formation", transfers: "Transfers and hits" }[section];
        await expect(page.getByRole("heading", { name: title })).toBeVisible();
        if (section === "formation") {
          const formations = page.getByRole("list", { name: "Possible formations" });
          await expect(formations.getByRole("listitem")).toHaveCount(8);
          await expect(formations.getByText("3-4-3", { exact: true })).toBeVisible();
        }
        if (width === 390) {
          const scroll = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, viewport: window.innerWidth }));
          expect(scroll.page, `horizontal page overflow at 390 px in ${section}/${theme}`).toBeLessThanOrEqual(scroll.viewport);
        }
        await expectNoSeriousA11yIssues(page);
        await page.screenshot({ path: `../docs/screenshots/ui/u4/${section}-${theme}-${width}.png`, fullPage: true });
      }
    }
  }

  await page.goto("/settings/formation");
  await page.getByRole("button", { name: "Increase Midfielder min" }).click();
  const excluded = page.getByRole("listitem", { name: /Excluded:/ }).first();
  await excluded.focus();
  await expect(page.getByRole("tooltip").first()).toBeVisible();
  await expectNoSeriousA11yIssues(page);
});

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

test("Formation controls fit the viewport at phone, tablet, and desktop widths", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-96", { recursive: true });
  await page.goto("/settings/formation");

  for (const theme of ["light", "dark"] as const) {
    for (const width of [390, 600, 768, 900, 1024, 1280] as const) {
      await page.setViewportSize({ width, height: 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await page.goto("/settings/formation");
      await expect(page.getByRole("heading", { name: "Formation" })).toBeVisible();

      const bounds = page.locator(".position-bounds");
      await expect(bounds.locator("fieldset")).toHaveCount(4);
      await expect(bounds.getByRole("button", { name: /^(Decrease|Increase) .+ (min|max)$/ })).toHaveCount(16);
      const overflowing = await page.evaluate(() => {
        const viewport = document.documentElement.clientWidth;
        const controls = [...document.querySelectorAll<HTMLElement>(".position-bounds fieldset, .position-bounds button, .position-bounds output")];
        return {
          document: document.documentElement.scrollWidth,
          viewport,
          overflowElements: [...document.querySelectorAll<HTMLElement>("body *")]
            .filter((element) => element.getBoundingClientRect().right > viewport)
            .slice(0, 8)
            .map((element) => `${element.tagName}.${element.className} ${element.getBoundingClientRect().right}`),
          clipped: controls.filter((element) => {
            const rect = element.getBoundingClientRect();
            return rect.left < 0 || rect.right > viewport;
          }).map((element) => element.outerHTML),
        };
      });
      expect(overflowing.document, `horizontal page overflow at ${width}px in ${theme}: ${overflowing.overflowElements.join(", ")}`).toBeLessThanOrEqual(overflowing.viewport);
      expect(overflowing.clipped, `Formation controls clipped at ${width}px in ${theme}`).toEqual([]);
      await expectNoSeriousA11yIssues(page);
      if (width === 390 || width === 768 || width === 1280) {
        await page.screenshot({ path: `../docs/screenshots/ui/round3-96/formation-${theme}-${width}.png`, fullPage: true });
      }
    }
  }
});

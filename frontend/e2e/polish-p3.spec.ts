import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("shared sections use their defaults, support keyboard input, and persist choices", async ({ page }) => {
  await page.goto("/?stage=plan");
  const currentTeam = page.getByRole("button", { name: "Team comparison" });
  const plan = page.getByRole("button", { name: /Proposed Plan for GW14/ });
  const fixtures = page.getByRole("button", { name: "Fixtures" });
  const chipAdvice = page.getByRole("button", { name: "Chip status" });
  await expect(currentTeam).toHaveAttribute("aria-expanded", "true");
  await expect(plan).toHaveAttribute("aria-expanded", "true");
  await expect(fixtures).toHaveAttribute("aria-expanded", "false");
  await expect(chipAdvice).toHaveAttribute("aria-expanded", "false");
  expect(await currentTeam.getAttribute("aria-controls")).toBeTruthy();

  await fixtures.focus();
  await page.keyboard.press("Space");
  await expect(fixtures).toHaveAttribute("aria-expanded", "true");
  await page.reload();
  await expect(page.getByRole("button", { name: "Fixtures" })).toHaveAttribute("aria-expanded", "true");

  await page.goto("/retrospective");
  const trend = page.getByRole("button", { name: "Season trend" });
  await expect(trend).toHaveAttribute("aria-expanded", "true");
  await trend.focus();
  await page.keyboard.press("Enter");
  await expect(trend).toHaveAttribute("aria-expanded", "false");
  await page.reload();
  await expect(page.getByRole("button", { name: "Season trend" })).toHaveAttribute("aria-expanded", "false");
});

test("captures This Gameweek and Retrospective in light and dark at desktop and phone widths", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/polish-p3", { recursive: true });
  for (const view of ["gameweek", "retrospective"] as const) {
    for (const theme of ["light", "dark"] as const) {
      for (const width of [1280, 390] as const) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        await page.goto(view === "gameweek" ? "/?stage=plan" : "/?gw=12&stage=retrospective");
        await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        if (view === "gameweek") await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
        else await expect(page.getByRole("heading", { name: "Retrospective" })).toBeVisible();
        if (width === 390) {
          const dimensions = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
          expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.client);
        }
        await expectNoSeriousA11yIssues(page);
        await page.screenshot({ path: `../docs/screenshots/ui/polish-p3/${view}-${theme}-${width}.png`, fullPage: true });
      }
    }
  }
});

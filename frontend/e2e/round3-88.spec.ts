import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screens refresh quietly in the background (#179); a read still routed when a test ends is dropped.
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); });

test("Plan chip and no-chip decisions are readable, accessible and responsive", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-88", { recursive: true });
  await page.route("**/api/review", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.chips = {
      slots: [{ name: "bboost", label: "Bench Boost", start: 1, stop: 19, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "bboost", supported: true }],
      advice: [{ name: "bboost", label: "Bench Boost", action: "play", gameweek: 14, value: 25.6, window_start: 1, window_stop: 19, reason: "Your bench is projected 25.6 points this Gameweek." }],
      recommended: { name: "bboost", label: "Bench Boost", action: "play", gameweek: 14, value: 25.6, window_start: 1, window_stop: 19, reason: "Your bench is projected 25.6 points this Gameweek." },
      schedule: [{ name: "bboost", label: "Bench Boost", gameweek: 14, value: 25.6, reason: "Best published fixture value.", provisional: true, use_it_or_lose_it: false, window_start: 1, window_stop: 19 }],
      verdict: route.request().frame().url().includes("with-chip")
        ? { action: "play now", reason: "The bench projection clears the threshold." }
        : { action: "hold", reason: "No chip meets its threshold this Gameweek." },
      warnings: [],
    };
    if (route.request().frame().url().includes("with-chip")) body.plan.chip = "bboost";
    else body.plan.chip = null;
    await route.fulfill({ response, json: body });
  });

  for (const state of ["with-chip", "without-chip"] as const) {
    for (const theme of ["light", "dark"] as const) {
      for (const width of [1280, 768, 390] as const) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        await page.goto(`/?stage=plan&${state}`);
        await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        if (state === "with-chip") await expect(page.getByText("Play Bench Boost")).toBeVisible();
        else await expect(page.getByText(/No chip recommended|Hold:/)).toBeVisible();
        await expectNoSeriousA11yIssues(page);
        if (width === 390) {
          const overflow = await page.evaluate(() => Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) - document.documentElement.clientWidth);
          expect(overflow).toBeLessThanOrEqual(0);
        }
        await page.screenshot({ path: `../docs/screenshots/ui/round3-88/${state}-${theme}-${width}.png`, fullPage: true });
      }
    }
  }
});

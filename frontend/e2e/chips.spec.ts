import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screens refresh quietly in the background (#179); a read still routed when a test ends is dropped.
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); });

const chipReport = {
  slots: [
    { name: "bboost", label: "Bench Boost", start: 1, stop: 19, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "bboost", supported: true },
    { name: "wildcard", label: "Wildcard", start: 2, stop: 19, number: 1, remaining: 0, status: "used", used_event: 12, icon_key: "wildcard", supported: true },
    { name: "freehit", label: "Free Hit", start: 22, stop: 38, number: 1, remaining: 1, status: "upcoming", used_event: null, icon_key: "freehit", supported: true },
    { name: "3xc", label: "Triple Captain", start: 1, stop: 13, number: 1, remaining: 1, status: "expired", used_event: null, icon_key: "3xc", supported: true },
    { name: "manager", label: "Manager", start: 10, stop: 30, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "manager", supported: false },
  ],
  advice: [
    { name: "bboost", label: "Bench Boost", action: "play", gameweek: 14, value: 25.6, window_start: 1, window_stop: 19, reason: "Your bench is projected 25.6 points this Gameweek." },
    { name: "manager", label: "Manager", action: "unsupported", gameweek: 14, value: null, window_start: 10, window_stop: 30, reason: "The agent does not judge this chip; decide on it yourself." },
  ],
  recommended: { name: "bboost", label: "Bench Boost", action: "play", gameweek: 14, value: 25.6, window_start: 1, window_stop: 19, reason: "Your bench is projected 25.6 points this Gameweek." },
  warnings: ["Bench Boost expires after Gameweek 19 and is still unused."],
  schedule: [{ name: "bboost", label: "Bench Boost", gameweek: 16, value: 25.6, reason: "Best available published fixture value.", provisional: true, use_it_or_lose_it: true, window_start: 1, window_stop: 19 }],
  verdict: { action: "hold", reason: "No chip meets its threshold this Gameweek." },
};

test("chip icons show all states, open advice by keyboard, pass axe, and fit desktop and phone", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-88", { recursive: true });
  await page.route("**/api/review", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.chips = chipReport;
    body.plan.chip = "bboost";
    await route.fulfill({ response, json: body });
  });
  await page.goto("/?stage=plan");
  await expect(page.getByText("Play Bench Boost")).toBeVisible();
  await page.getByRole("button", { name: "Chip status" }).click();
  const panel = page.getByRole("region", { name: "Chips" });
  await expect(panel.getByText("Available", { exact: true })).toHaveCount(2);
  await expect(panel.getByText("Used in GW12", { exact: true })).toBeVisible();
  await expect(panel.getByText("Upcoming", { exact: true })).toBeVisible();
  await expect(panel.getByText("Expired", { exact: true })).toBeVisible();
  await expect(panel.getByText("Recommended", { exact: true })).toBeVisible();
  await expect(panel.getByText("Unsupported")).toBeVisible();
  await expect(panel.getByText("Manager", { exact: true })).toBeVisible();
  await expect(panel.locator("svg[data-icon-key]")).toHaveCount(5);
  for (const key of ["bboost", "wildcard", "freehit", "3xc", "manager"]) {
    await expect(panel.locator(`svg[data-icon-key="${key}"]`)).toBeVisible();
  }
  const first = panel.locator(".chip-trigger").first();
  await first.focus();
  await page.keyboard.press("Enter");
  await expect(first).toHaveAttribute("aria-expanded", "true");
  await expect(panel.getByText(/projected 25\.6 points/)).toBeVisible();
  await expect(panel.getByText("Scheduled: GW16")).toBeVisible();
  await expect(panel.getByText("Use it or lose it")).toBeVisible();
  await expectNoSeriousA11yIssues(page);
  await page.keyboard.press("Escape");
  await expect(first).toHaveAttribute("aria-expanded", "false");
  await page.mouse.move(0, 0);

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const overflow = await page.evaluate(() => Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(0);
      await expectNoSeriousA11yIssues(page);
      await expect(panel.locator(".chip-popover").first()).not.toBeVisible();
      await page.screenshot({ path: `../docs/screenshots/ui/round3-88/chips-${theme}-${width}.png`, fullPage: true });

      if (width === 390) {
        await first.focus();
        await page.keyboard.press("Enter");
        const popover = panel.locator(".chip-popover").first();
        await expect(popover).toBeVisible();
        await expectNoSeriousA11yIssues(page);
        const popoverBox = await popover.boundingBox();
        const panelBox = await panel.boundingBox();
        const fifthChipBox = await panel.locator(".chip-item").nth(4).boundingBox();
        expect(popoverBox).not.toBeNull();
        expect(panelBox).not.toBeNull();
        expect(fifthChipBox).not.toBeNull();
        expect(popoverBox!.x).toBeGreaterThanOrEqual(panelBox!.x);
        expect(popoverBox!.x + popoverBox!.width).toBeLessThanOrEqual(panelBox!.x + panelBox!.width + 1);
        expect(popoverBox!.y + popoverBox!.height).toBeLessThanOrEqual(fifthChipBox!.y);
        await page.screenshot({ path: `../docs/screenshots/ui/round3-88/chips-open-${theme}-390.png`, fullPage: true });
        await first.click();
        await first.evaluate((element) => (element as HTMLElement).blur());
        await page.mouse.move(0, 0);
      }
    }
  }
});

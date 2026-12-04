import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

const chipReport = {
  slots: [
    { name: "bboost", label: "Bench Boost", start: 1, stop: 19, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "bboost", supported: true },
    { name: "wildcard", label: "Wildcard", start: 2, stop: 19, number: 1, remaining: 0, status: "used", used_event: 12, icon_key: "wildcard", supported: true },
    { name: "freehit", label: "Free Hit", start: 22, stop: 38, number: 1, remaining: 1, status: "upcoming", used_event: null, icon_key: "freehit", supported: true },
    { name: "3xc", label: "Triple Captain", start: 1, stop: 13, number: 1, remaining: 1, status: "expired", used_event: null, icon_key: "3xc", supported: true },
    { name: "manager", label: "manager", start: 10, stop: 30, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "manager", supported: false },
  ],
  advice: [
    { name: "bboost", label: "Bench Boost", action: "play", gameweek: 14, value: 25.6, window_start: 1, window_stop: 19, reason: "Your bench is projected 25.6 points this Gameweek." },
    { name: "manager", label: "manager", action: "unsupported", gameweek: 14, value: null, window_start: 10, window_stop: 30, reason: "The agent does not judge this chip; decide on it yourself." },
  ],
  recommended: { name: "bboost", label: "Bench Boost", action: "play", gameweek: 14, value: 25.6, window_start: 1, window_stop: 19, reason: "Your bench is projected 25.6 points this Gameweek." },
  warnings: ["Bench Boost expires after Gameweek 19 and is still unused."],
};

test("chip icons show all states, open advice by keyboard, pass axe, and fit desktop and phone", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/polish-q5", { recursive: true });
  await page.route("**/api/review", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.chips = chipReport;
    await route.fulfill({ response, json: body });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Chip advice" }).click();
  const panel = page.getByRole("region", { name: "Chips" });
  await expect(panel.getByText("Available", { exact: true })).toHaveCount(2);
  await expect(panel.getByText("Used in GW12", { exact: true })).toBeVisible();
  await expect(panel.getByText("Upcoming", { exact: true })).toBeVisible();
  await expect(panel.getByText("Expired", { exact: true })).toBeVisible();
  await expect(panel.getByText("Recommended", { exact: true })).toBeVisible();
  await expect(panel.getByText("Unsupported")).toBeVisible();
  const first = panel.locator(".chip-details summary").first();
  await first.focus();
  await page.keyboard.press("Enter");
  await expect(first.locator("xpath=..")).toHaveAttribute("open", "");
  await expect(panel.getByText(/projected 25\.6 points/)).toBeVisible();
  await expectNoSeriousA11yIssues(page);

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const overflow = await page.evaluate(() => Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(0);
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `../docs/screenshots/ui/polish-q5/chips-${theme}-${width}.png`, fullPage: true });
    }
  }
});

import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screens refresh quietly in the background (#179); a read still routed when a test ends is dropped.
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); });

const chips = {
  slots: [
    { name: "bboost", label: "Bench Boost", start: 1, stop: 19, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "bboost", supported: true },
    { name: "wildcard", label: "Wildcard", start: 2, stop: 19, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "wildcard", supported: true },
  ],
  advice: [
    { name: "bboost", label: "Bench Boost", action: "play", gameweek: 14, value: 25.6, window_start: 1, window_stop: 19, reason: "Bench Boost helper text." },
    { name: "wildcard", label: "Wildcard", action: "hold", gameweek: 14, value: 0, window_start: 2, window_stop: 19, reason: "Wildcard helper text." },
  ],
  recommended: null,
  warnings: [],
  schedule: [],
};

test("chip helpers are exclusive, dismiss cleanly and fit desktop and phone", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-116", { recursive: true });
  await page.route("**/api/review", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.chips = chips;
    await route.fulfill({ response, json: body });
  });
  await page.goto("/?stage=plan");
  await page.getByRole("button", { name: "Chip status" }).click();
  const panel = page.getByRole("region", { name: "Chips" });
  const first = panel.getByRole("button", { name: /Bench Boost/ });
  const second = panel.getByRole("button", { name: /Wildcard/ });

  for (const width of [1280, 768, 390] as const) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    for (const theme of ["light", "dark"] as const) {
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const overflow = await page.evaluate(() => Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(0);
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `../docs/screenshots/ui/round3-116/chips-${theme}-${width}.png`, fullPage: true });
    }

    await page.mouse.move(0, 0);
    await expect(first).toHaveAttribute("aria-expanded", "false");
    await first.hover();
    await expect(first).toHaveAttribute("aria-expanded", "false");
    await first.click();
    await expect(panel.getByText("Bench Boost helper text.")).toBeVisible();
    await second.click();
    await expect(first).toHaveAttribute("aria-expanded", "false");
    await expect(second).toHaveAttribute("aria-expanded", "true");
    await expect(panel.getByText("Bench Boost helper text.")).toHaveCount(0);
    await expect(panel.getByText("Wildcard helper text.")).toBeVisible();
    await page.getByRole("heading", { name: "Gameweek 14" }).click();
    await expect(second).toHaveAttribute("aria-expanded", "false");
    await expect(second).toBeFocused();
    await expect(page.getByText(/Wildcard helper text\./)).toHaveCount(0);

    await first.focus();
    await page.keyboard.press("Space");
    await expect(first).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Escape");
    await expect(first).toHaveAttribute("aria-expanded", "false");
    await expect(first).toBeFocused();
    await expectNoSeriousA11yIssues(page);
  }
});

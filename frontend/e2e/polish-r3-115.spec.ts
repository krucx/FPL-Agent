import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screens refresh quietly in the background (#179); a read still routed when a test ends is dropped.
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); });

const chipReport = {
  slots: [
    { name: "wildcard", label: "Wildcard", start: 1, stop: 19, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "wildcard", supported: true },
    { name: "freehit", label: "Free Hit", start: 1, stop: 19, number: 1, remaining: 0, status: "used", used_event: 4, icon_key: "freehit", supported: true },
    { name: "bboost", label: "Bench Boost", start: 1, stop: 19, number: 1, remaining: 0, status: "used", used_event: 6, icon_key: "bboost", supported: true },
    { name: "3xc", label: "Triple Captain", start: 1, stop: 19, number: 1, remaining: 0, status: "used", used_event: 9, icon_key: "3xc", supported: true },
  ],
  advice: [],
  recommended: null,
  warnings: [],
  schedule: [],
  verdict: { action: "hold", reason: "No unused chip suits this Gameweek." },
};

test("the owner's chip states are clear and responsive in both themes", async ({ page }) => {
  const directory = "../docs/screenshots/ui/round3-115";
  mkdirSync(directory, { recursive: true });
  await page.route("**/api/review", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.chips = chipReport;
    await route.fulfill({ response, json: body });
  });
  await page.goto("/?stage=plan");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  await page.getByRole("button", { name: "Chip status" }).click();
  const panel = page.getByRole("region", { name: "Chips" });
  await expect(panel.getByText("Wildcard")).toBeVisible();
  await expect(panel.getByText("Available", { exact: true })).toBeVisible();
  await expect(panel.getByText("Used in GW4")).toBeVisible();
  await expect(panel.getByText("Used in GW6")).toBeVisible();
  await expect(panel.getByText("Used in GW9")).toBeVisible();
  await expect(page.getByText("No unused chip suits this Gameweek.")).toBeVisible();

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expectNoSeriousA11yIssues(page);
      const geometry = await page.evaluate(() => {
        const bounds = [...document.querySelectorAll(".chip-item")].map((item) => {
          const rect = item.getBoundingClientRect();
          return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom };
        });
        const overlap = bounds.some((a, i) => bounds.slice(i + 1).some((b) =>
          a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top
        ));
        return {
          overflow: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) - document.documentElement.clientWidth,
          overlap,
        };
      });
      expect(geometry.overflow).toBeLessThanOrEqual(0);
      expect(geometry.overlap).toBe(false);
      await page.screenshot({ path: `${directory}/chips-${theme}-${width}.png`, fullPage: true });
    }
  }
});

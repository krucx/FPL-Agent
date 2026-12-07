import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("button hierarchy stays visible, accessible, and responsive in both themes", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/polish-q6", { recursive: true });
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: {
    run_id: "button-hierarchy", status: "done", started_at: "2026-12-04T12:00:00Z", gameweek: 14,
    plan: null, rules: null, explanation: null, notices: [], lessons_applied: [], failure: null,
    llm_calls: 0, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60, approved: false, swipes: [], shortlist: [
      { player_id: 901, name: "Alex Star", team: "ARS", position: 3, price: 7.2, form: 5.1, xgi: 3.2, availability: "Available", reason: "Strong fixtures.", category: "transfer", fixtures: [] },
    ],
  } }));
  await page.route("**/api/runs", (route) => route.request().method() === "GET" ? route.fulfill({ json: [] }) : route.fulfill({ json: { run_id: "started" } }));

  const expectAtMostOnePrimary = async (screen: import("@playwright/test").Locator) => {
    expect(await screen.locator(".button-primary:visible").count()).toBeLessThanOrEqual(1);
  };
  await page.goto("/?stage=plan");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  await expectAtMostOnePrimary(page.locator("main"));

  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Approve the Plan" })).toBeVisible();
  await expectAtMostOnePrimary(page.locator("main"));

  await page.goto("/swipe");
  await expect(page.getByRole("heading", { name: "Shortlist" })).toBeVisible();
  await expectAtMostOnePrimary(page.locator("main"));

  for (const path of ["/?stage=data", "/?stage=retrospective", "/?gw=12&stage=runs", "/settings/strategy", "/settings/bets"]) {
    await page.goto(path);
    await expect(page.locator(".page-content")).toBeVisible();
    await expectAtMostOnePrimary(page.locator(".page-content"));
  }
  await page.goto("/settings/bets");
  await page.getByRole("button", { name: "Add a player" }).click();
  const dialog = page.getByRole("dialog", { name: "Add a Conviction bet" });
  await expect(dialog).toBeVisible();
  await expectAtMostOnePrimary(dialog);
  await page.goto("/?stage=plan");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const shortlist = page.getByRole("link", { name: "Back to Shortlist" });
      const approve = page.getByRole("button", { name: "Approve", exact: true });
      await expect(shortlist).toHaveClass(/button-secondary/);
      await expect(approve).toHaveClass(/button-primary/);
      await expectNoSeriousA11yIssues(page);
      if (width === 390) {
        const { client, scroll } = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }));
        expect(scroll).toBeLessThanOrEqual(client);
      }
      await page.screenshot({ path: `../docs/screenshots/ui/polish-q6/gameweek-${theme}-${width}.png`, fullPage: true });
    }
  }
});

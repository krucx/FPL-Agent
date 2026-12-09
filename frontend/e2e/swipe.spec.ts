import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

const run = {
  run_id: "swipe-e2e", status: "paused", plan: null, swipes: [], shortlist: [
    { player_id: 901, name: "Alexandria Very Long Player Name", team: "ARS", position: 3, price: 15.0, form: 5.1, xgi: 3.2, availability: "Available", reason: "Strong form; favourable fixtures.", category: "transfer", label: "Picked by code", photo_url: null, badge_url: null, fixtures: [{ opponent: "CHE", difficulty: 3, home: true }, { opponent: "BUR", difficulty: 2, home: false }] },
    { player_id: 902, name: "Ben Bench", team: "LIV", position: 2, price: 5, form: 1, xgi: 0.2, availability: "Available", reason: "Consider starting him.", category: "bench", label: "Picked by code", fixtures: [] },
  ],
};

test("swipe is keyboard accessible, checkpointed, responsive, and captures P7 screens", async ({ page }) => {
  const saved: unknown[] = [];
  await page.route("**/api/players", (route) => route.fulfill({ json: { players: Array.from({ length: 700 }, (_, i) => ({ id: i < 2 ? 901 + i : 2000 + i, web_name: `Player ${i}`, full_name: `Player ${i}`, club_name: "Arsenal", club_code: "ARS", position: "Midfielder", price: 5, availability: "Available", photo_url: `/assets/players/${i + 1}.png`, badge_url: "/assets/clubs/1.png" })) } }));
  await page.route("**/assets/{players,clubs}/**", (route) => route.fulfill({ status: 200, contentType: "image/png", body: readFileSync("../backend/tests/fixtures/tiny.png") }));
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: run }));
  await page.route("**/api/workflow/progress", (route) => route.fulfill({ json: [{
    run_id: run.run_id, gameweek: 14, stage: "Swipes", status: "waiting", attempt: 1,
    detail: "Review the Shortlist or continue to Plan.", completed_tasks: ["Prepared Shortlist"],
    percent: null, estimate: null,
  }] }));
  await page.route("**/api/runs/swipe-e2e/swipes", async (route) => {
    const body = route.request().postDataJSON() as { reactions: unknown[] }; saved.push(body);
    await route.fulfill({ json: { ...run, swipes: body.reactions } });
  });
  await page.route("**/api/runs/swipe-e2e/continue", (route) => route.fulfill({ json: { ...run, plan: {} } }));
  await page.goto("/swipe");
  await expect(page.getByRole("heading", { name: "Shortlist" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Paused at Swipes" })).toBeVisible();
  await expect(page.getByText("£15.0m")).toBeVisible();
  await expect(page.locator(".swipe-stamp")).toHaveCount(0);
  await expect(page.locator(".swipe-card").getByText("Picked by code")).toBeVisible();
  const card = page.locator(".swipe-card");
  await card.scrollIntoViewIfNeeded();
  const cardHeightBefore = await card.evaluate((element) => (element as HTMLElement).offsetHeight);
  const cardBox = (await card.boundingBox())!;
  await page.mouse.move(cardBox.x + cardBox.width / 2, cardBox.y + cardBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(cardBox.x + cardBox.width / 2 + 30, cardBox.y + cardBox.height / 2);
  await expect(page.locator(".swipe-stamp")).toHaveText("Accept");
  await expect(page.getByText("£15.0m")).toBeVisible();
  await page.mouse.move(cardBox.x + cardBox.width / 2, cardBox.y + cardBox.height / 2);
  await page.mouse.up();
  await expect(page.locator(".swipe-stamp")).toHaveCount(0);
  expect(await card.evaluate((element) => (element as HTMLElement).offsetHeight)).toBe(cardHeightBefore);
  await expect(page.locator(".swipe-player img:not(.player-badge)")).toHaveAttribute("src", "/assets/players/1.png");
  const swipeSaved = page.waitForResponse((response) => response.url().endsWith("/api/runs/swipe-e2e/swipes") && response.request().method() === "PUT");
  await page.getByRole("button", { name: "Accept →" }).focus();
  await page.keyboard.press("ArrowRight");
  await swipeSaved;
  await expect(page.getByRole("heading", { name: "Should he start?" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Swipes stage" }).getByRole("status")).toContainText("Accept saved, undo?");
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByRole("heading", { name: "Shortlist" })).toBeVisible();
  await expect(page.getByText("£15.0m")).toBeVisible();
  expect(saved.at(-1)).toEqual({ reactions: [{ player_id: 901, kind: "accept" }] });
  await expectNoSeriousA11yIssues(page);
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      if (width === 390) expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `../docs/screenshots/ui/polish-p7/swipe-${theme}-${width}.png`, fullPage: true });
    }
  }
});

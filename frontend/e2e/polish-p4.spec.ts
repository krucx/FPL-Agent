import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";
import { review, p } from "../src/review/fixtures";

const currentXI = [
  p(100, "Raya", "GK"),
  p(101, "Saliba", "DEF"), p(102, "Gabriel", "DEF"), p(103, "White", "DEF"), p(104, "Timber", "DEF"), p(105, "Kiwior", "DEF"),
  p(106, "Saka", "MID", { price: 100 }), p(107, "Rice", "MID"), p(108, "Odegaard", "MID"), p(109, "Martinelli", "MID"),
  p(110, "Haaland", "FWD"),
];
const incoming = p(115, "Palmer", "MID", { price: 105, projected_points: 7.7 });
const screenshotReview = {
  ...review,
  current_team: {
    xi: currentXI,
    bench: [p(111, "Flekken", "GK"), p(112, "Lewis", "DEF"), p(113, "Gordon", "MID"), p(114, "Watkins", "FWD")],
    captain: 110, vice_captain: 106, bank: 5, free_transfers: 1,
  },
  plan: {
    ...review.plan,
    transfers: [{ out: currentXI[6]!, in: incoming, points_diff: 3.5 }],
    xi: currentXI.map((player) => player.id === 106 ? incoming : player),
    bench: [p(111, "Flekken", "GK"), p(112, "Lewis", "DEF"), p(113, "Gordon", "MID"), p(114, "Watkins", "FWD")],
    captain: currentXI[10]!, vice_captain: incoming,
    bank_after: 0, hit_cost: 0, hits: 0,
    projected_points: 61.3, keep_points: 57.8, net_gain: 3.5, warnings: [],
  },
};

test("team comparison updates after a swap, works by keyboard, and has accessible desktop and phone views", async ({ page }) => {
  await page.goto("/");
  const retry = page.getByRole("button", { name: "Retry" });
  if (await retry.isVisible().catch(() => false)) {
    await retry.click();
  }
  const comparison = page.getByRole("button", { name: "Team comparison" });
  await comparison.focus();
  await page.keyboard.press("Enter");
  await expect(comparison).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("Enter");
  const current = page.getByRole("region", { name: "Current team" });
  const proposed = page.getByRole("region", { name: "Proposed team" });
  await expect(current).toBeVisible();
  await expect(proposed).toBeVisible();
  const playerOut = await current.locator(".card strong").last().innerText();
  const proposedBeforeSwap = await proposed.locator(".card strong").allTextContents();
  await page.getByText("Edit this Plan").click();
  const out = page.getByRole("combobox", { name: "Swap out" });
  await out.fill(playerOut);
  await page.getByRole("option", { name: new RegExp(playerOut) }).click();
  const incoming = page.getByRole("combobox", { name: "Swap in" });
  await incoming.fill("FWD");
  await page.locator('[role="option"]:not([aria-disabled="true"])').first().click();
  await page.getByRole("button", { name: /Re-optimise with this swap/ }).click();
  await expect.poll(() => proposed.locator(".card strong").allTextContents()).not.toEqual(proposedBeforeSwap);
  await expect(proposed.getByText(playerOut, { exact: true })).toHaveCount(0);
  await expect(current.getByText(playerOut, { exact: true })).toBeVisible();
  await expectNoSeriousA11yIssues(page);

});

test("keeps each position in one row and captures a positive one-transfer comparison", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/polish-p4", { recursive: true });
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  await expect(page.locator(".plan-transfer-gain")).toContainText("+3.5 points over");
  await expect(page.getByText("No hit", { exact: true })).toBeVisible();
  const current = page.getByRole("region", { name: "Current team" });
  const proposed = page.getByRole("region", { name: "Proposed team" });

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      for (const pitch of [current, proposed]) {
        expect(await pitch.locator(".line").nth(1).locator(":scope > li").count()).toBe(5);
        const pitchBounds = await pitch.locator(".pitch").boundingBox();
        expect(pitchBounds).not.toBeNull();
        const lines = pitch.locator(".line");
        for (let rowIndex = 0; rowIndex < await lines.count(); rowIndex += 1) {
          const players = lines.nth(rowIndex).locator(":scope > li");
          const boxes = await players.evaluateAll((elements) => elements.map((element) => {
            const { top, left, right } = element.getBoundingClientRect();
            return { top, left, right };
          }));
          expect(boxes.length).toBeLessThanOrEqual(5);
          expect(boxes.every((box) => Math.abs(box.top - boxes[0]!.top) < 1)).toBe(true);
          expect(boxes.every((box) => box.left >= pitchBounds!.x && box.right <= pitchBounds!.x + pitchBounds!.width)).toBe(true);
        }
      }
      if (width === 390) {
        const sizes = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
        expect(sizes.scroll).toBeLessThanOrEqual(sizes.client);
      }
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `../docs/screenshots/ui/polish-p4/team-comparison-${theme}-${width}.png`, fullPage: true });
    }
  }
});

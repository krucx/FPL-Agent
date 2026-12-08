import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screenshots stay local (docs/screenshots is not committed).
const SHOTS = "../docs/screenshots/ui/178";
const REASONS = ["Saka price changed from 10.0m to 9.9m", "Palmer's availability changed in FPL's data"];

async function checkEveryLayout(page: Page, name: string) {
  mkdirSync(SHOTS, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expectNoSeriousA11yIssues(page);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `horizontal overflow on ${name} at ${width} px (${theme})`).toBeLessThanOrEqual(0);
      await page.screenshot({ path: `${SHOTS}/${name}-${theme}-${width}.png`, fullPage: true });
    }
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

const applyState = {
  plan_id: "plan1", gameweek: 14, phase: "approved", approved_at: "2026-12-04T12:05:00Z", chip: null,
  changes: {
    transfers: [{ out: { id: 1, name: "Saka", price: 100 }, in: { id: 2, name: "Palmer", price: 105 } }],
    xi: [{ id: 2, name: "Palmer" }], bench: [{ id: 4, name: "Dubravka" }],
    captain: { id: 2, name: "Palmer" }, vice_captain: { id: 4, name: "Dubravka" }, hit_cost: 0, bank_after: 5,
  },
  checklist: { fpl_url: "https://fantasy.premierleague.com/transfers", steps: [{ n: 1, text: "Make the transfer" }], done: [] },
  outcome: null, dry_run: false, transfers_write_verified: true, valid: true, reasons: [],
};

test("Approval lists what changed on FPL since the Plan was prepared", async ({ page }) => {
  await page.route("**/api/plans/*/check", (route) => route.fulfill({ json: { valid: true, plan_changed: false, reasons: REASONS } }));
  await page.goto("/?stage=approval");
  const found = page.getByRole("status", { name: "FPL changes since this Plan was prepared" });
  await expect(found.getByText(REASONS[0])).toBeVisible();
  await checkEveryLayout(page, "approval-differences");
});

test("Apply shows differences found by its check, and what to do when FPL cannot be read", async ({ page }) => {
  await page.route("**/api/apply", (route) => route.fulfill({ json: applyState }));
  await page.route("**/api/apply/recheck", (route) => route.fulfill({ json: { ...applyState, valid: false, reasons: REASONS } }));
  await page.goto("/?stage=apply");
  await expect(page.getByText(REASONS[0])).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "I confirm writing these changes to my FPL team" })).toBeDisabled();
  await checkEveryLayout(page, "apply-differences");

  await page.route("**/api/apply/recheck", (route) => route.fulfill({ status: 503, json: { detail: "FPL is limiting requests, so the Plan could not be checked. Nothing was changed. Check that the FPL website is up, wait a few minutes, then try again." } }));
  await page.reload();
  await expect(page.getByRole("button", { name: "Check for changes again" })).toBeVisible();
  await checkEveryLayout(page, "apply-fpl-unavailable");
});

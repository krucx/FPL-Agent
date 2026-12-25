import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";
import { p } from "../src/review/fixtures";
import type { Review } from "../src/review/types";

test("a saved over-budget Plan explains why Approval is disabled until Bank after reaches zero", async ({ page, request }) => {
  test.setTimeout(60_000);
  const fixture: Review = await (await request.get("/api/review")).json();
  const out = fixture.current_team.xi.find((player) => player.position === "MID")!;
  const [captain, vice] = fixture.current_team.xi.filter((player) => player.id !== out.id);
  const current = { ...fixture.current_team, bank: 8, captain: captain.id, vice_captain: vice.id };
  const makePlan = (id: string, buyPrice: number, bankAfter: number, edited: boolean) => {
    const incoming = p(1000, "Palmer", "MID", { price: buyPrice, club: "CHE" });
    return {
      ...fixture.plan, id, bank_after: bankAfter, edited_by_owner: edited, chip: null, captain, vice_captain: vice,
      xi: current.xi.map((player) => player.id === out.id ? incoming : player),
      bench: current.bench, transfers: [{ out, in: incoming, points_diff: 3.5 }],
    };
  };
  // The review API already has the owner's draft when the browser opens the Plan.
  let saved = makePlan("over-budget", out.price + 23, -15, true);
  await page.route("**/api/review", (route) => route.fulfill({ json: { ...fixture, current_team: current, plan: saved } }));
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: {
    run_id: "budget-run", status: "done", gameweek: fixture.gameweek, started_at: "2026-12-04T12:00:00Z",
    plan: {}, approved: false, swipes: [], shortlist: [],
  } }));
  await page.route("**/api/plans/over-budget/edit", (route) => {
    expect(route.request().postDataJSON()).toEqual({ reset: true });
    saved = makePlan("balanced", out.price + 8, 0, false);
    return route.fulfill({ json: saved });
  });

  const reason = "£1.5m over budget: replace players to free at least £1.5m";
  const approve = page.getByRole("button", { name: "Approve", exact: true });
  const alert = page.getByRole("alert").filter({ hasText: reason });
  const currentPitch = page.getByRole("region", { name: "Current team" });
  const proposedPitch = page.getByRole("region", { name: "Proposed team" });
  const currentLine = "Bank £0.8m";
  const proposedLine = "Bank after −£1.5m";
  const stats = page.getByRole("region", { name: "Proposed Plan" });

  await page.goto("/?stage=plan");
  await expect(alert).toHaveText(reason);
  await page.goto("/settings/strategy");
  await page.goto("/?stage=approval");
  await expect(page.getByText(reason, { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirm approval" })).toHaveCount(0);
  await page.getByRole("button", { name: "Back to Plan" }).click();
  await expect(approve).toBeDisabled();
  await expect(approve).toHaveAccessibleDescription(reason);
  await expect(stats.getByText("−£1.5m", { exact: true })).toBeVisible();

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(alert).toBeVisible();
      if (width === 390) {
        const toggle = page.getByRole("group", { name: "Team view" });
        const currentButton = toggle.getByRole("button", { name: "Current" });
        const proposedButton = toggle.getByRole("button", { name: "Proposed" });
        await expect(toggle.getByText(currentLine, { exact: true })).toBeVisible();
        await expect(toggle.getByText(proposedLine, { exact: true })).toBeVisible();
        await expect(currentButton).toHaveAccessibleDescription(currentLine);
        await expect(proposedButton).toHaveAccessibleDescription(proposedLine);
        await currentButton.click();
        await expect(currentPitch.getByText(currentLine, { exact: true })).toBeVisible();
        await expect(proposedPitch).toBeHidden();
        await proposedButton.click();
        await expect(currentPitch).toBeHidden();
      } else {
        await expect(currentPitch.getByText(currentLine, { exact: true })).toBeVisible();
      }
      const bank = proposedPitch.getByText(proposedLine, { exact: true });
      await expect(bank).toBeVisible();
      await expect(bank).toHaveCSS("color", theme === "light" ? "rgb(161, 27, 27)" : "rgb(255, 180, 171)");
      await expectNoSeriousA11yIssues(page);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await page.screenshot({ path: `../docs/screenshots/ui/224/plan-${theme}-${width}.png`, fullPage: true });
    }
  }

  await stats.getByRole("button", { name: "Reset to the agent's Plan" }).click();
  await expect(alert).toHaveCount(0);
  await expect(proposedPitch.getByText("Bank after £0.0m", { exact: true })).toBeVisible();
  await expect(approve).toBeEnabled();
  await approve.click();
  await expect(page.getByRole("button", { name: "Confirm approval" })).toBeEnabled();
});

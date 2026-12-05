import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("choose a chip, make an edit, return to the Plan and approve with separate chip confirmation", async ({ page }) => {
  const directory = "../docs/screenshots/ui/round3-117";
  mkdirSync(directory, { recursive: true });
  type PlanShape = {
    id: string; chip: string | null; edited_by_owner?: boolean;
    projected_points: number; hit_cost: number;
    captain: { id: number }; vice_captain: { id: number };
    xi: { id: number }[]; bench: { id: number }[];
    [key: string]: unknown;
  };
  let plan: PlanShape | undefined;
  let approveBody: unknown;
  let manualEdit: unknown;

  await page.route("**/api/review", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    plan = body.plan;
    body.chips = {
      slots: [{ name: "wildcard", label: "Wildcard", start: 1, stop: 19, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "wildcard", supported: true }],
      advice: [{ name: "wildcard", label: "Wildcard", action: "hold", gameweek: 14, value: 0, window_start: 1, window_stop: 19, reason: "The agent advises holding Wildcard for a stronger projected-value Gameweek." }],
      recommended: null,
      warnings: [],
      schedule: [{ name: "wildcard", label: "Wildcard", gameweek: 15, value: 0, reason: "Projected value is 0.0 in Gameweek 15; hold this chip until a Gameweek has positive projected value.", provisional: false, use_it_or_lose_it: false, window_start: 1, window_stop: 19 }],
      verdict: { action: "hold", reason: "The agent advises holding Wildcard for a stronger projected-value Gameweek." },
    };
    await route.fulfill({ response, json: body });
  });
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: {
    run_id: "chip-choice-run", status: "done", started_at: "2026-12-04T12:00:00Z", gameweek: 14,
    plan: { transfers: [] }, rules: null, explanation: null, notices: [], lessons_applied: [],
    failure: null, llm_calls: 0, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60, approved: false,
  } }));
  await page.route("**/api/runs", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/plans/*/edit", async (route) => {
    const edit = route.request().postDataJSON() as Record<string, unknown>;
    manualEdit = edit;
    if (!plan) throw new Error("Review response was not loaded before the Plan edit");
    if ("chip" in edit) {
      plan = { ...plan, id: "chip-choice-plan", chip: edit.chip as string | null, edited_by_owner: true, chip_comparison: { projected_points_without_chip: plan.projected_points, hit_cost_without_chip: plan.hit_cost, projected_difference: 0 } };
    }
    if (typeof edit.captain === "number") {
      const captain = [...plan.xi, ...plan.bench].find((player) => player.id === edit.captain);
      if (captain) plan = { ...plan, id: "chip-choice-plan-edited", captain };
    }
    await route.fulfill({ json: plan });
  });
  await page.route("**/api/plans/*/check", (route) => route.fulfill({ json: { valid: true, reasons: [] } }));
  await page.route("**/api/plans/*/approve", async (route) => {
    approveBody = route.request().postDataJSON();
    await route.fulfill({ json: { approved: true, checklist: { fpl_url: "https://fantasy.premierleague.com/transfers", steps: [{ n: 1, text: "Open FPL" }] } } });
  });

  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expectNoSeriousA11yIssues(page);
      const overflow = await page.evaluate(() => Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(0);
      await page.screenshot({ path: `${directory}/no-chip-${theme}-${width}.png`, fullPage: true });
    }
  }

  const selector = page.getByRole("combobox", { name: "Choose a chip to play" });
  await selector.focus();
  await expect(selector).toBeFocused();
  await selector.selectOption("wildcard");
  await expect(page.getByRole("heading", { name: "Play Wildcard" })).toBeVisible();
  await expect(page.getByText(/Agent advice — Hold: The agent advises holding Wildcard/)).toBeVisible();
  await expect(page.getByText("0.0 projected points vs no chip")).toBeVisible();
  await expect.poll(() => manualEdit).toEqual({ chip: "wildcard" });

  await page.setViewportSize({ width: 1280, height: 900 });
  const proposed = page.getByRole("region", { name: "Proposed team" });
  const captainBadge = proposed.getByRole("button", { name: "Pick up captain badge" });
  const currentCaptain = plan!.captain.id;
  const newCaptain = plan!.xi.find((player) => player.id !== currentCaptain && player.id !== plan!.vice_captain.id)!.id;
  await captainBadge.click();
  await proposed.locator(`[data-testid="player-${newCaptain}"]`).click();
  await expect.poll(() => manualEdit).toEqual({ captain: newCaptain });

  await page.getByRole("link", { name: "History" }).click();
  await expect(page).toHaveURL(/\/history$/);
  await page.getByRole("link", { name: "This Gameweek" }).click();
  await expect(page.getByRole("heading", { name: "Play Wildcard" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Proposed team" }).locator(`[data-testid="player-${newCaptain}"]`).getByTitle("Captain")).toBeVisible();

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expectNoSeriousA11yIssues(page);
      const overflow = await page.evaluate(() => Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(0);
      await page.screenshot({ path: `${directory}/with-chip-${theme}-${width}.png`, fullPage: true });
    }
  }

  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Chip: Wildcard", { exact: false })).toBeVisible();
  const confirmation = page.getByRole("checkbox", { name: /play Wildcard/ });
  await expect(confirmation).not.toBeChecked();
  await confirmation.check();
  await page.getByRole("button", { name: "Confirm approval" }).click();
  await expect(page.getByRole("region", { name: "Manual checklist" })).toBeVisible();
  expect(approveBody).toEqual({ play_chip: true });
});

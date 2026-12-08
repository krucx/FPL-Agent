import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screens refresh quietly in the background (#179); a read still routed when a test ends is dropped.
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); });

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
  // The edits below are faked, so the faked server returns the edited Plan on later reads.
  let edited: PlanShape | undefined;
  let approveBody: unknown;
  let manualEdit: unknown;
  let approved = false;

  await page.route("**/api/review", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    if (edited) body.plan = edited;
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
    failure: null, llm_calls: 0, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60, approved,
    apply_outcome: approved ? { plan_id: "plan", phase: "approved" } : null,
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
    edited = plan;
    await route.fulfill({ json: plan });
  });
  await page.route("**/api/plans/*/approve", async (route) => {
    approveBody = route.request().postDataJSON();
    approved = true;
    // Approval answers with the Apply state, which the Apply stage then shows from the cache.
    const approvedPlan = plan!;
    await route.fulfill({ json: {
      plan_id: "plan", gameweek: 14, phase: "approved", approved_at: "2026-12-04T12:05:00Z", chip: { name: "wildcard", label: "Wildcard" },
      changes: { transfers: [], xi: approvedPlan.xi, bench: approvedPlan.bench, captain: approvedPlan.captain, vice_captain: approvedPlan.vice_captain, hit_cost: approvedPlan.hit_cost, bank_after: 0 },
      checklist: { fpl_url: "https://fantasy.premierleague.com/transfers", steps: [], done: [] },
      outcome: null, dry_run: true, transfers_write_verified: false, valid: true, reasons: [],
    } });
  });

  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/?stage=plan");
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
  await expect(page.getByText("You chose Wildcard; the agent advises holding it.")).toBeVisible();
  await expect(page.getByText(/Wildcard rebuilt the squad with/)).toBeVisible();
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

  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page).toHaveURL(/\/settings\/strategy$/);
  await page.getByRole("link", { name: "Workflow" }).click();
  await page.getByRole("navigation", { name: "Gameweek stages" }).getByRole("link", { name: /^Plan/ }).click();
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
  const confirmation = page.getByRole("checkbox", { name: /playing Wildcard/ });
  await expect(confirmation).not.toBeChecked();
  await expect(page.getByRole("button", { name: "Confirm approval" })).toBeDisabled();
  await confirmation.check();
  await page.getByRole("button", { name: "Confirm approval" }).click();
  await expect(page.getByRole("region", { name: "Apply stage" })).toBeVisible();
  expect(approveBody).toEqual({ play_chip: true });
});

test("compact pitch badges stay separate at desktop, tablet and phone widths", async ({ page }) => {
  const directory = "../docs/screenshots/ui/round3-117";
  mkdirSync(directory, { recursive: true });
  let captainId = 0;
  await page.route("**/api/review", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    captainId = body.plan.captain.id;
    const makeDoubtful = (player: { id: number; [key: string]: unknown }) => player.id === captainId ? { ...player, status: "d", chance: 75, news: "Knock" } : player;
    const promoted = body.current_team.bench.find((player: { id: number; position: string }) => body.plan.bench.some((benchPlayer: { id: number }) => benchPlayer.id === player.id) && player.id !== captainId);
    const replaced = promoted && body.plan.xi.find((player: { id: number; position: string }) => player.position === promoted.position && player.id !== captainId);
    if (promoted && replaced) {
      body.plan.xi = body.plan.xi.map((player: { id: number }) => player.id === replaced.id ? promoted : player);
      body.plan.bench = body.plan.bench.map((player: { id: number }) => player.id === promoted.id ? replaced : player);
    }
    body.current_team.xi = body.current_team.xi.map(makeDoubtful);
    body.plan.xi = body.plan.xi.map(makeDoubtful);
    body.plan.captain = makeDoubtful(body.plan.captain);
    await route.fulfill({ response, json: body });
  });
  await page.goto("/?stage=plan");
  const proposed = page.getByRole("region", { name: "Proposed team" });
  await expect(proposed).toBeVisible();
  const captainCard = proposed.locator(`[data-testid="player-${captainId}"]`);
  await expect(captainCard.getByRole("img", { name: "Doubtful, 75% chance of playing" })).toBeVisible();
  await expect(captainCard.getByRole("button", { name: "Pick up captain badge" })).toHaveAttribute("title", "Captain");
  await expect(proposed.getByRole("img", { name: "From bench", exact: true })).toBeVisible();
  const legend = page.getByRole("list", { name: "Team change legend" });
  for (const name of ["In", "Out", "From bench", "Captain", "Vice-captain"]) {
    await expect(legend.getByRole("img", { name, exact: true })).toBeVisible();
  }

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      const cards = proposed.locator(".card:not(.add-player-slot)");
      const heights = await cards.evaluateAll((elements) => elements.map((element) => element.getBoundingClientRect().height));
      expect(heights.length).toBeGreaterThanOrEqual(15);
      expect(heights.every((height) => Math.abs(height - heights[0]!) < 1)).toBe(true);
      expect(heights[0]).toBeLessThanOrEqual(76);
      const contentGeometry = await cards.evaluateAll((elements) => elements.map((card) => {
        const cardRect = card.getBoundingClientRect();
        const content = [...card.querySelectorAll<HTMLElement>(".player-avatar, .player-title strong, .card-key-info, .bench-order")];
        const contentRects = content.map((element) => element.getBoundingClientRect());
        const contentTop = Math.min(...contentRects.map((rect) => rect.top));
        const contentBottom = Math.max(...contentRects.map((rect) => rect.bottom));
        const icons = [...card.querySelectorAll<HTMLElement>(".card-corner-icon")].map((element) => {
          const rect = element.getBoundingClientRect();
          return { name: element.getAttribute("title") || element.getAttribute("aria-label"), x: rect.x, y: rect.y, right: rect.right, bottom: rect.bottom };
        });
        const pieces = content.map((element) => {
          const rect = element.getBoundingClientRect();
          return { name: element.className || element.textContent?.trim(), x: rect.x, y: rect.y, right: rect.right, bottom: rect.bottom };
        });
        return {
          card: { x: cardRect.x, y: cardRect.y, right: cardRect.right, bottom: cardRect.bottom, height: cardRect.height },
          contentTop,
          contentBottom,
          contentHeight: contentBottom - contentTop,
          icons,
          pieces,
        };
      }));
      for (const { card, contentTop, contentBottom, contentHeight, icons, pieces } of contentGeometry) {
        expect(contentHeight, JSON.stringify({ card, contentHeight })).toBeLessThanOrEqual(card.height);
        expect(card.height - contentHeight, JSON.stringify({ card, contentHeight })).toBeLessThanOrEqual(20);
        expect(contentTop).toBeGreaterThanOrEqual(card.y);
        expect(contentBottom).toBeLessThanOrEqual(card.bottom);
        for (const icon of icons) for (const piece of pieces) {
          const overlaps = icon.x < piece.right && icon.right > piece.x && icon.y < piece.bottom && icon.bottom > piece.y;
          expect(overlaps, JSON.stringify({ icon, piece, card })).toBe(false);
        }
        for (const icon of icons) {
          if (["In", "Out", "From bench"].includes(icon.name ?? "")) {
            expect(icon.x).toBeLessThan(card.x);
            expect(icon.y).toBeLessThan(card.y);
          } else if (["Captain", "Vice-captain"].includes(icon.name ?? "")) {
            expect(icon.right).toBeGreaterThan(card.right);
            expect(icon.y).toBeLessThan(card.y);
          } else {
            expect(icon.right).toBeGreaterThan(card.right);
            expect(icon.bottom).toBeGreaterThan(card.bottom);
          }
        }
      }
      const captainBox = await captainCard.boundingBox();
      const captainBadgeBox = await captainCard.getByRole("button", { name: "Pick up captain badge" }).boundingBox();
      const warning = captainCard.getByRole("img", { name: "Doubtful, 75% chance of playing" });
      const warningBox = await warning.boundingBox();
      expect(captainBox && captainBadgeBox && warningBox).toBeTruthy();
      expect(captainBadgeBox!.x + captainBadgeBox!.width).toBeGreaterThan(captainBox!.x + captainBox!.width - 8);
      expect(captainBadgeBox!.x + captainBadgeBox!.width).toBeGreaterThan(captainBox!.x + captainBox!.width);
      expect(captainBadgeBox!.y).toBeLessThan(captainBox!.y + 8);
      expect(captainBadgeBox!.y).toBeLessThan(warningBox!.y);
      expect(warningBox!.x + warningBox!.width).toBeGreaterThan(captainBox!.x + captainBox!.width);
      expect(warningBox!.y + warningBox!.height).toBeGreaterThan(captainBox!.y + captainBox!.height);
      const markers = await proposed.locator(".card-corner-icon").evaluateAll((elements) => elements.map((element) => {
        const { x, y, width: w, height: h } = element.getBoundingClientRect();
        return { x, y, right: x + w, bottom: y + h, card: element.closest(".card")!.getBoundingClientRect().toJSON() };
      }));
      for (let i = 0; i < markers.length; i += 1) for (let j = i + 1; j < markers.length; j += 1) {
        if (markers[i]!.card.x !== markers[j]!.card.x || markers[i]!.card.y !== markers[j]!.card.y) continue;
        const overlaps = markers[i]!.x < markers[j]!.right && markers[i]!.right > markers[j]!.x && markers[i]!.y < markers[j]!.bottom && markers[i]!.bottom > markers[j]!.y;
        expect(overlaps, JSON.stringify({ first: markers[i], second: markers[j] })).toBe(false);
      }
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `${directory}/compact-pitch-${theme}-${width}.png`, fullPage: true });
    }
  }
});

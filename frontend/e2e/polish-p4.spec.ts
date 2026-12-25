import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";
import { review, p } from "../src/review/fixtures";

// Screens refresh quietly in the background (#179); a read still routed when a test ends is dropped.
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); });

const currentXI = [
  p(100, "Raya", "GK"),
  p(101, "Saliba", "DEF"), p(102, "Gabriel", "DEF", { price: 150, current_price: 153 }), p(103, "White", "DEF"), p(104, "Timber", "DEF"), p(105, "Kiwior", "DEF"),
  p(106, "Saka", "MID", { price: 100, current_price: 102 }), p(107, "Rice", "MID"), p(108, "Odegaard", "MID"), p(109, "Martinelli", "MID"),
  p(110, "Haaland", "FWD"),
];
const incoming = p(115, "Palmer", "MID", { price: 105, current_price: 105, projected_points: 7.7 });
const currentBench = [p(111, "Flekken", "GK"), p(112, "Lewis", "DEF"), p(113, "Gordon", "MID"), p(114, "Watkins", "FWD")];
const swapIn = p(116, "Bowen", "MID", { price: 55, projected_points: 6.8 });
const unaffordable = p(117, "Expensive MID", "MID", { price: 120 });
// Spread the squad over clubs so the 3-per-club limit does not hide every candidate.
const clubFor = (id: number) => ["ARS", "MCI", "LIV", "CHE", "TOT", "NEW"][id % 6]!;
[...currentXI, ...currentBench, incoming].forEach((player) => { player.club = clubFor(player.id); });
swapIn.club = "WHU"; unaffordable.club = "WHU";
const fixturePlayers = [...currentXI, ...currentBench, incoming, swapIn, unaffordable];
const searchIndex = {
  gameweek: 14,
  snapshot_time: "2026-12-04T11:00:00Z",
  players: fixturePlayers.map((player) => ({
    id: player.id,
    web_name: player.name,
    full_name: player.name,
    club_name: player.club,
    club_code: player.club,
    position: ({ GK: "Goalkeeper", DEF: "Defender", MID: "Midfielder", FWD: "Forward" } as const)[player.position],
    price: (player.current_price ?? player.price) / 10,
    availability: "Available",
    photo_url: null,
    badge_url: null,
    projected_points: player.projected_points,
  })),
};
const screenshotReview = {
  ...review,
  current_team: {
    xi: currentXI,
    bench: currentBench,
    captain: 110, vice_captain: 106, bank: 5, free_transfers: 1,
  },
  plan: {
    ...review.plan,
    transfers: [{ out: currentXI[6]!, in: incoming, points_diff: 3.5 }],
    xi: currentXI.map((player) => player.id === 106 ? incoming : player),
    bench: currentBench,
    captain: currentXI[10]!, vice_captain: incoming,
    bank_after: 0, hit_cost: 0, hits: 0,
    projected_points: 61.3, keep_points: 57.8, net_gain: 3.5, warnings: [],
    lineup_limits: { size: 11, positions: { 1: { minimum: 1, maximum: 1 }, 2: { minimum: 3, maximum: 5 }, 3: { minimum: 2, maximum: 5 }, 4: { minimum: 1, maximum: 3 } } },
  },
};

test("team comparison updates after a card drag and has accessible desktop and phone views", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.route("**/api/players", (route) => route.fulfill({ json: searchIndex }));
  await page.route("**/api/plans/plan1/edit", async (route) => {
    const { lineup } = route.request().postDataJSON() as { lineup: { out: number; in: number } };
    const out = fixturePlayers.find((player) => player.id === lineup.out)!;
    const inn = fixturePlayers.find((player) => player.id === lineup.in)!;
    const plan = {
      ...screenshotReview.plan,
      id: "plan2",
      xi: screenshotReview.plan.xi.map((player) => player.id === out.id ? inn : player),
      bench: screenshotReview.plan.bench.map((player) => player.id === inn.id ? out : player),
    };
    await route.fulfill({ json: plan });
  });
  // The edit is faked, so the Run the server reports must not still carry an earlier spec's Approval.
  await page.route("**/api/runs/latest", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), approved: false, apply_outcome: null } });
  });
  await page.setViewportSize({ width: 1280, height: 1500 });
  await page.goto("/?stage=plan");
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
  const playerOut = "Rice";
  const proposedBeforeSwap = await proposed.locator(".card strong").allTextContents();
  await proposed.locator('[data-testid="player-107"]').dragTo(proposed.locator('[data-testid="player-113"]'));
  await expect.poll(() => proposed.locator(".card strong").allTextContents()).not.toEqual(proposedBeforeSwap);
  await expect(proposed.locator(".pitch").getByText(playerOut, { exact: true })).toHaveCount(0);
  await expect(proposed.getByText("Gordon", { exact: true })).toBeVisible();
  await expect(proposed.getByRole("list", { name: "Bench" }).getByText(playerOut, { exact: true })).toBeVisible();
  await expect(current.getByText(playerOut, { exact: true })).toBeVisible();
  await expectNoSeriousA11yIssues(page);

});

test("keeps each position in one row and captures a positive one-transfer comparison", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/polish-p4", { recursive: true });
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.goto("/?stage=plan");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  await expect(page.locator(".plan-transfer-gain")).toContainText("+3.5 points over");
  await expect(page.getByText("No hit", { exact: true })).toBeVisible();
  const current = page.getByRole("region", { name: "Current team" });
  const proposed = page.getByRole("region", { name: "Proposed team" });

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      for (const pitch of [current, proposed]) {
        if (width === 390) await page.getByRole("button", { name: pitch === current ? "Current" : "Proposed", exact: true }).click();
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
        if (width === 390 && pitch === current) {
          await page.screenshot({ path: `../docs/screenshots/ui/polish-p4/team-comparison-current-${theme}-${width}.png`, fullPage: true });
        }
      }
      if (width === 390) await page.getByRole("button", { name: "Proposed", exact: true }).click();
      if (width === 390) {
        const sizes = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
        expect(sizes.scroll).toBeLessThanOrEqual(sizes.client);
      }
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `../docs/screenshots/ui/polish-p4/team-comparison-${theme}-${width}.png`, fullPage: true });
    }
  }
});

test("captures drag hints and aligned responsive pitches in both themes", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-100", { recursive: true });
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.route("**/api/players", (route) => route.fulfill({ json: searchIndex }));
  await page.goto("/?stage=plan");
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const proposed = page.getByRole("region", { name: "Proposed team" });
      const current = page.getByRole("region", { name: "Current team" });
      const currentSide = current.locator("xpath=..");
      const proposedSide = proposed.locator("xpath=..");
      if (width >= 768) {
        const currentSideBox = await currentSide.boundingBox();
        const proposedSideBox = await proposedSide.boundingBox();
        expect(Math.abs(currentSideBox!.y - proposedSideBox!.y)).toBeLessThan(1);
        expect(currentSideBox!.x).toBeLessThan(proposedSideBox!.x);
        const currentRows = current.locator(".pitch-row");
        const proposedRows = proposed.locator(".pitch-row");
        for (let row = 0; row < await currentRows.count(); row += 1) {
          const currentBox = await currentRows.nth(row).boundingBox();
          const proposedBox = await proposedRows.nth(row).boundingBox();
          expect(Math.abs(currentBox!.y - proposedBox!.y)).toBeLessThan(1);
        }
        const currentBench = await current.locator(".bench").boundingBox();
        const proposedBench = await proposed.locator(".bench").boundingBox();
        expect(Math.abs(currentBench!.y - proposedBench!.y)).toBeLessThan(1);
      } else {
        await expect(proposed).toBeVisible();
        await expect(current).toBeHidden();
        await page.getByRole("button", { name: "Current", exact: true }).click();
        await expect(current).toBeVisible();
        await expect(current.getByRole("img", { name: "Out" }).first()).toBeVisible();
        await page.getByRole("button", { name: "Proposed", exact: true }).click();
      }
      if (width === 390) await page.getByRole("button", { name: "Current", exact: true }).click();
      await expect(page.getByRole("heading", { name: "Current" })).toHaveAttribute("title", /Drag players to swap/);
      if (width === 390) await page.getByRole("button", { name: "Proposed", exact: true }).click();
      await expect(page.getByRole("heading", { name: "Proposed", exact: true })).toHaveAttribute("title", /Drag players to swap/);
      await expect(page.locator("#pitch-edit-guidance")).toHaveClass(/sr-only/);
      await expect(proposed.locator(".drag-status")).toContainText("Drag or tap a player to swap");
      await expect(proposed.locator(".drag-status")).toContainText("drag C or V to change captain.");
      const hintFits = await proposed.locator(".drag-status").evaluate((element) => element.scrollHeight <= element.clientHeight);
      expect(hintFits).toBe(true);
      await expect(proposed.getByRole("button", { name: "Add player to bench" })).toBeVisible();
      if (width === 390) await expect(proposed.locator(".add-player-plus")).toBeVisible();
      if (width === 390) {
        const sizes = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
        expect(sizes.scroll).toBeLessThanOrEqual(sizes.client);
      }
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `../docs/screenshots/ui/round3-100/pitch-edit-${theme}-${width}.png`, fullPage: true });
      if (width === 1280 || width === 390) {
        await page.evaluate(() => {
          const source = document.querySelector<HTMLElement>('[data-testid="player-115"]')!;
          const target = document.querySelector<HTMLElement>('[data-testid="player-113"]')!;
          const dataTransfer = new DataTransfer();
          source.dispatchEvent(new DragEvent("dragstart", { bubbles: true, dataTransfer }));
          target.dispatchEvent(new DragEvent("dragover", { bubbles: true, cancelable: true, dataTransfer }));
        });
        await expect(proposed.locator('[data-testid="player-113"]')).toHaveClass(/legal-drop/);
        await expect(proposed.locator('[data-testid="player-111"]')).toHaveClass(/illegal-drop/);
        await page.screenshot({ path: `../docs/screenshots/ui/polish-q3/pitch-edit-mid-drag-${theme}-${width}.png`, fullPage: true });
        await proposed.locator('[data-testid="player-113"] .card-action').focus();
        await page.keyboard.press("Escape");
      }
    }
  }
});

test("the replacement modal sends one exact manual transfer", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.route("**/api/players", (route) => route.fulfill({ json: searchIndex }));
  let editBody: unknown;
  await page.route("**/api/plans/plan1/edit", async (route) => { editBody = route.request().postDataJSON(); await route.fulfill({ json: { ...screenshotReview.plan, edited_by_owner: true } }); });
  await page.setViewportSize({ width: 1280, height: 1500 });
  await page.goto("/?stage=plan");
  await page.getByRole("region", { name: "Proposed team" }).locator('[data-testid="player-115"]').dragTo(page.getByRole("region", { name: "Proposed team" }).getByRole("button", { name: "Add player to bench" }));
  const modal = page.getByRole("dialog", { name: "Replace Palmer" });
  const search = modal.getByRole("searchbox", { name: "Search by name" });
  await search.fill("Expensive MID");
  const expensive = modal.getByRole("option", { name: /Expensive MID/ });
  await expect(expensive).toHaveAttribute("aria-disabled", "true");
  await expect(expensive).toContainText("£1.5m over your bank");
  await search.fill("Bowen");
  await modal.getByRole("option", { name: /Bowen/ }).click();
  await expect.poll(() => editBody).toEqual({ transfer: { out: 115, in: 116 } });
});

test("restoring the original player is sent as an exact edit that cancels the transfer", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.route("**/api/players", (route) => route.fulfill({ json: searchIndex }));
  let editBody: unknown;
  await page.route("**/api/plans/plan1/edit", async (route) => { editBody = route.request().postDataJSON(); await route.fulfill({ json: { ...screenshotReview.plan, transfers: [], edited_by_owner: true } }); });
  await page.setViewportSize({ width: 1280, height: 1500 });
  await page.goto("/?stage=plan");
  await page.getByRole("region", { name: "Proposed team" }).locator('[data-testid="player-115"]').dragTo(page.getByRole("region", { name: "Proposed team" }).getByRole("button", { name: "Add player to bench" }));
  const modal = page.getByRole("dialog", { name: "Replace Palmer" });
  const search = modal.getByRole("searchbox", { name: "Search by name" });
  await search.fill("Saka");
  await modal.getByRole("option", { name: /Saka/ }).click();
  await expect.poll(() => editBody).toEqual({ transfer: { out: 115, in: 106 } });
});

test("a bench player can use the Add player slot", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.route("**/api/players", (route) => route.fulfill({ json: searchIndex }));
  let editBody: unknown;
  await page.route("**/api/plans/plan1/edit", async (route) => { editBody = route.request().postDataJSON(); await route.fulfill({ json: { ...screenshotReview.plan, edited_by_owner: true } }); });
  await page.setViewportSize({ width: 1280, height: 1500 });
  await page.goto("/?stage=plan");
  await page.getByRole("region", { name: "Proposed team" }).locator('[data-testid="player-113"]').dragTo(page.getByRole("region", { name: "Proposed team" }).getByRole("button", { name: "Add player to bench" }));
  const modal = page.getByRole("dialog", { name: "Replace Gordon" });
  const search = modal.getByRole("searchbox", { name: "Search by name" });
  await search.fill("Bowen");
  await modal.getByRole("option", { name: /Bowen/ }).click();
  await expect.poll(() => editBody).toEqual({ transfer: { out: 113, in: 116 } });
});

test("captain and vice badges drag to XI players but cannot select the other role holder", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.goto("/?stage=plan");
  const proposed = page.getByRole("region", { name: "Proposed team" });
  let editBody: unknown;
  await page.route("**/api/plans/plan1/edit", async (route) => { editBody = route.request().postDataJSON(); await route.fulfill({ json: { ...screenshotReview.plan, edited_by_owner: true } }); });
  await proposed.getByRole("button", { name: "Pick up captain badge" }).dragTo(proposed.locator('[data-testid="player-108"]'));
  await expect.poll(() => editBody).toEqual({ captain: 108 });
  editBody = undefined;
  await proposed.getByRole("button", { name: "Pick up vice-captain badge" }).dragTo(proposed.locator('[data-testid="player-107"]'));
  await expect.poll(() => editBody).toEqual({ vice_captain: 107 });
  editBody = undefined;
  await proposed.getByRole("button", { name: "Pick up captain badge" }).dragTo(proposed.locator('[data-testid="player-115"]'));
  await expect(editBody).toBeUndefined();
});

test("keyboard pickup and drop announces targets and Escape cancels", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  let editBody: unknown;
  await page.route("**/api/plans/plan1/edit", async (route) => { editBody = route.request().postDataJSON(); await route.fulfill({ json: { ...screenshotReview.plan, edited_by_owner: true } }); });
  await page.goto("/?stage=plan");
  const proposed = page.getByRole("region", { name: "Proposed team" });
  const rice = proposed.locator('[data-testid="player-107"] .card-action');
  await rice.focus();
  await page.keyboard.press("Space");
  await expect(proposed.locator('[aria-live="polite"]')).toContainText("Rice picked up");
  for (let index = 0; index < 6; index += 1) await page.keyboard.press("ArrowDown");
  await expect(proposed.locator('[data-testid="player-113"] .card-action')).toBeFocused();
  await page.keyboard.press("Enter");
  await expect.poll(() => editBody).toEqual({ lineup: { out: 107, in: 113 } });
  await expect(page.getByRole("button", { name: "Undo" })).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect.poll(() => editBody).toEqual({ undo: true });
  await proposed.getByRole("button", { name: "Pick up captain badge" }).click();
  await proposed.locator('[data-testid="player-108"]').click();
  await expect.poll(() => editBody).toEqual({ captain: 108 });
  await page.getByRole("button", { name: "Reset to the agent's Plan" }).click();
  await expect.poll(() => editBody).toEqual({ reset: true });
  await rice.focus();
  await page.keyboard.press("Space");
  await page.keyboard.press("Escape");
  await expect(proposed.locator('[data-testid="player-107"]')).not.toHaveClass(/drag-source/);
});

test("touch pickup then touch target uses the same manual edit action", async ({ page }) => {
  const browser = page.context().browser();
  const touchContext = await browser!.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const touchPage = await touchContext.newPage();
  await touchPage.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  let editBody: unknown;
  await touchPage.route("**/api/plans/plan1/edit", async (route) => { editBody = route.request().postDataJSON(); await route.fulfill({ json: { ...screenshotReview.plan, edited_by_owner: true } }); });
  await touchPage.goto(`http://127.0.0.1:${process.env.FPL_E2E_PORT ?? "8765"}/?stage=plan`);
  const proposed = touchPage.getByRole("region", { name: "Proposed team" });
  await proposed.locator('[data-testid="player-107"]').tap();
  await proposed.locator('[data-testid="player-113"]').tap();
  await expect.poll(() => editBody).toEqual({ lineup: { out: 107, in: 113 } });
  await touchContext.close();
});

test("bench-to-bench drag reorders with the exact bench edit", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  let editBody: unknown;
  await page.route("**/api/plans/plan1/edit", async (route) => { editBody = route.request().postDataJSON(); await route.fulfill({ json: { ...screenshotReview.plan, edited_by_owner: true } }); });
  await page.setViewportSize({ width: 1280, height: 1500 });
  await page.goto("/?stage=plan");
  const proposed = page.getByRole("region", { name: "Proposed team" });
  await proposed.locator('[data-testid="player-114"]').dragTo(proposed.locator('[data-testid="player-112"]'));
  await expect.poll(() => editBody).toEqual({ bench: [111, 114, 113, 112] });
});

test("illegal lineup drop is highlighted with its reason and makes no edit", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  let editCalled = false;
  await page.route("**/api/plans/plan1/edit", async (route) => { editCalled = true; await route.fulfill({ json: screenshotReview.plan }); });
  await page.goto("/?stage=plan");
  const proposed = page.getByRole("region", { name: "Proposed team" });
  await proposed.locator('[data-testid="player-110"]').dragTo(proposed.locator('[data-testid="player-111"]'));
  await expect(proposed.locator('[aria-live="polite"]')).toContainText("GK players in the XI must be between 1 and 1");
  expect(editCalled).toBe(false);
});

test("the Replace button opens the modal, which stays open until closed or a pick", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.route("**/api/players", (route) => route.fulfill({ json: searchIndex }));
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/?stage=plan");
  await page.getByRole("region", { name: "Proposed team" }).getByRole("button", { name: "Replace Gordon" }).click();
  const modal = page.getByRole("dialog", { name: "Replace Gordon" });
  await expect(modal).toBeVisible();
  await modal.getByRole("listbox").evaluate((list) => { list.scrollTop = 40; });
  await modal.getByRole("button", { name: "Form" }).click();
  await expect(modal).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(modal).toBeHidden();
  await page.setViewportSize({ width: 390, height: 800 });
  await page.getByRole("region", { name: "Proposed team" }).getByRole("button", { name: "Replace Gordon" }).click();
  const box = await page.getByRole("dialog", { name: "Replace Gordon" }).boundingBox();
  expect(box).toMatchObject({ x: 0, y: 0, width: 390, height: 800 });
});

test("both pitches show the right prices without overlapping card content or the Replace button", async ({ page }) => {
  await page.route("**/api/review", (route) => route.fulfill({ json: screenshotReview }));
  await page.route("**/api/players", (route) => route.fulfill({ json: searchIndex }));
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/?stage=plan");
    const proposed = page.getByRole("region", { name: "Proposed team" });
    const current = page.getByRole("region", { name: "Current team" });
    await expect(proposed.locator(".line").nth(1).locator(".card")).toHaveCount(5); // five-defender row
    const palmer = proposed.getByTestId("player-115");
    await expect(palmer.locator(".change-marker")).toHaveCount(1);
    await expect(palmer.locator(".label-vice")).toHaveCount(1); // two badges on one card
    await expect(palmer.getByText("£10.5m", { exact: true })).toBeVisible();
    await expect(palmer.getByText(/^now £/)).toHaveCount(0);
    await expect(palmer.locator(".card-details")).not.toHaveAttribute("title", /now £/);
    await expect(current.getByTestId("player-115")).toHaveCount(0);
    await expect(proposed.getByTestId("player-106")).toHaveCount(0);

    for (const pitch of [proposed, current]) {
      if (width < 768) await page.getByRole("button", { name: pitch === current ? "Current" : "Proposed", exact: true }).click();
      const gabriel = pitch.getByTestId("player-102");
      await expect(gabriel.getByText("£15.0m", { exact: true })).toBeVisible();
      await expect(gabriel.locator(".card-details")).toHaveAttribute("title", /£15\.0m · now £15\.3m/);
      const now = gabriel.getByText("now £15.3m", { exact: true });
      if (width < 768) await expect(now).toBeHidden();
      else await expect(now).toBeVisible();
      if (pitch === current) {
        const saka = current.getByTestId("player-106");
        await expect(saka.getByText("£10.0m", { exact: true })).toBeVisible();
        await expect(saka.locator(".card-details")).toHaveAttribute("title", /£10\.0m · now £10\.2m/);
        if (width < 768) await expect(saka.getByText("now £10.2m", { exact: true })).toBeHidden();
        else await expect(saka.getByText("now £10.2m", { exact: true })).toBeVisible();
      }
      const cards = pitch.locator(".card:not(.add-player-slot)");
      await expect(cards).toHaveCount(15);
      const overlaps = await cards.evaluateAll((elements) => {
        const box = (element: Element) => element.getBoundingClientRect();
        const meets = (a: DOMRect, b: DOMRect) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
        return elements.flatMap((card) => {
          const button = card.querySelector(".replace-button");
          const price = card.querySelector(".card-prices")!;
          const bounds = box(card);
          const problems: string[] = [];
          const content = card.querySelectorAll(".player-title strong, .card-key-info, .player-avatar, .card-corner-icon, .bench-order");
          const name = card.querySelector(".player-title strong")!;
          if (name.scrollWidth > name.clientWidth + 1) problems.push("name clipped");
          if (!box(price).height || box(price).top < box(name).bottom) problems.push("missing price under name");
          if (price.scrollWidth > price.clientWidth + 1) problems.push("price clipped");
          for (const item of [price, ...(button ? [button] : [])]) {
            const b = box(item);
            if (item === button && (b.width < 24 || b.height < 24)) problems.push(`small button ${b.width}x${b.height}`);
            if (b.left < bounds.left || b.right > bounds.right || b.bottom > bounds.bottom) problems.push(`${item.className} outside card`);
            for (const other of [...content, ...(item === button ? [price] : [])]) {
              if (meets(b, box(other))) problems.push(`${item.className} overlaps ${other.className || other.tagName}`);
            }
          }
          return problems.map((problem) => `${card.getAttribute("data-testid")} ${problem}`);
        });
      });
      expect(overlaps, `${pitch === current ? "Current" : "Proposed"} at ${width}px`).toEqual([]);
    }

    if (width >= 768) {
      for (const selector of [".player-title strong", ".card-prices", ".card-key-info"]) {
        const currentText = await current.getByTestId("player-102").locator(selector).boundingBox();
        const proposedText = await proposed.getByTestId("player-102").locator(selector).boundingBox();
        expect(proposedText!.y).toBeCloseTo(currentText!.y, 0);
      }
    }
  }
});

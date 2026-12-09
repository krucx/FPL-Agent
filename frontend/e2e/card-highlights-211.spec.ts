import { expect, test, type Locator, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { review, p } from "../src/review/fixtures";

// Stress case: full five-player MID row where C sits next to In, V+In+"!" shares one card,
// and the bench carries order numbers beside In/Out markers and "!" flags.
const doubtful = { status: "d" as const, chance: 75, news: "Knock" };
const injured = { status: "i" as const, chance: 0, news: "Out" };
const gk = p(100, "Raya", "GK");
const defs = [p(101, "Saliba", "DEF"), p(102, "Gabriel", "DEF"), p(103, "White", "DEF")];
const fwds = [p(120, "Haaland", "FWD"), p(121, "Watkins", "FWD")];
const mids = [p(200, "Saka", "MID"), p(201, "Rice", "MID"), p(202, "Odegaard", "MID", doubtful), p(203, "Martinelli", "MID", injured), p(204, "Foden", "MID")];
const inMids = [p(211, "Palmer", "MID"), p(212, "Bowen", "MID", doubtful), p(214, "Mbeumo", "MID")];
const bench = [p(110, "Flekken", "GK"), p(111, "Lewis", "DEF", doubtful), p(112, "Gordon", "MID"), p(113, "Wood", "FWD")];
const benchIn = p(311, "Cunha", "MID", doubtful);

const currentXI = [gk, ...defs, mids[0]!, mids[1]!, mids[2]!, mids[3]!, mids[4]!, ...fwds];
const proposedMids = [mids[0]!, inMids[0]!, inMids[1]!, mids[3]!, inMids[2]!];
const data = {
  ...review,
  current_team: { xi: currentXI, bench, captain: 200, vice_captain: 202, bank: 5, free_transfers: 3 },
  plan: {
    ...review.plan,
    transfers: [
      { out: mids[1]!, in: inMids[0]!, points_diff: 1 },
      { out: mids[2]!, in: inMids[1]!, points_diff: 1 },
      { out: mids[4]!, in: inMids[2]!, points_diff: 1 },
      { out: bench[2]!, in: benchIn, points_diff: 0.2 },
    ],
    xi: [gk, ...defs, ...proposedMids, ...fwds],
    bench: [bench[0]!, bench[1]!, benchIn, bench[3]!],
    captain: mids[0]!, vice_captain: inMids[1]!,
    bank_after: 0, hit_cost: 0, hits: 0, free_transfers_used: 3, free_transfers_next: 1,
    lineup_limits: { size: 11, positions: { 1: { minimum: 1, maximum: 1 }, 2: { minimum: 3, maximum: 5 }, 3: { minimum: 2, maximum: 5 }, 4: { minimum: 1, maximum: 3 } } },
  },
};

type Box = { x: number; y: number; w: number; h: number };
const overlaps = (a: Box, b: Box, gap = 0) => a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap;

async function highlightBoxes(side: Locator) {
  return side.locator(".card:not(.add-player-slot)").evaluateAll((cards) => cards.map((card) => {
    const rect = (el: Element): Box => { const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
    return {
      id: card.getAttribute("data-testid"),
      card: rect(card),
      icons: [...card.querySelectorAll(".card-corner-icon, .bench-order")].map((el) => ({ name: el.getAttribute("aria-label") ?? "", box: rect(el) })),
      texts: [...card.querySelectorAll(".card-action strong, .card-key-info")].map(rect),
    };
  }));
}

async function expectNoOverlap(side: Locator) {
  const cards = await highlightBoxes(side);
  const all = cards.flatMap((c) => c.icons.map((icon) => ({ ...icon, id: c.id })));
  expect(all.length).toBeGreaterThan(8);
  for (const c of cards) {
    for (const icon of c.icons) {
      // Inside its own card, so it can never reach a neighbour.
      expect(icon.box.x, `${c.id} ${icon.name} left`).toBeGreaterThanOrEqual(c.card.x - 0.5);
      expect(icon.box.x + icon.box.w, `${c.id} ${icon.name} right`).toBeLessThanOrEqual(c.card.x + c.card.w + 0.5);
      expect(icon.box.y, `${c.id} ${icon.name} top`).toBeGreaterThanOrEqual(c.card.y - 0.5);
      for (const text of c.texts) expect(overlaps(icon.box, text), `${c.id} ${icon.name} covers text`).toBe(false);
    }
  }
  for (let i = 0; i < all.length; i += 1) {
    for (let j = i + 1; j < all.length; j += 1) {
      expect(overlaps(all[i]!.box, all[j]!.box, 1), `${all[i]!.id} ${all[i]!.name} vs ${all[j]!.id} ${all[j]!.name}`).toBe(false);
    }
  }
}

async function open(page: Page) {
  await page.route("**/api/review", (route) => route.fulfill({ json: data }));
  await page.route("**/api/players", (route) => route.fulfill({ json: { gameweek: 14, snapshot_time: "2026-12-04T11:00:00Z", players: [] } }));
  // The Plan stage is addressable, so earlier specs approving the shared backend plan do not move us to Apply.
  await page.goto("/?stage=plan");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
}

test("one card shows Captain and In side by side, and C never touches the next card's In marker", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page);
  const proposed = page.getByRole("region", { name: "Proposed team" });
  await expect(proposed.getByTestId("player-200").locator(".role-label")).toHaveText("C");
  const vice = proposed.getByTestId("player-212");
  await expect(vice.locator(".role-label")).toHaveText("V");
  await expect(vice.getByRole("img", { name: "In", exact: true })).toBeVisible();
  await expect(vice.getByRole("img", { name: /Doubtful/ })).toBeVisible();
  expect(await proposed.locator(".pitch-row").nth(2).locator(".line > li").count()).toBe(5);
  await expectNoOverlap(proposed);
  // Captain + In on one card: both icons present, side by side with a gap (checked in expectNoOverlap).
  const both = (await highlightBoxes(proposed)).find((c) => c.id === "player-212")!;
  expect(both.icons.length).toBe(3);
});

for (const width of [390, 768, 1280]) {
  test(`no highlight overlaps another or a neighbouring card at ${width}px, current and proposed`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await open(page);
    for (const name of ["Proposed team", "Current team"]) {
      if (width < 768) await page.getByRole("button", { name: name === "Proposed team" ? "Proposed" : "Current", exact: true }).click();
      const side = page.getByRole("region", { name });
      await expect(side).toBeVisible();
      await expectNoOverlap(side);
    }
  });
}

test("captures light and dark highlight screenshots for review", async ({ page }) => {
  const dir = process.env.CARD_HIGHLIGHT_SHOTS;
  test.skip(!dir, "set CARD_HIGHLIGHT_SHOTS to a directory to capture");
  mkdirSync(dir!, { recursive: true });
  await open(page);
  for (const theme of ["light", "dark"] as const) {
    await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      if (width === 390) await page.getByRole("button", { name: "Proposed", exact: true }).click();
      await page.getByRole("region", { name: "Team comparison" }).screenshot({ path: `${dir}/plan-${theme}-${width}.png` });
      if (width === 390) {
        await page.getByRole("button", { name: "Current", exact: true }).click();
        await page.getByRole("region", { name: "Team comparison" }).screenshot({ path: `${dir}/comparison-current-${theme}-${width}.png` });
        await page.getByRole("button", { name: "Proposed", exact: true }).click();
      }
    }
  }
});

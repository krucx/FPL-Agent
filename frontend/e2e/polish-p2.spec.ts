import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";
import { p, review } from "../src/review/fixtures";

const currentXI = [
  p(201, "Raya", "GK"),
  p(202, "Long Defender Name", "DEF"), p(203, "Gabriel", "DEF"), p(204, "White", "DEF"), p(205, "Timber", "DEF"), p(206, "Kiwior", "DEF"),
  p(207, "Saka", "MID"), p(208, "Rice", "MID"), p(209, "Odegaard", "MID"), p(210, "Martinelli", "MID"), p(211, "Haaland", "FWD"),
];
const currentBench = [p(212, "Flekken", "GK"), p(213, "Lewis", "DEF"), p(214, "Gordon", "MID"), p(215, "Watkins", "FWD")];
const incoming = p(216, "Palmer", "MID", { price: 105, projected_points: 7.7 });
const squad = [...currentXI, ...currentBench, incoming];
const uiReview = {
  ...review,
  current_team: { ...review.current_team, xi: currentXI, bench: currentBench, captain: 211, vice_captain: 207 },
  plan: {
    ...review.plan,
    transfers: [{ out: currentXI[6]!, in: incoming, points_diff: 3.5 }],
    xi: currentXI.map((player) => player.id === 207 ? incoming : player),
    bench: currentBench,
    captain: currentXI[10]!, vice_captain: incoming,
    warnings: [],
  },
};
const searchIndex = {
  gameweek: 14,
  snapshot_time: "2026-12-04T11:00:00Z",
  players: squad.map((player) => ({
    id: player.id, web_name: player.id === 202 ? "Long" : player.name, full_name: player.name, club_name: player.club, club_code: player.club,
    position: ({ GK: "Goalkeeper", DEF: "Defender", MID: "Midfielder", FWD: "Forward" } as const)[player.position],
    price: player.price / 10, availability: player.status === "a" ? "Available" : player.news || "Unavailable",
    photo_url: null, badge_url: null, projected_points: player.projected_points,
  })),
};

test("compact team cards fit all formations at phone and desktop widths in both themes", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/polish-p2", { recursive: true });
  await page.route("**/api/review", (route) => route.fulfill({ json: uiReview }));
  await page.route("**/api/players", (route) => route.fulfill({ json: searchIndex }));
  await page.goto("/?stage=plan");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  const current = page.getByRole("region", { name: "Current team" });
  const proposed = page.getByRole("region", { name: "Proposed team" });
  await expect(current.locator(".line").nth(1)).toContainText("Long");

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      for (const pitch of [current, proposed]) {
        if (width === 390) await page.getByRole("button", { name: pitch === current ? "Current" : "Proposed", exact: true }).click();
        await expect(pitch.locator(".line").nth(1).locator(":scope > li")).toHaveCount(5);
        const bounds = await pitch.locator(".pitch").boundingBox();
        expect(bounds).not.toBeNull();
        const cards = pitch.locator(".line").nth(1).locator(":scope > li");
        const boxes = await cards.evaluateAll((elements) => elements.map((element) => {
          const rect = element.getBoundingClientRect();
          return { top: rect.top, left: rect.left, right: rect.right };
        }));
        expect(boxes.every((box) => Math.abs(box.top - boxes[0]!.top) < 1)).toBe(true);
        expect(boxes.every((box) => box.left >= bounds!.x && box.right <= bounds!.x + bounds!.width)).toBe(true);
        expect(boxes.every((box, index) => boxes.every((other, otherIndex) => index === otherIndex || box.right <= other.left || other.right <= box.left))).toBe(true);
        const names = await pitch.locator(".player-title strong").evaluateAll((elements) => elements.map((element) => ({
          text: element.textContent,
          clientWidth: element.clientWidth,
          scrollWidth: element.scrollWidth,
        })));
        expect(names.length).toBeGreaterThan(0);
        expect(names.filter((name) => name.scrollWidth > name.clientWidth)).toEqual([]);
        const pointLines = await pitch.locator(".card-key-info").evaluateAll((elements) => elements.map((element) => ({ text: element.textContent, clientWidth: element.clientWidth, scrollWidth: element.scrollWidth })));
        expect(pointLines.filter((line) => line.scrollWidth > line.clientWidth)).toEqual([]);
        const avatarText = await pitch.locator(".line .player-avatar > span[aria-hidden='true']").evaluateAll((elements) => elements.map((element) => {
          const avatar = element.parentElement!.getBoundingClientRect();
          const name = element.closest(".player-title")!.querySelector("strong")!.getBoundingClientRect();
          return { text: element.textContent, clientWidth: element.clientWidth, scrollWidth: element.scrollWidth, bottom: avatar.bottom, nameTop: name.top };
        }));
        expect(avatarText.every((item) => item.text?.length === 1 && item.scrollWidth <= item.clientWidth && item.bottom <= item.nameTop)).toBe(true);
      }
      if (width === 390) await page.getByRole("button", { name: "Proposed", exact: true }).click();
      const fiveAcross = current.locator(".line").nth(1).locator(":scope > li .player-avatar.small");
      const avatarBoxes = await fiveAcross.evaluateAll((elements) => elements.map((element) => {
        const rect = element.getBoundingClientRect();
        return { left: rect.left, right: rect.right };
      }));
      expect(avatarBoxes.every((box, index) => index === 0 || avatarBoxes[index - 1]!.right <= box.left)).toBe(true);
      for (const pitch of [current, proposed]) {
        if (width === 390) await page.getByRole("button", { name: pitch === current ? "Current" : "Proposed", exact: true }).click();
        const bench = pitch.getByRole("list", { name: "Bench" });
        const benchBounds = await bench.boundingBox();
        expect(benchBounds).not.toBeNull();
        const benchCards = await bench.locator(":scope > li").evaluateAll((elements) => elements.map((element) => {
          const rect = element.getBoundingClientRect(); return { left: rect.left, right: rect.right };
        }));
        expect(benchCards.every((box) => box.left >= benchBounds!.x && box.right <= benchBounds!.x + benchBounds!.width)).toBe(true);
        expect(benchCards.every((box, index) => benchCards.every((other, otherIndex) => index === otherIndex || box.right <= other.left || other.right <= box.left))).toBe(true);
        const benchText = await bench.locator(".player-title strong, .card-key-info").evaluateAll((elements) => elements.map((element) => ({ text: element.textContent, clientWidth: element.clientWidth, scrollWidth: element.scrollWidth })));
        expect(benchText.filter((line) => line.scrollWidth > line.clientWidth)).toEqual([]);
      }
      if (width === 390) await page.getByRole("button", { name: "Proposed", exact: true }).click();
      const viewport = await page.evaluate(() => ({ width: document.documentElement.clientWidth, scrollWidth: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
      expect(viewport.scrollWidth).toBeLessThanOrEqual(viewport.width);
      await expect(page.getByText("Captain changed")).toHaveCount(0);
      await expect(page.getByText("Vice-captain changed")).toHaveCount(0);
      await expect(page.locator(".change-legend")).not.toContainText("Captain / Vice");
      await expectNoSeriousA11yIssues(page);
      if (width !== 768) {
        await page.screenshot({ path: `../docs/screenshots/ui/polish-p2/team-comparison-${theme}-${width}.png`, fullPage: true });
      }
    }
  }
  await page.getByRole("button", { name: "Current", exact: true }).click();
  await expect(current.locator('[data-testid="player-202"] .card-details')).toHaveAttribute("title", /£6\.0m/);
  await expect(current.locator('[data-testid="player-202"] .card-details')).toHaveAttribute("title", /Long Defender Name/);
  await expect(current.locator('[data-testid="player-202"] .card-extra')).toHaveCount(0);
  await expect(current.locator('[data-testid="player-202"] .card-key-info')).toHaveText("4.2 pts");
});

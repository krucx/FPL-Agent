import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

const SHOTS = "../docs/screenshots/ui/fpl-154";
const scans: Record<string, { serious: number; critical: number }> = {};

test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));
test.afterAll(() => writeFileSync(`${SHOTS}/axe-results.json`, JSON.stringify(scans, null, 2)));

async function capture(page: Page, name: string, path: string, ready: () => Promise<void>) {
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.goto(path);
      await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await ready();
      await expect(page.getByText(/^Loading/)).toHaveCount(0);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      const found = (impact: string) => violations.filter((violation) => violation.impact === impact);
      scans[`${name}-${theme}-${width}`] = { serious: found("serious").length, critical: found("critical").length };
      expect([...found("serious"), ...found("critical")].map((violation) => `${violation.id} ${violation.nodes.map((node) => node.target.join(" ")).join(", ")}`)).toEqual([]);
      await page.screenshot({ path: `${SHOTS}/${name}-${theme}-${width}.png`, fullPage: true });
    }
  }
}

test("a finished Gameweek's Retrospective is generated, stays pending when opened, and Done records the review", async ({ page }) => {
  test.setTimeout(180_000);
  // The owner moved the armband before approving the Gameweek 13 Plan, and never applied it.
  // Like the recommendation (backend/tests/e2e_retro.py) it sells 54 for 64, who starts.
  const xi = [10, 11, 21, 31, 14, 24, 34, 64, 67, 77, 87];
  appendFileSync("e2e/.data/approvals.jsonl", `${JSON.stringify({ plan_id: "final-13", gameweek: 13, transfers: [[54, 64]], captain: 34, vice_captain: 21, chip: null, starting_xi: xi, bench: [20, 41, 51, 44] })}\n`);
  const stage = page.getByRole("region", { name: "Retrospective stage" });
  const map = page.getByRole("navigation", { name: "Gameweek stages" });
  await capture(page, "current", "/?stage=retrospective", async () => {
    await expect(stage.getByText("Available when Gameweek 14 finishes.")).toBeVisible();
  });
  await capture(page, "past-pending", "/?gw=13&stage=retrospective", async () => {
    await expect(stage.getByRole("button", { name: "Run Retrospective for Gameweek 13" })).toBeVisible();
  });

  await stage.getByRole("button", { name: "Run Retrospective for Gameweek 13" }).click();
  await expect(stage.getByText("Pending review.")).toBeVisible();
  await page.reload();
  await expect(stage.getByText("Pending review.")).toBeVisible();
  await expect(map.getByRole("link", { name: /^Retrospective/ })).toContainText("To review");
  const points = stage.getByRole("region", { name: /Gameweek 13 · Points and decisions/ });
  await expect(points.getByText("Projected", { exact: true })).toBeVisible();
  await expect(points.getByText("48", { exact: true })).toBeVisible();
  await expect(points.getByText("52", { exact: true })).toBeVisible();
  await expect(points.getByText("+4", { exact: true })).toBeVisible();
  const trend = stage.getByRole("table", { name: "Season points compared with projection" });
  await expect(trend.getByRole("row").filter({ hasText: "GW 13" }).getByRole("cell")).toHaveText(["48", "52", "+4"]);
  await expect(trend.getByRole("row").filter({ hasText: "GW 10" }).getByRole("cell")).toHaveText(["—", "41", "—"]);
  await expect(stage.getByRole("button", { name: "Player projections" })).toHaveCount(0);
  await expect(stage.getByText("The Plan was approved but Apply was never verified.")).toBeVisible();
  // Your team, the trends and the notes are separate parts, each collapsible (#199).
  const team = stage.getByRole("region", { name: "Your team", exact: true });
  await expect(team.getByRole("row", { name: /P54/ })).toBeVisible();
  await expect(stage.getByRole("region", { name: "Club and position trends" })).toBeVisible();
  await expect(stage.getByText(/Written by (code|the model) from the rows above/)).toBeVisible();
  const toggle = stage.getByRole("button", { name: /^Your team/ }); // its name gains a summary when closed
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  // Cards and experts: cards by Swipe, curation against code's top 8, expert picks (#200).
  const cards = stage.getByRole("region", { name: "Cards and experts", exact: true });
  await expect(cards.getByText("Accepted", { exact: true }).locator("..")).toContainText("P64 8");
  await expect(cards.getByText("Rejected", { exact: true }).locator("..")).toContainText("P65 3");
  await expect(cards.getByText(/1 player in both/)).toBeVisible();
  const picks = cards.getByRole("table", { name: "Expert picks this Gameweek" });
  await expect(picks.getByRole("row", { name: /P65/ })).toContainText("Dropped");
  await expect(cards.getByRole("table", { name: "Expert season records" }).getByRole("row", { name: /Ann Pundit/ })).toContainText("1 pick · 8 a pick");
  mkdirSync("../docs/screenshots/ui/fpl-200", { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: 900 });
      await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
      await cards.scrollIntoViewIfNeeded();
      await cards.screenshot({ path: `../docs/screenshots/ui/fpl-200/cards-and-experts-${theme}-${width}.png` });
    }
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(stage.getByRole("group", { name: "Captain choice", exact: true })).toContainText("Differs from the approved Plan");
  // 64 scored 8 where 54 would have scored 3, and the transfer was free.
  const baseline = stage.getByRole("group", { name: "Net points against the no-transfer baseline" });
  await expect(baseline).toContainText("Plan (replay)");
  await expect(baseline).toContainText("+5");
  await expect(stage.getByText("P54 replaces P64 in the starting XI.")).toBeVisible();
  await capture(page, "past-review", "/?gw=13&stage=retrospective", async () => {
    await expect(stage.getByRole("button", { name: "Done" })).toBeVisible();
    await expect(stage.getByRole("group", { name: "Captain choice", exact: true })).toBeVisible();
  });
  // A past week stays read-only: no Plan or FPL actions beside the review.
  await expect(page.getByRole("button", { name: /Approve|Apply to FPL|Start now/ })).toHaveCount(0);

  await stage.getByRole("button", { name: "Done" }).focus();
  await page.keyboard.press("Enter");
  await expect(stage.getByText(/^Reviewed on/)).toBeVisible();
  await expect(map.getByRole("link", { name: /^Retrospective/ })).toContainText("Done");
  await capture(page, "past-done", "/?gw=13&stage=retrospective", async () => {
    await expect(stage.getByText(/^Reviewed on/)).toBeVisible();
  });

});

test("a final Gameweek without a Plan shows actual points only", async ({ page }) => {
  const stage = page.getByRole("region", { name: "Retrospective stage" });
  const points = stage.getByRole("region", { name: "Gameweek 10 · Points" });
  await capture(page, "past-actual-only", "/?gw=10&stage=retrospective", async () => {
    await expect(points.getByText("41", { exact: true })).toBeVisible();
    await expect(points.getByText(/Projected|Difference/)).toHaveCount(0);
    await expect(stage.getByRole("button", { name: /Run Retrospective|Done/ })).toHaveCount(0);
  });
});

test("Lessons are cards to favour or avoid, and an ignored one can be brought back", async ({ page }) => {
  test.setTimeout(90_000);
  const shots = "../docs/screenshots/ui/lesson-cards";
  const make = (id: string, club: string, positions: number[], factor: number) => ({
    id, team: 1, club, positions, factor, evidence_gws: 4, projected: 90.5, actual: factor > 0 ? 121 : 60, expires_gw: 20, enabled: true, note: "",
  });
  const lessons = [make("a", "Arsenal", [1, 2], -0.15), make("b", "Liverpool", [3], 0.12), make("c", "Spurs", [4], -0.15)];
  let lessonsOn = true;
  await page.route("**/api/retrospectives", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), lessons, lessons_enabled: lessonsOn, lessons_gameweek: 10 } });
  });
  await page.route("**/api/lessons/*", async (route) => {
    const lesson = lessons.find((x) => route.request().url().endsWith(`/${x.id}`))!;
    lesson.enabled = route.request().postDataJSON().enabled;
    await route.fulfill({ json: lesson });
  });
  mkdirSync(shots, { recursive: true });
  const check = async (name: string) => {
    for (const theme of ["light", "dark"] as const) {
      await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      for (const width of [1280, 390]) {
        await page.setViewportSize({ width, height: 900 });
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        await expectNoSeriousA11yIssues(page);
        await page.screenshot({ path: `${shots}/${name}-${theme}-${width}.png`, fullPage: true });
      }
    }
  };

  await page.goto("/?gw=10&stage=retrospective");
  const favour = page.getByRole("region", { name: "Favour" });
  const avoid = page.getByRole("region", { name: "Avoid", exact: true });
  await expect(favour.getByRole("article", { name: "Back Liverpool midfielders" })).toBeVisible();
  await expect(avoid.getByRole("article")).toHaveCount(2);
  await check("used");

  const ignore = avoid.getByRole("button", { name: "Ignore this Lesson: Avoid Spurs forwards" });
  await ignore.focus();
  await page.keyboard.press("Enter");
  const undo = page.getByRole("button", { name: "Undo" });
  await expect(undo).toBeFocused();
  await expect(avoid.getByRole("article")).toHaveCount(1);
  await page.keyboard.press("Enter");
  await expect(ignore).toBeFocused();
  await page.keyboard.press("Enter");
  await page.getByText("Ignored (1)").click();
  await expect(page.getByRole("button", { name: "Use this Lesson: Avoid Spurs forwards" })).toBeVisible();
  await check("ignored");

  lessonsOn = false;
  await page.reload();
  await expect(page.getByText("No Lesson is being used.")).toBeVisible();
  await expect(page.getByRole("button", { name: /this Lesson/ })).toHaveCount(0);
  await check("all-off");

  await page.goto("/?gw=11&stage=retrospective");
  await page.getByRole("link", { name: "See the current Lessons in Gameweek 10" }).click();
  await expect(page).toHaveURL(/gw=10&stage=retrospective/);

  await page.goto("/settings/ai");
  await expect(page.getByText("3 current Lessons: 1 to favour, 1 to avoid, 1 you ignored.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Ignore all Lessons" })).toBeVisible();
  await check("settings");
});

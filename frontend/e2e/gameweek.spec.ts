import { expect, test } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screens refresh quietly in the background (#179); a read still routed when a test ends is dropped.
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); });

test("This Gameweek has keyboard steps, accessible contrast, and no phone page overflow", async ({ page }) => {
  await page.route("**/assets/clubs/test-*.svg", (route) => {
    const filename = new URL(route.request().url()).pathname.split("/").pop()?.replace("test-", "") ?? "";
    try {
      route.fulfill({ status: 200, contentType: "image/svg+xml", body: readFileSync(`e2e/fixtures/clubs/${filename}`, "utf8") });
    } catch {
      route.abort();
    }
  });
  await page.route("**/api/players", async (route) => {
    const response = await route.fetch();
    const body = await response.json() as { players: { club_code: string; badge_url: string | null }[] };
    await route.fulfill({ response, json: { ...body, players: body.players.map((player) => ({
      ...player,
      badge_url: player.club_code === "C02" ? "" : ["C01", "C03", "C05", "C07"].includes(player.club_code) ? `/assets/clubs/test-${player.club_code}.svg` : null,
    })) } });
  });
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: {
    run_id: "earlier-plan", status: "done", started_at: "2026-12-04T12:00:00Z", gameweek: 14,
    plan: { transfers: [] }, rules: null,
    explanation: { summary: "Keep the squad as it is and roll the free transfer.", risks: [], source: "llm" },
    notices: [], lessons_applied: [], failure: null, llm_calls: 1, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60,
    approved: false, swipes: [], shortlist: [],
  } }));
  await page.goto("/?stage=plan");
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  await expect(page.getByText("Keep the squad as it is and roll the free transfer.")).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Plan summary" }).getByRole("group", { name: /Transfer: out P87, in P99/ })).toBeVisible();
  const shortlistLink = page.getByRole("navigation", { name: "Gameweek stages" }).getByRole("link", { name: /^Swipes/ });
  await shortlistLink.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/stage=swipes$/);
  await page.goto("/?stage=plan");
  await expectNoSeriousA11yIssues(page);

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
      const fixtureToggle = page.getByRole("button", { name: /^Fixtures/ });
      if (await fixtureToggle.getAttribute("aria-expanded") === "false") await fixtureToggle.click();
      const fixtures = page.getByRole("region", { name: "Fixture difficulty" });
      await expect(fixtures.locator("img").first()).toHaveAttribute("src", /^\/assets\/clubs\//);
      await expect.poll(() => fixtures.locator("img").first().evaluate((image) => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
      await expect(fixtures.locator(".fixture-badge-fallback").first()).toBeVisible();
      const positions = await fixtures.evaluate((element) => {
        const headers = Array.from(element.querySelectorAll("thead th"));
        const firstRow = element.querySelector("tbody tr");
        return {
          headerXs: headers.map((header) => header.getBoundingClientRect().left),
          cellXs: Array.from(firstRow?.children ?? []).map((cell) => cell.getBoundingClientRect().left),
        };
      });
      expect(positions.cellXs).toHaveLength(positions.headerXs.length);
      positions.headerXs.forEach((x, index) => expect(Math.abs(x - positions.cellXs[index]!)).toBeLessThanOrEqual(1));
      if (width === 390) {
        const sizes = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }));
        expect(sizes.scroll).toBeLessThanOrEqual(sizes.client);
        await expect(page.getByText("Scroll sideways or use ← / → to see all Gameweeks")).toBeVisible();
        await fixtures.focus();
        await page.keyboard.press("ArrowRight");
        expect(await fixtures.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0);
        await fixtures.evaluate((element) => { element.scrollLeft = 0; });
      } else {
        await expect(page.locator("#fixture-grid-scroll-hint")).toBeHidden();
      }
      await expectNoSeriousA11yIssues(page);
      mkdirSync("../docs/screenshots/ui/polish-p6", { recursive: true });
      await page.screenshot({ path: `../docs/screenshots/ui/polish-p6/gameweek-${theme}-${width}.png`, fullPage: true });
    }
  }
});

test("Back to Shortlist saves an edited reaction and returns to the Plan", async ({ page }) => {
  const run = {
    run_id: "back-shortlist-e2e", status: "done", plan: { id: "ready" }, approved: false,
    started_at: "2026-12-04T12:00:00Z", gameweek: 14, rules: null, explanation: null,
    notices: [], lessons_applied: [], failure: null, llm_calls: 0, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60,
    swipes: [], shortlist: [{ player_id: 901, name: "Alex Star", team: "ARS", position: 3,
      price: 7.2, form: 5.1, xgi: 3.2, availability: "Available", reason: "Strong fixtures.",
      category: "transfer", fixtures: [] }],
  };
  let saved: unknown;
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: run }));
  await page.route("**/api/runs/back-shortlist-e2e/swipes", async (route) => {
    saved = route.request().postDataJSON();
    await route.fulfill({ json: { ...run, swipes: (saved as { reactions: unknown[] }).reactions } });
  });
  const latestRunResponse = page.waitForResponse((response) => response.url().endsWith("/api/runs/latest"));
  await page.goto("/?stage=plan");
  expect((await latestRunResponse).status()).toBe(200);
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  await page.getByRole("link", { name: "Back to Shortlist" }).click();
  await expect(page.getByRole("heading", { name: "Shortlist" })).toBeVisible();
  await page.getByRole("button", { name: /Reject/ }).click();
  await expect.poll(() => saved).toEqual({ reactions: [{ player_id: 901, kind: "reject" }] });
  await page.getByRole("link", { name: "Return to Plan" }).click();
  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
});

import { mkdirSync, writeFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const SHOTS = "../docs/screenshots/ui/fpl-148";
const savedRun = (gameweek: number, patch: Record<string, unknown> = {}) => ({
  run_id: `run-${gameweek}`, status: "done", started_at: "2026-12-04T10:00:00Z", gameweek, approved: false, trace_url: null,
  rules: null, explanation: null, notices: [], lessons_applied: [], failure: null, shortlist: [], swipes: [], llm_calls: 1,
  finished_at: "2026-12-04T10:01:00Z", elapsed_s: 60,
  plan: {
    transfers: [{ out_id: 1, out_name: "Saka", in_id: 2, in_name: "Palmer" }], starting_xi: [2, 3], bench: [4], captain: 2, vice_captain: 3,
    hit_cost: 4, bank_after: 5, projected_points: 61.5, net_gain: 3.2, names: { "2": "Palmer", "3": "Isak", "4": "Dubravka" },
  },
  ...patch,
});

test.beforeEach(async ({ page }) => {
  mkdirSync(SHOTS, { recursive: true });
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: savedRun(14) }));
  await page.route("**/api/runs?limit=500", (route) => route.fulfill({ json: [savedRun(14), savedRun(12, { approved: true })] }));
});

// Fails when two stage links overlap, or a name is cut off inside its own tile.
async function expectTidyStageMap(page: Page) {
  const problems = await page.getByRole("navigation", { name: "Gameweek stages" }).evaluate((nav) => {
    const links = Array.from(nav.querySelectorAll("a"));
    const found: string[] = [];
    const width = document.documentElement.clientWidth;
    links.forEach((link, index) => {
      const a = link.getBoundingClientRect();
      if (a.left < 0 || a.right > width) found.push(`${link.textContent} leaves the page`);
      if (a.width < 44 || a.height < 44) found.push(`${link.textContent} is a small touch target`);
      for (const text of Array.from(link.querySelectorAll("span"))) {
        const t = text.getBoundingClientRect();
        if (t.left < a.left - 0.5 || t.right > a.right + 0.5 || text.scrollWidth > text.clientWidth + 1 && text.clientWidth > 0) found.push(`${text.textContent} is clipped`);
      }
      for (const other of links.slice(index + 1)) {
        const b = other.getBoundingClientRect();
        if (a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top) found.push(`${link.textContent} overlaps ${other.textContent}`);
      }
    });
    return found;
  });
  expect(problems).toEqual([]);
  const overflow = await page.evaluate(() => Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

const views = [
  { name: "data", path: "/?stage=data", ready: "Data stage" },
  { name: "strategy", path: "/?stage=strategy", ready: "Strategy stage" },
  { name: "swipes", path: "/?stage=swipes", ready: "Swipes stage" },
  { name: "plan", path: "/?stage=plan", ready: "Plan stage" },
  { name: "approval", path: "/?stage=approval", ready: "Approval stage" },
  { name: "apply-locked", path: "/?stage=apply", ready: "Apply stage" },
  { name: "retrospective", path: "/?stage=retrospective", ready: "Retrospective stage" },
  { name: "past-plan", path: "/?gw=12&stage=plan", ready: "Plan stage" },
  { name: "settings", path: "/settings/strategy", ready: null },
];

test("Workflow stages and Settings fit, scan clean and are captured in both themes at phone and desktop widths", async ({ page }) => {
  test.setTimeout(120_000);
  const scans: Record<string, { serious: number; critical: number; moderate: number; minor: number }> = {};
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      for (const view of views) {
        await page.goto(view.path);
        await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        if (view.ready) {
          await expect(page.getByRole("region", { name: view.ready })).toBeVisible();
          await expect(page.getByText(/^Loading/)).toHaveCount(0);
          await expectTidyStageMap(page);
        } else await expect(page.getByRole("textbox", { name: "Strategy" })).toBeVisible();
        const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
        const count = (impact: string) => violations.filter((violation) => violation.impact === impact).length;
        scans[`${view.name}-${theme}-${width}`] = { serious: count("serious"), critical: count("critical"), moderate: count("moderate"), minor: count("minor") };
        expect(violations.filter((violation) => violation.impact === "serious" || violation.impact === "critical").map((violation) => `${view.name} ${theme} ${width}: ${violation.id} ${violation.nodes.map((node) => node.target.join(" ")).join(", ")}`)).toEqual([]);
        await page.screenshot({ path: `${SHOTS}/${view.name}-${theme}-${width}.png`, fullPage: true });
      }
    }
  }
  writeFileSync(`${SHOTS}/axe-results.json`, JSON.stringify(scans, null, 2));
});

test("the stage map works by keyboard", async ({ page }) => {
  await page.goto("/?stage=plan");
  const map = page.getByRole("navigation", { name: "Gameweek stages" });
  await map.getByRole("link", { name: /^Data/ }).focus();
  await page.keyboard.press("Tab");
  await expect(map.getByRole("link", { name: /^Strategy/ })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("region", { name: "Strategy stage" })).toBeVisible();
  await expect(map.getByRole("link", { name: /^Plan/ })).toHaveAttribute("aria-current", "step");
});

test.describe("on a touch phone", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });

  test("the stage map works by tap", async ({ page }) => {
    await page.goto("/?stage=plan");
    const map = page.getByRole("navigation", { name: "Gameweek stages" });
    await map.getByRole("link", { name: /^Data/ }).tap();
    await expect(page.getByRole("region", { name: "Data stage" })).toBeVisible();
    await expectTidyStageMap(page);
    // Other systems draw wider text than macOS: no stage name may be cut off.
    await page.addStyleTag({ content: "nav[aria-label='Gameweek stages'] span { letter-spacing: .08em; }" });
    await expectTidyStageMap(page);
  });
});

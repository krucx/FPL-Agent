import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

const stageMap = (page: Page) => page.getByRole("navigation", { name: "Gameweek stages" });
const stage = (page: Page, name: string) => page.getByRole("region", { name: `${name} stage`, exact: true });
const target = {
  player_id: 99, name: "P99", team: "C04", position: 3, price: 7.2, form: 5.1,
  xgi: 3.2, availability: "Available", reason: "Strong fixtures.", fixtures: [],
};

test("completing Swipes follows Plan generation across a reload", async ({ page, request }) => {
  const saved = await (await request.get("/api/runs/latest")).json();
  const completed = { data: "done", strategy: "done", swipes: "done" };
  let latest = {
    ...saved, status: "paused", stage: "swipes", plan: null, approved: false,
    shortlist: [target], swipes: [{ player_id: target.player_id, kind: "accept" }],
    stages: { ...completed, swipes: "waiting", plan: "pending" },
  };
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: latest }));
  await page.route(`**/api/runs/${saved.run_id}/continue`, (route) => {
    latest = { ...latest, status: "running", stage: "plan", stages: { ...completed, plan: "running" } };
    return route.fulfill({ json: latest });
  });

  await page.goto("/?stage=swipes");
  await stage(page, "Swipes").getByRole("button", { name: "Continue to Plan" }).click();
  await expect(stage(page, "Plan").getByText("Preparing the Plan…")).toBeVisible();
  await expect(stageMap(page).getByRole("link", { name: "Plan Current" })).toHaveAttribute("aria-current", "step");
  await page.reload();
  await expect(stage(page, "Plan").getByText("Preparing the Plan…")).toBeVisible();
  latest = { ...latest, status: "done", plan: saved.plan, stages: { ...completed, plan: "done" } };
  await expect(stage(page, "Plan").getByRole("region", { name: "Proposed Plan" })).toBeVisible();
});

test("Approval that finishes after reload moves the Workflow to Apply", async ({ page, request }) => {
  const saved = await (await request.get("/api/runs/latest")).json();
  let latest = { ...saved, status: "done", approved: false, apply_outcome: null };
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: latest }));
  // Keep recommendation progress unchanged while the Approval checkpoint is recorded.
  await page.route("**/api/workflow/progress", (route) => route.fulfill({ json: [] }));
  let finishApproval = () => {};
  const finished = new Promise<void>((resolve) => { finishApproval = resolve; });
  await page.route("**/api/plans/*/approve", async (route) => {
    await finished;
    await route.fulfill({ json: {} }).catch(() => undefined);
  });
  await page.route("**/api/apply", (route) => route.fulfill({ json: {
    plan_id: "approved-plan", gameweek: saved.gameweek, phase: "approved", dry_run: true, valid: true,
    changes: {
      transfers: [], xi: [{ name: "P99" }], bench: [], captain: { name: "P99" },
      vice_captain: { name: "P87" }, hit_cost: 0, bank_after: 0,
    },
    checklist: { steps: [], done: [] },
  } }));

  await page.goto("/");
  await stage(page, "Plan").getByRole("button", { name: "Approve", exact: true }).click();
  await expect(stageMap(page).getByRole("link", { name: "Approval Current" })).toHaveAttribute("aria-current", "step");
  const confirming = page.waitForRequest("**/api/plans/*/approve");
  try {
    await stage(page, "Approval").getByRole("button", { name: "Confirm approval" }).click();
    await confirming;
    await page.reload();
    await expect(stage(page, "Approval")).toBeVisible();
  } finally {
    latest = { ...latest, approved: true, apply_outcome: { phase: "approved" } };
    finishApproval();
  }
  await expect(stage(page, "Apply").getByText("Approved · not applied yet")).toBeVisible();
  await expect(stageMap(page).getByRole("link", { name: "Apply Current" })).toHaveAttribute("aria-current", "step");
});

test("a background change prompts the owner while keeping their earlier stage open", async ({ page, request }) => {
  const saved = await (await request.get("/api/runs/latest")).json();
  let latest = {
    ...saved, status: "running", stage: "strategy", plan: null, approved: false,
    stages: { data: "done", strategy: "running", swipes: "pending", plan: "pending" },
  };
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: latest }));
  await page.goto("/");
  await expect(stage(page, "Strategy")).toBeVisible();
  await stageMap(page).getByRole("link", { name: "Data Done" }).click();
  await expect(stage(page, "Data")).toBeVisible();
  await expect(page.getByRole("link", { name: "Go there" })).toHaveCount(0);

  latest = {
    ...latest, status: "paused", stage: "swipes", shortlist: [target],
    stages: { data: "done", strategy: "done", swipes: "waiting", plan: "pending" },
  };
  const message = page.getByText("Run moved to Swipes.");
  await expect(message).toBeVisible();
  await page.reload();
  await expect(stage(page, "Data")).toBeVisible();
  await expect(stageMap(page).getByRole("link", { name: "Swipes Current" })).toHaveAttribute("aria-current", "step");
  await expect(message).toBeVisible();

  const shots = process.env.FPL_FOLLOW_SCREENSHOTS;
  if (shots) mkdirSync(shots, { recursive: true });
  for (const theme of ["light", "dark"]) {
    await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await expect(message).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await expectNoSeriousA11yIssues(page);
      if (shots) await page.screenshot({ path: join(shots, `run-moved-${theme}-${width}.png`), fullPage: true });
    }
  }
  await page.getByRole("link", { name: "Go there" }).focus();
  await page.keyboard.press("Enter");
  await expect(stage(page, "Swipes")).toBeVisible();
  await expect(message).toHaveCount(0);
});

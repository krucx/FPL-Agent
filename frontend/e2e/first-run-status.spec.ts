import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

const completedRun = {
  run_id: "status-e2e-run",
  status: "done",
  started_at: "2026-12-04T12:00:00Z",
  gameweek: 14,
  plan: { transfers: [] },
  rules: null,
  explanation: null,
  notices: [],
  lessons_applied: [],
  failure: null,
  llm_calls: 1,
  finished_at: "2026-12-04T12:01:00Z",
  elapsed_s: 60,
  approved: false,
};

test("first-run Plan stays provisional until a Run and stale Approval remains explicit", async ({ page }) => {
  await page.route("**/api/runs/latest", (route) => route.fulfill({ status: 404, json: { detail: "no Run yet" } }));
  await page.goto("/");
  await expect(page.getByText("Provisional Plan · no Run yet")).toBeVisible();
  await expect(page.getByText("No run yet. Save your preferences, then run.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Approve$/ })).toBeDisabled();
  await expect(page.getByRole("button", { name: /3.*Approve/ })).toBeDisabled();
  await expect(page.getByText("Run the recommendation before approving this Plan.")).toBeVisible();

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expectNoHorizontalOverflow(page);
      await expectStatusDoesNotOverlapGameweek(page);
      await expectNoSeriousA11yIssues(page);
    }
  }

  await page.unroute("**/api/runs/latest");
  await page.route("**/api/runs/latest", (route) => route.fulfill({ json: completedRun }));
  await page.route("**/api/plans/*/check", (route) => route.fulfill({
    json: { valid: false, reasons: ["P99 price changed from £6.5m to £6.6m"] },
  }));
  await page.reload();
  await expect(page.getByText(/Plan produced by Run · Dec 4, 2026/)).toBeVisible();
  await expect(page.getByText(/This Plan was produced by a Run at/)).toBeVisible();
  await expect(page.getByRole("button", { name: /^Approve$/ })).toBeEnabled();

  mkdirSync("../docs/screenshots/ui/round3-102", { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.getByText(/Plan produced by Run · Dec 4, 2026/)).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await expectStatusDoesNotOverlapGameweek(page);
      await expectNoSeriousA11yIssues(page);

      await page.getByRole("button", { name: /^Approve$/ }).click();
      await expect(page.getByText("This Plan no longer fits FPL's latest data.")).toBeVisible();
      await expect(page.getByText("P99 price changed from £6.5m to £6.6m")).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await expectNoSeriousA11yIssues(page);
      await page.getByRole("alert").filter({ hasText: "This Plan no longer fits FPL's latest data." }).scrollIntoViewIfNeeded();
      await page.screenshot({ path: `../docs/screenshots/ui/round3-102/stale-approval-${theme}-${width}.png` });
      await page.getByRole("button", { name: "Back" }).click();
    }
  }
});

async function expectNoHorizontalOverflow(page: import("@playwright/test").Page) {
  const { client, scroll } = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth),
  }));
  expect(scroll).toBeLessThanOrEqual(client);
}

async function expectStatusDoesNotOverlapGameweek(page: import("@playwright/test").Page) {
  const title = await page.getByRole("heading", { name: "Gameweek 14" }).boundingBox();
  const status = await page.locator(".run-status").boundingBox();
  const viewport = page.viewportSize();
  expect(title).not.toBeNull();
  expect(status).not.toBeNull();
  expect(viewport).not.toBeNull();
  expect(status!.x + status!.width).toBeLessThanOrEqual(viewport!.width);
  const overlaps = title!.x < status!.x + status!.width && title!.x + title!.width > status!.x &&
    title!.y < status!.y + status!.height && title!.y + title!.height > status!.y;
  expect(overlaps).toBe(false);
}

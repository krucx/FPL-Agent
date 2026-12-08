import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

const failed = {
  id: "run_failed:current",
  kind: "run_failed",
  gameweek: 14,
  run_id: "current",
  occurred_at: "2026-12-04T12:00:00Z",
};
const succeeded = {
  ...failed,
  id: "run_succeeded:older",
  kind: "run_succeeded",
  run_id: "older",
};
const retrospective = {
  ...failed,
  id: "retrospective_ready:13",
  kind: "retrospective_ready",
  gameweek: 13,
  run_id: null,
};

test("new notifications arrive while the app is open and following them keeps Run progress", async ({ page }) => {
  let notifications: object[] = [];
  await page.route("**/api/workflow/notifications", (route) => route.fulfill({ json: notifications }));
  await page.route("**/api/workflow/progress", (route) => route.fulfill({ json: [{
    run_id: "current", gameweek: 14, stage: "Plan", status: "running",
    detail: "Finding the best legal team changes.", attempt: 2, completed_tasks: ["Prepared Shortlist"],
    percent: null, estimate: null,
  }] }));
  const writes: string[] = [];
  page.on("request", (request) => {
    const { pathname } = new URL(request.url());
    if (request.method() !== "GET" && pathname.startsWith("/api/") && !pathname.startsWith("/api/telemetry/")) {
      writes.push(request.url());
    }
  });

  await page.goto("/?stage=data");
  const inbox = page.getByRole("button", { name: /^Notifications/ });
  await inbox.focus();
  await page.keyboard.press("Enter");
  const list = page.getByRole("region", { name: "Notifications" });
  await expect(list.getByText("No workflow notifications yet.")).toBeVisible();
  notifications = [retrospective, failed, succeeded];
  const link = list.getByRole("link", { name: /Gameweek 13.*Retrospective ready/ });
  await expect(link).toBeVisible();
  await expect(list.getByRole("link", { name: /Gameweek 14.*Run failed/ })).toBeVisible();
  await expect(list.getByRole("link", { name: /Gameweek 14.*Run complete/ })).toBeVisible();

  await link.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Gameweek 13" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Retrospective stage" })).toBeVisible();
  await expect(list).toBeHidden();
  const progress = page.getByRole("region", { name: "Workflow progress" });
  await expect(progress.getByRole("heading", { name: "Plan · Retrying (attempt 2)" })).toBeVisible();
  await expect(progress.getByText("Latest completed · Prepared Shortlist")).toBeVisible();
  expect(writes).toEqual([]);
});

test("notifications fit both themes at phone and desktop widths", async ({ page }) => {
  const shots = process.env.FPL_NOTIFICATION_SCREENSHOTS;
  if (shots) mkdirSync(shots, { recursive: true });
  await page.route("**/api/workflow/notifications", (route) => route.fulfill({ json: [retrospective, failed, succeeded] }));
  await page.goto("/?stage=data");
  await page.getByRole("button", { name: /^Notifications/ }).click();
  const list = page.getByRole("region", { name: "Notifications" });
  await expect(list.getByRole("link")).toHaveCount(3);
  for (const theme of ["light", "dark"]) {
    await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await expectNoSeriousA11yIssues(page);
      if (shots) await page.screenshot({ path: join(shots, `${theme}-${width}.png`), fullPage: true, animations: "disabled" });
    }
  }
});

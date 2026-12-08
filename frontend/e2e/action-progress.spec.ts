import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screenshots are written only when FPL_ACTION_SCREENSHOTS names a local folder; never committed.
const SHOTS = process.env.FPL_ACTION_SCREENSHOTS;

const approving = {
  kind: "approve", title: "Approving the Plan", status: "running", step: "Checking your team against FPL…",
  completed: ["Reading FPL's latest prices and fixtures…"], percent: 25, message: null,
  started_at: "2026-12-04T12:00:00+00:00", finished_at: null,
};

async function everyLayout(page: Page, name: string, scans: Record<string, string>) {
  if (SHOTS) mkdirSync(SHOTS, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [390, 1280] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expectNoSeriousA11yIssues(page);
      scans[`${name}-${theme}-${width}`] = "no serious or critical issues";
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `horizontal overflow on ${name} at ${width} px (${theme})`).toBeLessThanOrEqual(0);
      if (SHOTS) await page.screenshot({ path: join(SHOTS, `${name}-${theme}-${width}.png`), fullPage: true, animations: "disabled" });
    }
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

test("Confirm approval shows its steps, survives navigating away and ends with what to do next", async ({ page }) => {
  const scans: Record<string, string> = {};
  // The server seeds a finished Run; this spec never starts another one (others rely on it).
  await page.goto("/?stage=approval");
  await expect(page.getByRole("button", { name: "Confirm approval" })).toBeVisible();

  // Hold the request where FPL is being read, as a slow FPL would; never approve for real.
  let action: object | null = null;
  let finish: () => void = () => undefined;
  await page.route("**/api/actions/approve", (route) => action
    ? route.fulfill({ json: action })
    : route.fulfill({ status: 404, json: { detail: "no such action has run" } }));
  await page.route("**/api/plans/*/approve", async (route) => {
    action = approving;
    await new Promise<void>((resolve) => { finish = resolve; });
    action = { ...approving, status: "failed", message: "FPL API unreachable: ConnectTimeout", finished_at: "2026-12-04T12:00:09+00:00" };
    await route.fulfill({ status: 503, json: { detail: "FPL API unreachable: ConnectTimeout" } });
  });

  await page.getByRole("button", { name: "Confirm approval" }).click();
  await expect(page.getByRole("button", { name: "Approving…" })).toBeDisabled();
  const card = page.getByRole("region", { name: "Approving the Plan" });
  await expect(card.getByText("Checking your team against FPL…")).toBeVisible();
  await expect(card.getByRole("progressbar", { name: "Approving the Plan progress" })).not.toHaveAttribute("aria-valuenow");
  await everyLayout(page, "approval-working", scans);

  // Away to Data and back: the same progress is shown, and the button stays busy.
  const map = page.getByRole("navigation", { name: "Gameweek stages" });
  await map.getByRole("link", { name: /^Data/ }).click();
  await expect(page.getByRole("region", { name: "Data stage" })).toBeVisible();
  await map.getByRole("link", { name: /^Approval/ }).click();
  await expect(card.getByText("Checking your team against FPL…")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approving…" })).toBeDisabled();

  // The followed request ends: its outcome and the next step are shown, and it can be pressed again.
  finish();
  await expect(card.getByText("FPL API unreachable: ConnectTimeout")).toBeVisible();
  await expect(card.getByText(/Press Confirm approval to try again/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirm approval" })).toBeEnabled();
  await page.unroute("**/api/plans/*/approve");
  await page.unroute("**/api/actions/approve");
  if (SHOTS) writeFileSync(join(SHOTS, "axe-results.json"), JSON.stringify(scans, null, 2));
});

test("Confirm approval reports an error with what to do next and can be pressed again", async ({ page }) => {
  await page.goto("/?stage=approval");
  await expect(page.getByRole("button", { name: "Confirm approval" })).toBeVisible();
  await page.route("**/api/plans/*/approve", (route) => route.fulfill({ status: 503, json: { detail: "FPL API unreachable: ConnectTimeout" } }));

  await page.getByRole("button", { name: "Confirm approval" }).click();
  const card = page.getByRole("region", { name: "Approving the Plan" });
  await expect(card.getByText("Nothing was approved: FPL API unreachable: ConnectTimeout")).toBeVisible();
  await expect(card.getByText(/Press Confirm approval to try again/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirm approval" })).toBeEnabled();
  const scans: Record<string, string> = {};
  await everyLayout(page, "approval-failed", scans);
});

test("Check subscriptions shows each answer as it arrives", async ({ page }) => {
  let answer: () => void = () => undefined;
  let running = false;
  await page.route("**/api/actions/llm-check", (route) => running
    ? route.fulfill({ json: { kind: "llm-check", title: "Checking subscriptions", status: "running", step: "Asking Claude Code and Codex for a one-word reply…", completed: ["Checked Codex"], percent: 50, message: null } })
    : route.fulfill({ status: 404, json: { detail: "none" } }));
  await page.route("**/api/settings/llm-status", async (route) => {
    running = true;
    await new Promise<void>((resolve) => { answer = resolve; });
    running = false;
    await route.fulfill({ json: { claude: "available", codex: "available" } });
  });
  await page.goto("/settings/ai");
  await page.getByRole("button", { name: "Check subscriptions" }).click();
  await expect(page.getByRole("button", { name: "Checking subscriptions…" })).toBeDisabled();
  const card = page.getByRole("region", { name: "Checking subscriptions" });
  await expect(card.getByText("Latest completed · Checked Codex")).toBeVisible();
  const scans: Record<string, string> = {};
  await everyLayout(page, "subscriptions-working", scans);
  answer();
  await expect(page.getByText("Claude Code · Available")).toBeVisible();
  await expect(card).toHaveCount(0);
});

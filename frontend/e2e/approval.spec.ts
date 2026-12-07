import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

// Screenshots stay local (docs/screenshots is not committed).
const SHOTS = "../docs/screenshots/ui/153";

async function checkEveryLayout(page: Page, name: string) {
  mkdirSync(SHOTS, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expectNoSeriousA11yIssues(page);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `horizontal overflow on ${name} at ${width} px (${theme})`).toBeLessThanOrEqual(0);
      await page.screenshot({ path: `${SHOTS}/${name}-${theme}-${width}.png`, fullPage: true });
    }
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

test("run, review, approve, then Apply only through its own confirmation (dry run)", async ({ page }) => {
  await page.goto("/?stage=data");
  const started = page.waitForResponse((response) => response.url().endsWith("/api/runs") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Start now" }).click();
  const startResponse = await started;
  const { run_id: runId } = await startResponse.json();
  // Data, then the Run waits for Strategy; continuing unchanged keeps the saved default.
  const sources = page.getByRole("table", { name: "Data sources" });
  await expect(sources.getByRole("row", { name: /Your FPL team/ }).getByText("Ready")).toBeVisible();
  await page.getByRole("link", { name: "Continue to Strategy" }).click();
  await page.getByRole("button", { name: "Continue with this Strategy" }).click();
  await page.waitForResponse(async (response) => response.url().endsWith("/api/runs/latest") && (await response.json()).run_id === runId && (await response.json()).status === "done");
  await page.getByRole("navigation", { name: "Gameweek stages" }).getByRole("link", { name: /^Data/ }).click();
  await page.getByRole("button", { name: "Run details" }).click();
  await expect(page.getByText(/^Finished · Gameweek 14/)).toBeVisible();

  await expect(page.getByRole("heading", { name: "Gameweek 14" })).toBeVisible();
  await page.getByRole("navigation", { name: "Gameweek stages" }).getByRole("link", { name: /^Plan/ }).click();

  const plan = page.getByRole("region", { name: "Proposed Plan" });
  await expect(plan.getByRole("group", { name: "Plan summary" }).getByRole("group", { name: /Transfer: out P87, in P99/ })).toBeVisible();
  await expect(page.getByRole("region", { name: "Plan explanation" }).getByText(/strongest projected midfielder|Plan/).first()).toBeVisible();
  await expect(plan.getByRole("group", { name: /In: P99/ })).toBeVisible();
  await expect(plan.getByText("No hit")).toBeVisible();
  await expect(plan.getByText(/keeping the current team/).first()).toBeVisible();

  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByRole("alert").getByText(/Doubtful: P99/)).toBeVisible();
  await expect(page.getByRole("alert").getByText(/Fallback used:/)).toHaveCount(0);
  await expect(page.getByText("Plan is still valid.")).toBeVisible();
  await expect(page.getByText(/Nothing is changed on FPL: Apply asks for its own confirmation next/)).toBeVisible();
  await checkEveryLayout(page, "approval");
  await page.getByRole("button", { name: "Confirm approval" }).click();

  // Approval wrote nothing: Apply shows the exact changes and, in dry run, offers no write.
  const apply = page.getByRole("region", { name: "Apply", exact: true });
  await expect(apply.getByText("Approved · not applied yet")).toBeVisible();
  const changes = apply.getByRole("region", { name: "Changes to make on FPL" });
  await expect(changes.getByText(/P87 \(£[\d.]+m\) → P99 \(£[\d.]+m\)/)).toBeVisible();
  await expect(apply.getByText(/Dry run is on, so the app sends nothing to FPL/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Apply to FPL" })).toHaveCount(0);
  const stages = page.getByRole("navigation", { name: "Gameweek stages" });
  await expect(stages.getByRole("link", { name: /^Apply/ })).toHaveAttribute("aria-current", "step");

  // The manual checklist and its FPL link persist across a reload.
  const list = page.getByRole("region", { name: "Manual checklist" });
  await expect(list.getByText(/P99/).first()).toBeVisible();
  await expect(list.getByRole("link", { name: /FPL transfers page/ })).toHaveAttribute("href", "https://fantasy.premierleague.com/transfers");
  const saved = page.waitForResponse((response) => response.url().endsWith("/api/apply/checklist") && response.request().method() === "PUT");
  await list.getByRole("checkbox").first().check();
  await saved;
  await page.reload();
  await expect(page.getByRole("region", { name: "Manual checklist" }).getByRole("checkbox").first()).toBeChecked();

  // Completing Apply needs an FPL read-back; without a sign-in it stays incomplete.
  await page.getByRole("button", { name: "Check FPL" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /FPL could not be read back/ })).toBeVisible();
  await expect(page.getByRole("region", { name: "Apply", exact: true }).getByText("Approved · not applied yet")).toBeVisible();
  await checkEveryLayout(page, "apply");

  const log = readFileSync("e2e/.data/approvals.jsonl", "utf8").trim().split("\n");
  expect(log).toHaveLength(1);
  expect(JSON.parse(log[0]).gameweek).toBe(14);
});

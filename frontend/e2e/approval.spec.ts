import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";

test("run, review, and dry-run approve a grounded Recommendation", async ({ page }) => {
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
  await page.getByRole("button", { name: "Confirm approval" }).click();

  const list = page.getByRole("region", { name: "Manual checklist" });
  await expect(list.getByText(/P99/).first()).toBeVisible();
  await expect(list.getByRole("link", { name: /FPL transfers page/ })).toHaveAttribute(
    "href",
    "https://fantasy.premierleague.com/transfers",
  );

  const log = readFileSync("e2e/.data/approvals.jsonl", "utf8").trim().split("\n");
  expect(log).toHaveLength(1);
  expect(JSON.parse(log[0]).gameweek).toBe(14);
});

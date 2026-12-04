import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";

test("review, approve, record the approval and show the manual checklist", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /Gameweek 14 review/ })).toBeVisible();

  const plan = page.getByRole("region", { name: "Proposed Plan" });
  await expect(plan.getByText(/P99 in/)).toBeVisible();
  await expect(plan.getByText("No hit")).toBeVisible();
  await expect(plan.getByText(/keeping the current team/)).toBeVisible();

  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("alert").getByText(/Doubtful: P99/)).toBeVisible();
  await expect(page.getByRole("alert").getByText(/Fallback used: the latest Run failed/)).toBeVisible();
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

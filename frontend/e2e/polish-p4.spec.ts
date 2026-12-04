import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { expectNoSeriousA11yIssues } from "./accessibility";

test("team comparison updates after a swap, works by keyboard, and has accessible desktop and phone views", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/polish-p4", { recursive: true });
  await page.goto("/");
  const retry = page.getByRole("button", { name: "Retry" });
  if (await retry.isVisible().catch(() => false)) {
    await retry.click();
  }
  const comparison = page.getByRole("button", { name: "Team comparison" });
  await comparison.focus();
  await page.keyboard.press("Enter");
  await expect(comparison).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("Enter");
  const current = page.getByRole("region", { name: "Current team" });
  const proposed = page.getByRole("region", { name: "Proposed team" });
  await expect(current).toBeVisible();
  await expect(proposed).toBeVisible();
  const playerOut = await current.locator(".card strong").last().innerText();
  const proposedBeforeSwap = await proposed.locator(".card strong").allTextContents();
  await page.getByText("Edit this Plan").click();
  const out = page.getByRole("combobox", { name: "Swap out" });
  await out.fill(playerOut);
  await page.getByRole("option", { name: new RegExp(playerOut) }).click();
  const incoming = page.getByRole("combobox", { name: "Swap in" });
  await incoming.fill("FWD");
  await page.locator('[role="option"]:not([aria-disabled="true"])').first().click();
  await page.getByRole("button", { name: /Re-optimise with this swap/ }).click();
  await expect.poll(() => proposed.locator(".card strong").allTextContents()).not.toEqual(proposedBeforeSwap);
  await expect(proposed.getByText(playerOut, { exact: true })).toHaveCount(0);
  await expect(current.getByText(playerOut, { exact: true })).toBeVisible();
  await expectNoSeriousA11yIssues(page);

  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("combobox", { name: "Theme" }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      if (width === 390) {
        const sizes = await page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth) }));
        expect(sizes.scroll).toBeLessThanOrEqual(sizes.client);
      }
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: `../docs/screenshots/ui/polish-p4/team-comparison-${theme}-${width}.png`, fullPage: true });
    }
  }
});

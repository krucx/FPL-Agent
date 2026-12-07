import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { expectNoSeriousA11yIssues } from "./accessibility";

const screens = [
  ["reminders", "Reminders and automation"],
  ["ai", "AI and Lessons"],
  ["appearance", "Appearance and connection"],
] as const;

async function saveSetting(page: Page, action: () => Promise<unknown>) {
  const saved = page.waitForResponse((response) => response.url().endsWith("/api/settings") && response.request().method() === "PUT");
  await action();
  await saved;
}

test("Agent and app settings persist safely and work at desktop and phone widths", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/u7", { recursive: true });
  await page.goto("/settings/reminders");
  await expect(page.getByRole("heading", { name: "Reminders and automation" })).toBeVisible();
  await expect(page.getByText("Each change applies from the next Run.")).toBeVisible();

  const autoApply = page.getByRole("switch", { name: "Auto-apply approved Plans" });
  await autoApply.focus();
  await page.keyboard.press("Space");
  await expect(page.getByRole("dialog")).toContainText("never applies a Plan that includes a Hit or a Chip");
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(autoApply).not.toBeChecked();
  await autoApply.focus();
  await page.keyboard.press("Space");
  await saveSetting(page, () => page.getByRole("button", { name: "Turn on auto-apply" }).click());
  await expect(autoApply).toBeChecked();
  await saveSetting(page, () => autoApply.click());
  await expect(autoApply).not.toBeChecked();

  for (const [section, heading] of screens) {
    for (const theme of ["light", "dark"] as const) {
      for (const width of [1280, 390] as const) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        await page.goto("/settings/appearance");
        await saveSetting(page, () => page.getByRole("combobox", { name: "Theme preference" }).selectOption(theme));
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await page.goto(`/settings/${section}`);
        await expect(page.getByRole("heading", { name: heading })).toBeVisible();
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await expectNoSeriousA11yIssues(page);
        if (width === 390) {
          const dims = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, viewport: window.innerWidth }));
          expect(dims.page, `horizontal page overflow at 390 px in ${section}/${theme}`).toBeLessThanOrEqual(dims.viewport);
        }
        await page.screenshot({ path: `../docs/screenshots/ui/u7/${section}-${theme}-${width}.png`, fullPage: true });
      }
    }
  }

  await page.goto("/settings/ai");
  const cap = page.getByRole("spinbutton", { name: "LLM calls per Run" });
  await cap.fill("11");
  await cap.blur();
  await expect(page.getByRole("status").filter({ hasText: "Saved" })).toBeVisible();
  await expect.poll(async () => (await (await page.request.get("/api/settings")).json()).call_cap).toBe(11);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect.poll(async () => (await (await page.request.get("/api/settings")).json()).call_cap).toBe(12);

  await page.goto("/settings/appearance");
  await page.getByRole("switch", { name: "Dry-run mode" }).focus();
  await page.keyboard.press("Space");
  await expect(page.getByRole("dialog")).toContainText("write changes to your real FPL team");
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("switch", { name: "Dry-run mode" })).toBeChecked();
  await page.getByRole("switch", { name: "Dry-run mode" }).focus();
  await page.keyboard.press("Space");
  await saveSetting(page, () => page.getByRole("button", { name: "Turn off dry-run" }).click());
  await expect.poll(async () => (await (await page.request.get("/api/settings")).json()).dry_run).toBe(false);
  await saveSetting(page, () => page.getByRole("switch", { name: "Dry-run mode" }).click());
  await expect.poll(async () => (await (await page.request.get("/api/settings")).json()).dry_run).toBe(true);
});

test("header theme choice stays selected in Appearance and after reload", async ({ page }) => {
  mkdirSync("../docs/screenshots/ui/round3-99", { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    for (const width of [1280, 768, 390] as const) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.goto("/?stage=plan");
      await saveSetting(page, () => page.getByRole("combobox", { name: "Theme" }).selectOption(theme));
      await page.getByRole("link", { name: "Settings" }).click();
      await page.getByRole("link", { name: "Appearance and connection" }).click();
      await expect(page.getByRole("combobox", { name: "Theme preference" })).toHaveValue(theme);
      await expect(page.getByRole("combobox", { name: "Theme", exact: true })).toHaveValue(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expectNoSeriousA11yIssues(page);
      const dims = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, viewport: window.innerWidth }));
      expect(dims.page, `horizontal page overflow at ${width}px in ${theme}`).toBeLessThanOrEqual(dims.viewport);
      await page.screenshot({ path: `../docs/screenshots/ui/round3-99/appearance-${theme}-${width}.png`, fullPage: true });
      await page.reload();
      await expect(page.getByRole("combobox", { name: "Theme preference" })).toHaveValue(theme);
      await expect(page.getByRole("combobox", { name: "Theme", exact: true })).toHaveValue(theme);
      const reverseTheme = theme === "light" ? "dark" : "light";
      await saveSetting(page, () => page.getByRole("combobox", { name: "Theme preference" }).selectOption(reverseTheme));
      await expect(page.getByRole("combobox", { name: "Theme", exact: true })).toHaveValue(reverseTheme);
      await page.reload();
      await expect(page.getByRole("combobox", { name: "Theme preference" })).toHaveValue(reverseTheme);
    }
  }
});

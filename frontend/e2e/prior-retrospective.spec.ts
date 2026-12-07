import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expectNoSeriousA11yIssues } from "./accessibility";

const PORT = Number(process.env.FPL_E2E_PORT ?? 8765) + 1;
test.use({ baseURL: `http://127.0.0.1:${PORT}` });

test("review the same prior Retrospective from both Gameweeks and acknowledge Bypass", async ({ page, request }) => {
  test.setTimeout(90_000);
  await page.goto("/?stage=data");
  await page.getByRole("button", { name: "Start now" }).click();
  await page.getByRole("link", { name: "Review Gameweek 13 Retrospective" }).click();
  const gate = page.getByRole("region", { name: "Prior Retrospective stage" });
  const report = gate.getByRole("button", { name: /Gameweek 13 · Points and decisions/ });
  await expect(report).toBeVisible();
  await expect(gate.getByText("Pending review.")).toBeVisible();
  await expect(page.getByRole("link", { name: /^Prior Retrospective/ })).toHaveAttribute("aria-current", "step");
  const bypass = gate.getByRole("button", { name: "Continue without Retrospective" });
  await expect(bypass).toBeDisabled();

  await expect(page.getByRole("heading", { name: "Prior Retrospective · Waiting for input" })).toBeVisible();

  const shots = process.env.FPL_PRIOR_RETRO_SCREENSHOTS ?? join(tmpdir(), "fpl-157");
  mkdirSync(shots, { recursive: true });
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    for (const theme of ["light", "dark"]) {
      await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await expectNoSeriousA11yIssues(page);
      await page.screenshot({ path: join(shots, `prior-retrospective-${theme}-${width}.png`), fullPage: true });
    }
  }

  const reports = async () => (await (await request.get("/api/retrospectives")).json()).retrospectives;
  const original = await reports();
  const body = page.locator("#section-content-retro-gameweek-13");
  await expect(body.getByText("Review notes")).toBeVisible();
  const shownAtGate = await body.innerText();
  await page.getByRole("combobox", { name: "Gameweek", exact: true }).selectOption("13");
  await page.getByRole("link", { name: /^Retrospective/ }).click();
  const ownStage = page.getByRole("region", { name: "Retrospective stage", exact: true });
  await expect(ownStage.getByRole("button", { name: /Gameweek 13 · Points and decisions/ })).toBeVisible();
  await expect(body).toHaveText(shownAtGate, { useInnerText: true });
  await expect(ownStage.getByText("Pending review.")).toBeVisible();
  expect(await reports()).toEqual(original);

  await page.getByRole("combobox", { name: "Gameweek", exact: true }).selectOption("14");
  await gate.getByRole("checkbox", { name: /I understand/ }).check();
  await bypass.click();
  await expect(page.getByRole("button", { name: "Continue with this Strategy" })).toBeVisible();
  await expect(page.getByRole("link", { name: /^Prior Retrospective/ })).toContainText("Bypassed");
  expect(await reports()).toEqual(original);

  // The report stays pending, so the next Run shows it again; Done there lets that Run continue.
  await page.getByRole("button", { name: "Continue with this Strategy" }).click();
  const latest = async () => (await (await request.get("/api/runs/latest")).json());
  await expect.poll(async () => (await latest()).status, { timeout: 30_000 }).toBe("done");
  await page.goto("/?stage=data");
  await page.getByRole("button", { name: "Start now" }).click();
  await page.getByRole("link", { name: "Review Gameweek 13 Retrospective" }).click();
  await gate.getByRole("button", { name: "Done", exact: true }).click();
  await gate.getByRole("button", { name: "Continue to Strategy" }).click();
  await expect(page.getByRole("button", { name: "Continue with this Strategy" })).toBeVisible();
  await expect(page.getByRole("link", { name: /^Prior Retrospective/ })).toContainText("Done");
  expect((await reports()).filter(({ gameweek }: { gameweek: number }) => gameweek === 13)).toHaveLength(1);
});

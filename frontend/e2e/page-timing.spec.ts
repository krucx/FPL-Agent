import { expect, test } from "@playwright/test";

test("reports a first screen render and a revisit without sending the URL", async ({ page }) => {
  const timings: unknown[] = [];
  await page.route("**/api/telemetry/page-timing", async (route) => {
    timings.push(route.request().postDataJSON());
    await route.fulfill({ status: 204 });
  });

  await page.goto("/settings/strategy?private=value");
  await expect.poll(() => timings).toEqual([
    { page: "settings.strategy", navigation: "first", duration_ms: expect.any(Number) },
  ]);
  await page.getByRole("link", { name: "Conviction bets" }).click();
  await expect.poll(() => timings).toHaveLength(2);
  await page.getByRole("link", { name: "Strategy and presets" }).click();
  await expect.poll(() => timings).toHaveLength(3);
  expect(timings.slice(1)).toEqual([
    { page: "settings.bets", navigation: "first", duration_ms: expect.any(Number) },
    { page: "settings.strategy", navigation: "revisit", duration_ms: expect.any(Number) },
  ]);
});

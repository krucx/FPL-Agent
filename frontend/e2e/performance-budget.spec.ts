import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { expect, test } from "@playwright/test";

// Seeded in docs/performance.md. Quiet fixture medians are 1-1.5 ms; the ceiling leaves room for
// parallel E2E workers and slower CI runners while catching a read that starts doing real work.
const readBudgetMs = 25;
const readRoutes = [
  "/api/preferences",
  "/api/preferences/options",
  "/api/players",
  "/api/runs/latest",
  "/api/runs?limit=500",
  "/api/workflow/progress",
  "/api/workflow/notifications",
  "/api/review",
  "/api/retrospectives",
  "/api/settings",
];
const bundleBudgetBytes = 158_000;

test("key API reads stay within their fixture budgets", async ({ request }, testInfo) => {
  for (const route of readRoutes) {
    const samples: number[] = [];
    for (let i = 0; i < 10; i++) {
      const start = performance.now();
      const response = await request.get(route);
      await response.body();
      const elapsed = performance.now() - start;
      expect(response.ok(), route).toBe(true);
      if (i > 0) samples.push(elapsed);
      await response.dispose();
    }
    samples.sort((a, b) => a - b);
    const median = samples[4]!;
    testInfo.annotations.push({ type: "median-ms", description: `${route} ${median.toFixed(1)}` });
    expect.soft(median, route).toBeLessThanOrEqual(readBudgetMs);
  }
});

test("the compressed production JavaScript and CSS stay within the bundle budget", () => {
  const files = readdirSync("dist", { recursive: true, encoding: "utf-8" })
    .filter((path) => /\.(js|css)$/.test(path));
  expect(files.some((path) => path.endsWith(".js"))).toBe(true);
  expect(files.some((path) => path.endsWith(".css"))).toBe(true);
  const compressedBytes = files.reduce((bytes, path) => bytes + gzipSync(readFileSync(`dist/${path}`)).length, 0);
  expect(compressedBytes).toBeLessThanOrEqual(bundleBudgetBytes);
});

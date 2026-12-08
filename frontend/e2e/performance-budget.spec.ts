import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { expect, test } from "@playwright/test";

// Seeded in docs/performance.md. Use the median of warmed requests to limit CI jitter.
const readBudgetsMs = {
  "/api/preferences": 6,
  "/api/preferences/options": 6,
  "/api/players": 6,
  "/api/runs/latest": 6,
  "/api/runs?limit=500": 6,
  "/api/workflow/progress": 6,
  "/api/workflow/notifications": 6,
  "/api/review": 6,
  "/api/retrospectives": 6,
  "/api/settings": 6,
};
const bundleBudgetBytes = 156_000;

test("key API reads stay within their fixture budgets", async ({ request }) => {
  for (const [route, budget] of Object.entries(readBudgetsMs)) {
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
    expect.soft(samples[4]!, route).toBeLessThanOrEqual(budget);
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

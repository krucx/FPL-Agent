import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { expect, test } from "@playwright/test";

// The agreed targets (#182): API reads under 200 ms and a first page load under 1 s on the
// profile data. The fixture is far smaller than real data, so reads get a tighter ceiling: quiet
// fixture medians are 1-3 ms and the ceiling leaves room for slower CI runners while catching a
// read that starts doing real work, such as recomputing the Review. See docs/performance.md.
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
  "/api/images/status",
];
const firstLoadBudgetMs = 1_000;
const firstLoads = [
  { path: "/?stage=data", ready: "Data stage" },
  { path: "/?stage=plan", ready: "Plan stage" },
  { path: "/?stage=approval", ready: "Approval stage" },
  { path: "/settings/strategy", ready: null },
];
// What the first page load fetches (the entry script and its styles): 158,962 bytes before
// Settings and the component reference were split out (#182), 138,115 after. Every chunk
// together is a little larger than one file was, because each file is compressed on its own.
// Raised from 140,000 for the notes' citations of "Cards and experts" (#200), whose section
// loads in its own chunk: 139,824 before, about 140,050 after.
const firstLoadBundleBytes = 140_500;
// Raised from 163,000 for the Retrospective's team and trends parts (#199): 164,103 after.
// Raised from 165,000 for its cards and experts part (#200): 165,812 after.
// Raised from 167,000 for the Lesson cards, which load in their own chunk: 168,469 after.
// Raised from 169,500 for the replacement modal and its Radix dialog, which load in their own chunk: 172,730 after.
const bundleBudgetBytes = 173_500;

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

test("Run reads leave out every player's Projection and large reads are compressed", async ({ request }) => {
  const history = await request.get("/api/runs?limit=500", { headers: { "Accept-Encoding": "gzip" } });
  const runs = (await history.json()) as Array<Record<string, unknown>>;
  expect(runs.length).toBeGreaterThan(0);
  for (const run of runs) expect(Object.keys(run)).not.toContain("projections");
  expect(Object.keys(await (await request.get("/api/runs/latest")).json())).not.toContain("projections");
  const players = await request.get("/api/players", { headers: { "Accept-Encoding": "gzip" } });
  expect(players.headers()["content-encoding"]).toBe("gzip");
});

test("each first page load is ready within a second", async ({ browser }, testInfo) => {
  for (const { path, ready } of firstLoads) {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await context.newPage();
    const started = Date.now();
    await page.goto(path, { waitUntil: "commit" });
    if (ready) await page.getByRole("region", { name: ready, exact: true }).waitFor();
    else await page.getByRole("textbox", { name: "Strategy" }).waitFor();
    const elapsed = Date.now() - started;
    testInfo.annotations.push({ type: "first-load-ms", description: `${path} ${elapsed}` });
    expect.soft(elapsed, path).toBeLessThanOrEqual(firstLoadBudgetMs);
    await context.close();
  }
});

test("the compressed production JavaScript and CSS stay within the bundle budgets", () => {
  const gzipped = (path: string) => gzipSync(readFileSync(`dist/${path}`)).length;
  const files = readdirSync("dist", { recursive: true, encoding: "utf-8" })
    .filter((path) => /\.(js|css)$/.test(path));
  expect(files.some((path) => path.endsWith(".js"))).toBe(true);
  expect(files.some((path) => path.endsWith(".css"))).toBe(true);
  const page = readFileSync("dist/index.html", "utf-8");
  const firstLoad = [...page.matchAll(/(?:src|href)="\/(assets\/[^"]+\.(?:js|css))"/g)].map((match) => match[1]!);
  expect(firstLoad.length).toBeGreaterThanOrEqual(2);
  expect(firstLoad.reduce((bytes, path) => bytes + gzipped(path), 0)).toBeLessThanOrEqual(firstLoadBundleBytes);
  expect(files.reduce((bytes, path) => bytes + gzipped(path), 0)).toBeLessThanOrEqual(bundleBudgetBytes);
});

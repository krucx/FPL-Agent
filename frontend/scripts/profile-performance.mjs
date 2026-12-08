import { spawn } from "node:child_process";
import console from "node:console";
import { randomUUID } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { performance } from "node:perf_hooks";
import process from "node:process";
import { setTimeout as delay } from "node:timers/promises";
import { TextDecoder } from "node:util";
import { gzipSync } from "node:zlib";
import { chromium } from "@playwright/test";

const [source, port = "18777", repetitions = "3", scenario] = process.argv.slice(2);
const finalPrior = scenario === "--final-prior";
if (!source || !/^\d{5}$/.test(port) || Number(port) < 10000 || Number(port) > 65535
  || !/^[1-9]\d?$/.test(repetitions) || (scenario && !finalPrior)) {
  throw new Error("Usage: node scripts/profile-performance.mjs DATA_COPY [PORT] [REPETITIONS] [--final-prior]");
}

const base = "http://127.0.0.1:" + port;
const nonce = randomUUID();
const start = performance.now();
const server = spawn("uv", [
  "run", "python", "tests/performance_server.py", resolve(source), resolve("dist"), port, nonce,
  ...(finalPrior ? ["--final-prior"] : []),
], { cwd: "../backend", detached: true, stdio: ["ignore", 2, 2] });
let startupError;
server.on("error", (error) => { startupError = error; });

const median = (values) => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];
const ms = (value) => value.toFixed(1);
const api = new Map();
const action = [];
const screens = [];

async function request(method, path, body) {
  const started = performance.now();
  const response = await globalThis.fetch(base + path, {
    method,
    ...(body === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    signal: globalThis.AbortSignal.timeout(90_000),
  });
  const raw = await response.arrayBuffer();
  const elapsed = performance.now() - started;
  if (response.headers.get("X-FPL-Performance-Replay") !== nonce) throw new Error("Replay server identity mismatch");
  const json = response.headers.get("Content-Type")?.startsWith("application/json")
    ? JSON.parse(new TextDecoder().decode(raw)) : null;
  // Node's fetch asks for gzip and decodes it; Content-Length is what crossed the wire.
  const wire = Number(response.headers.get("Content-Length") ?? raw.byteLength);
  return { status: response.status, bytes: raw.byteLength, wire, elapsed, json };
}

async function measure(method, route, { path = route, body, count = method === "GET" ? 7 : 1 } = {}) {
  const samples = api.get(method + " " + route) ?? [];
  let result;
  for (let i = 0; i < count; i++) {
    result = await request(method, path, body);
    samples.push(result);
  }
  api.set(method + " " + route, samples);
  return result;
}

async function until(read, ready, label) {
  const deadline = performance.now() + 90_000;
  do {
    const value = await read();
    if (ready(value)) return value;
    await delay(25);
  } while (performance.now() < deadline);
  throw new Error("Timed out waiting for " + label);
}

async function screen(browser, name, url, ready) {
  const first = [], revisit = [];
  for (let i = 0; i < Number(repetitions); i++) {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    try {
      const page = await context.newPage();
      const paint = () => page.evaluate(() => new Promise((resolvePaint) => {
        globalThis.requestAnimationFrame(() => {
          globalThis.requestAnimationFrame(() => resolvePaint(globalThis.performance.now()));
        });
      }));
      await page.goto(base + url, { waitUntil: "commit" });
      await ready(page).waitFor({ timeout: 12_000 });
      first.push(await paint());

      const other = url.startsWith("/settings") ? "Workflow" : "Settings";
      await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: other }).click();
      await page.getByRole("heading", other === "Workflow" ? { level: 1 } : { name: "Settings", exact: true }).waitFor();
      const started = await page.evaluate(() => globalThis.performance.now());
      await page.goBack({ waitUntil: "commit" });
      await ready(page).waitFor({ timeout: 12_000 });
      const finished = await paint();
      if (finished < started) throw new Error("Revisit unexpectedly reloaded the document");
      revisit.push(finished - started);
    } finally {
      await context.close();
    }
  }
  screens.push([name, ms(median(first)), ms(median(revisit))]);
}

const heading = (name) => (page) => page.getByRole("heading", { name, exact: true }).first();
const stage = (name) => (page) => page.getByRole("region", { name: name + " stage", exact: true });
const runRoute = "/api/runs/{run_id}";
const planRoute = "/api/plans/{plan_id}";
const retroRoute = "/api/retrospectives/{gameweek}";

async function profile(browser) {
  const { json: options } = await measure("GET", "/api/preferences/options");
  const { gameweek } = options;
  const { json: history } = await measure("GET", "/api/runs", { path: "/api/runs?limit=500" });
  const past = history.find((run) => run.gameweek < gameweek && run.plan);
  const { json: retrospective } = await measure("GET", "/api/retrospectives");
  const prior = retrospective.retrospectives.findLast((report) => report.gameweek < gameweek);
  for (const route of [
    "/api/health", "/api/players", "/api/preferences", "/api/settings", "/api/schedule",
    "/api/images/status", "/api/images/warmup", "/api/workflow/notifications",
    "/api/workflow/progress", "/api/metrics", "/metrics",
  ]) await measure("GET", route);

  await screen(browser, "Data", "/?stage=data", heading("Data"));
  if (past) {
    const prefix = "/?gw=" + past.gameweek + "&stage=";
    await screen(browser, "History · Runs", prefix + "runs", heading("Runs"));
    await screen(browser, "History · Plan", prefix + "plan", heading("Saved Plan"));
    await screen(browser, "History · Retrospective", prefix + "retrospective", (page) => page.locator(".retro-page .retro-table-wrap").first());
  }
  const sections = {
    strategy: "Strategy and presets", bets: "Conviction bets", formation: "Formation",
    transfers: "Transfers and hits", reminders: "Reminders and automation",
    ai: "AI and Lessons", appearance: "Appearance and connection",
  };
  for (const [name, title] of Object.entries(sections)) {
    await screen(browser, "Settings · " + title, "/settings/" + name, heading(title));
  }
  await screen(browser, "Component reference", "/components", heading("Component reference"));
  await screen(browser, "Page not found", "/missing-page", (page) => page.getByText("Page not found."));

  const { json: prefs } = await request("GET", "/api/preferences");
  await measure("PUT", "/api/preferences", { body: prefs.preferences });
  const { json: settings } = await request("GET", "/api/settings");
  await measure("PUT", "/api/settings", { body: { ...settings, dry_run: true } });
  await measure("POST", "/api/settings/llm-status");

  const launchedAt = performance.now();
  const started = await measure("POST", "/api/runs");
  if (started.status !== 202) throw new Error("Start Run returned " + started.status);
  const runPath = "/api/runs/" + started.json.run_id;
  const timedStage = async (label, from) => {
    const result = await until(
      async () => (await request("GET", runPath)).json,
      (run) => run.status !== "running",
      label,
    );
    action.push([label, ms(performance.now() - from), result.status]);
    return result;
  };
  let run = await timedStage("Start Run to Data complete", launchedAt);
  if (run.stage === "prior_retrospective") {
    await screen(browser, "Prior Retrospective", "/?stage=prior_retrospective", stage("Prior Retrospective"));
  }
  await measure("POST", runRoute + "/prior-retrospective", {
    path: runPath + "/prior-retrospective", body: { action: "bypass", acknowledged: true },
  });
  await screen(browser, "Strategy", "/?stage=strategy", heading("Strategy"));
  const strategyAt = performance.now();
  await measure("POST", runRoute + "/strategy", { path: runPath + "/strategy", body: {} });
  run = await timedStage("Continue Strategy to Shortlist ready", strategyAt);
  await screen(browser, "Swipes", "/?stage=swipes", (page) => page.locator(".swipe"));
  const target = run.shortlist?.find((item) => item.category === "transfer") ?? run.shortlist?.[0];
  const reactions = target ? [{ player_id: target.player_id, kind: "skip" }] : [];
  const swipe = { path: runPath + "/swipes", body: { reactions, acknowledged: true } };
  await measure("PUT", runRoute + "/swipes", swipe);
  const resume = { path: runPath + "/continue", body: { acknowledged: true } };
  const planAt = performance.now();
  await measure("POST", runRoute + (finalPrior ? "/swipes" : "/continue"), finalPrior ? swipe : resume);
  run = await timedStage("Continue Swipes to Plan ready", planAt);
  if (run.status !== "done") throw new Error("Replay did not produce a Plan");
  await measure("POST", runRoute + (finalPrior ? "/continue" : "/swipes"), finalPrior ? resume : swipe);
  await measure("POST", runRoute + "/retry", { path: runPath + "/retry" });
  await measure("GET", runRoute, { path: runPath });
  await measure("GET", "/api/runs/latest");

  // Measure the first Review separately. The repeat GETs exercise its remembered Plan.
  await measure("GET", "/api/review (cold)", { path: "/api/review", count: 1 });
  await screen(browser, "Plan", "/?stage=plan", heading("Plan"));
  const { json: review } = await measure("GET", "/api/review");
  let planId = review.plan.id;
  const currentPlan = (suffix) => "/api/plans/" + planId + "/" + suffix;
  await measure("POST", "/api/review/revalidate");
  const captain = review.plan.xi.find(({ id }) => id !== review.plan.captain.id && id !== review.plan.vice_captain.id);
  await measure("POST", planRoute + "/edit", {
    path: currentPlan("edit"), body: { captain: captain.id },
  });
  const { plan: checkedPlan } = (await request("GET", "/api/review")).json;
  planId = checkedPlan.id;
  await screen(browser, "Approval", "/?stage=approval", (page) => page.getByRole("button", { name: "Confirm approval" }));
  const approval = await measure("POST", planRoute + "/approve", {
    path: currentPlan("approve"), body: { play_chip: Boolean(checkedPlan.chip) },
  });
  if (approval.status !== 200) throw new Error("Approve returned " + approval.status);
  await measure("GET", "/api/actions/{kind}", { path: "/api/actions/approve" });
  await screen(browser, "Apply", "/?stage=apply", (page) => page.getByRole("region", { name: "Manual checklist" }));
  await measure("GET", "/api/apply");
  await measure("PUT", "/api/apply/checklist", { body: { plan_id: planId, done: [] } });
  await measure("POST", "/api/apply/confirm", { body: { plan_id: planId, confirm: true } });
  await measure("POST", "/api/apply/check", { body: { plan_id: planId } });
  await screen(browser, "Retrospective", "/?stage=retrospective", (page) => page.getByText("Available when Gameweek " + gameweek + " finishes."));

  const finishedWeek = prior?.gameweek ?? gameweek - 1;
  const retroPath = "/api/retrospectives/" + finishedWeek;
  await measure("GET", retroRoute, { path: retroPath });
  const jobAt = performance.now();
  const job = await measure("POST", retroRoute, { path: retroPath });
  if (job.status === 202) {
    const path = "/api/retrospective-jobs/" + job.json.job_id;
    const result = await until(
      async () => (await request("GET", path)).json,
      (value) => value.status !== "running",
      "Retrospective",
    );
    action.push(["Run saved Retrospective", ms(performance.now() - jobAt), result.status]);
    await measure("GET", "/api/retrospective-jobs/{job_id}", { path });
  }
  await measure("POST", retroRoute + "/done", { path: retroPath + "/done" });
  const { json: refreshed } = await request("GET", "/api/retrospectives");
  const lesson = refreshed.lessons[0];
  await measure("PUT", "/api/lessons/{lesson_id}", {
    path: "/api/lessons/" + (lesson?.id ?? "missing"), body: { enabled: lesson?.enabled ?? true },
  });
  const player = (await request("GET", "/api/players")).json.players[0];
  await measure("GET", "/assets/{kind}/{image_code}.png", {
    path: player?.photo_url ?? "/assets/players/missing.png",
  });
  await measure("POST", "/api/telemetry/page-timing", {
    body: { page: "workflow.data", navigation: "first", duration_ms: 1 },
  });

  const { json: schema } = await request("GET", "/openapi.json");
  const missing = Object.entries(schema.paths).flatMap(([path, handlers]) => (
    Object.keys(handlers).map((method) => method.toUpperCase() + " " + path)
  )).filter((route) => !api.has(route));
  if (missing.length) throw new Error("Unprofiled API routes: " + missing.join(", "));
}

function table(columns, rows) {
  console.log("| " + columns.join(" | ") + " |");
  console.log("| " + columns.map(() => "---").join(" | ") + " |");
  for (const row of rows) console.log("| " + row.join(" | ") + " |");
  console.log("");
}

let browser;
try {
  await until(
    () => {
      if (startupError) throw startupError;
      if (server.exitCode !== null) throw new Error("Replay server exited before it became ready");
      return request("GET", "/api/health").catch(() => null);
    },
    (result) => result?.status === 200,
    "owned offline replay server",
  );
  console.log("Backend launch to first HTTP health response: " + ms(performance.now() - start) + " ms.\n");
  browser = await chromium.launch();
  await profile(browser);
} finally {
  await browser?.close();
  if (server.pid && server.exitCode === null) process.kill(-server.pid, "SIGTERM");
  table(["Screen", "First render (ms)", "SPA revisit (ms)"], screens);
  table(["Action", "Elapsed to completion (ms)", "Outcome"], action);
  table(["API request", "Median (ms)", "Body bytes", "Sent bytes", "HTTP"], [...api].map(([route, samples]) => [
    "‘" + route + "’", ms(median(samples.map((sample) => sample.elapsed))),
    median(samples.map((sample) => sample.bytes)), median(samples.map((sample) => sample.wire)),
    [...new Set(samples.map((sample) => sample.status))].join(", "),
  ]));
  const files = readdirSync("dist/assets").filter((file) => /\.(js|css)$/.test(file));
  table(["Asset", "Raw bytes", "Gzip bytes"], files.map((file) => {
    const contents = readFileSync("dist/assets/" + file);
    return [file, contents.length, gzipSync(contents).length];
  }));
}

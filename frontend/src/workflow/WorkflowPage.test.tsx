import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { review } from "../review/fixtures";

type Reply = { status?: number; json: unknown };
let routes: Record<string, () => Reply>;
let calls: string[];

const run = (patch: Record<string, unknown> = {}) => ({
  run_id: "r14", status: "done", started_at: "2026-12-04T12:00:00Z", gameweek: 14, approved: false,
  plan: { transfers: [] }, rules: null, explanation: null, notices: [], lessons_applied: [], failure: null,
  shortlist: [], swipes: [], llm_calls: 1, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60, ...patch,
});

const pastRun = run({
  run_id: "r12", gameweek: 12, started_at: "2026-11-20T10:00:00Z", approved: true, trace_url: null,
  plan: {
    gameweek: 12, transfers: [{ out_id: 1, out_name: "Saka", in_id: 2, in_name: "Palmer", sell_price: 100, buy_price: 105, points_diff: 4 }],
    starting_xi: [2, 3], bench: [4], captain: 2, vice_captain: 3, hit_cost: 4, bank_after: 5, projected_points: 61.5, net_gain: 3.2,
    names: { "2": "Palmer", "3": "Isak", "4": "Dubravka" }, warnings: [],
  },
});

const applyState = (patch: Record<string, unknown> = {}) => ({
  plan_id: "plan1", gameweek: 14, phase: "approved", approved_at: "2026-12-04T12:05:00Z", chip: null,
  changes: {
    transfers: [{ out: { id: 1, name: "Saka", price: 100 }, in: { id: 2, name: "Palmer", price: 105 } }],
    xi: [{ id: 2, name: "Palmer" }], bench: [{ id: 4, name: "Dubravka" }],
    captain: { id: 2, name: "Palmer" }, vice_captain: { id: 3, name: "Isak" }, hit_cost: 0, bank_after: 5,
  },
  checklist: { fpl_url: "https://fantasy.premierleague.com/transfers", steps: [{ n: 1, text: "Make the transfer" }], done: [] },
  outcome: null, dry_run: true, transfers_write_verified: false, valid: true, reasons: [], ...patch,
});

beforeEach(() => {
  calls = [];
  routes = {
    "GET /api/settings": () => ({ json: { theme: "system" } }),
    "GET /api/preferences/options": () => ({ json: { gameweek: 14, positions: [] } }),
    "GET /api/preferences": () => ({ json: { preferences: { strategy: "Back secure starters.", presets: ["safe"], conviction_bets: [], formation: [], hit_policy: { margin: null, max_hits: null }, horizon: 5 }, presets: [{ key: "safe", label: "Play safe", description: "", rules: {} }] } }),
    "GET /api/players": () => ({ json: { gameweek: 14, snapshot_time: "2026-12-04T11:00:00Z", players: [] } }),
    "GET /api/runs/latest": () => ({ json: run() }),
    "GET /api/runs?limit=500": () => ({ json: [run(), pastRun] }),
    "GET /api/review": () => ({ json: review }),
    "POST /api/review/revalidate": () => ({ json: { stale: false, reasons: [] } }),
    "POST /api/plans/plan1/approve": () => {
      routes["GET /api/runs/latest"] = () => ({ json: run({ approved: true, apply_outcome: { plan_id: "plan1", phase: "approved" } }) });
      return { json: applyState() };
    },
    "GET /api/apply": () => ({ json: applyState() }),
    "GET /api/retrospectives": () => ({ json: { retrospectives: [], lessons: [], auto_error: null } }),
  };
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value) });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    calls.push(key);
    const handler = routes[key];
    if (!handler) return new Response("{}", { status: 404 });
    const reply = handler();
    return new Response(JSON.stringify(reply.json), { status: reply.status ?? 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

const open = (path = "/") => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
const stageMap = () => screen.findByRole("navigation", { name: "Gameweek stages" });
const stageNames = (map: HTMLElement) => within(map).getAllByRole("link").map((link) => link.textContent);

test("Workflow and Settings are the only main areas", async () => {
  open();
  const nav = screen.getByRole("navigation", { name: "Main navigation" });
  expect(within(nav).getAllByRole("link").map((link) => link.textContent)).toEqual(["Workflow", "Settings"]);
});

test("an older Run's completion opens its saved Plan even in the current Gameweek", async () => {
  const user = userEvent.setup();
  const saved = { ...pastRun, gameweek: 14, plan: { ...pastRun.plan, gameweek: 14 } };
  routes["GET /api/runs?limit=500"] = () => ({ json: [run(), saved] });
  routes["GET /api/workflow/notifications"] = () => ({ json: [{
    id: "run_succeeded:r12", kind: "run_succeeded", gameweek: 14, run_id: "r12",
    occurred_at: "2026-12-04T12:00:00Z",
  }] });

  open("/?stage=data");
  await user.click(screen.getByRole("button", { name: /^Notifications/ }));
  await user.click(await screen.findByRole("link", { name: /Run complete/ }));
  const stage = await screen.findByRole("region", { name: "Plan stage" });
  expect(stage.textContent).toContain("Saka → Palmer");

  expect(calls).not.toContain("GET /api/review");
  await user.click(screen.getByRole("link", { name: "Back to the current Run" }));
  await screen.findByText("GAMEWEEK WORKFLOW");
});

const failedNotice = (runId: string) => ({
  id: `run_failed:${runId}`, kind: "run_failed", gameweek: 14, run_id: runId, occurred_at: "2026-12-04T12:00:00Z",
});

test("following the current Run's failure stays on the current Run when a new one starts", async () => {
  const user = userEvent.setup();
  let latest = run({ status: "failed", plan: null, failure: { stage: "fetch", message: "FPL is down", manual_fallback: { text: "Use FPL.", url: "https://fantasy.premierleague.com/transfers" } } });
  routes["GET /api/runs/latest"] = () => ({ json: latest });
  routes["GET /api/workflow/notifications"] = () => ({ json: [failedNotice("r14")] });

  open("/?stage=strategy");
  await user.click(screen.getByRole("button", { name: /^Notifications/ }));
  await user.click(await screen.findByRole("link", { name: /Run failed/ }));
  await screen.findByRole("region", { name: "Data stage" });

  latest = run({ run_id: "r15" });
  await user.click(within(await stageMap()).getByRole("link", { name: /Strategy/ }));
  await screen.findByRole("region", { name: "Strategy stage" });
  screen.getByText("GAMEWEEK WORKFLOW");
});

test("the notification count covers only unseen ones and returns when another arrives", async () => {
  const user = userEvent.setup();
  routes["GET /api/workflow/notifications"] = () => ({ json: [failedNotice("r14")] });
  const first = open();
  const trigger = await screen.findByRole("button", { name: "Notifications 1 new" });
  await user.click(trigger);
  expect(trigger.textContent?.trim()).toBe("Notifications");
  first.unmount();

  routes["GET /api/workflow/notifications"] = () => ({ json: [failedNotice("r15"), failedNotice("r14")] });
  open();
  await screen.findByRole("button", { name: "Notifications 1 new" });
});

test("opens the current stage and names every stage's state in text", async () => {
  open();
  const map = await stageMap();
  expect(stageNames(map)).toEqual([
    "Data Done", "Strategy Done", "Swipes Done", "Plan Waiting for you", "Approval Upcoming", "Apply Upcoming", "Retrospective Upcoming",
  ]);
  expect(within(map).getByRole("link", { name: /^Plan/ }).getAttribute("aria-current")).toBe("step");
  expect(await screen.findByRole("region", { name: "Plan stage" })).toBeTruthy();
  expect(screen.getByRole("heading", { level: 1, name: "Gameweek 14" })).toBeTruthy();
});

test("shows one stage at a time and completed stages can be revisited", async () => {
  const user = userEvent.setup();
  open();
  await user.click(within(await stageMap()).getByRole("link", { name: /^Strategy/ }));
  expect(await screen.findByText("Back secure starters.")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Edit defaults in Settings" }).getAttribute("href")).toBe("/settings/strategy");
  expect(screen.queryByRole("region", { name: "Plan stage" })).toBeNull();
  await user.click(within(await stageMap()).getByRole("link", { name: /^Data/ }));
  expect(await screen.findByRole("button", { name: "Start now" })).toBeTruthy();
  expect(screen.queryByText("Back secure starters.")).toBeNull();
});

test("a background stage change leaves a completed stage open until the owner follows the Run", async () => {
  const user = userEvent.setup();
  let latest = run({ status: "running", stage: "strategy", stages: { data: "done", strategy: "running" } });
  routes["GET /api/runs/latest"] = () => ({ json: latest });
  open();
  const map = await stageMap();
  await user.click(within(map).getByRole("link", { name: "Data Done" }));
  await screen.findByRole("region", { name: "Data stage" });
  expect(screen.queryByRole("link", { name: "Go there" })).toBeNull();

  latest = run({ status: "paused", plan: null, stage: "swipes", stages: { data: "done", strategy: "done", swipes: "waiting" } });
  const follow = await screen.findByRole("link", { name: "Go there" }, { timeout: 3500 });
  expect(screen.getByText("Run moved to Swipes.").getAttribute("role")).toBe("status");
  expect(screen.getByRole("region", { name: "Data stage" })).toBeTruthy();
  expect(within(map).getByRole("link", { name: "Swipes Waiting for you" }).getAttribute("aria-current")).toBe("step");

  await user.click(follow);
  await screen.findByRole("region", { name: "Swipes stage" });
  expect(screen.queryByRole("link", { name: "Go there" })).toBeNull();
});

test("the flow moves to the Plan as soon as the Swipes are done, while the Plan is still being generated", async () => {
  const progress = (stage: string, status: string) => ({
    run_id: "r14", gameweek: 14, stage, status, detail: "", completed_tasks: [], attempt: 1, percent: null, estimate: null,
  });
  let latest = run({ status: "paused", plan: null, stage: "swipes", stages: { data: "done", strategy: "done", swipes: "waiting", plan: "pending" } });
  let live = progress("Swipes", "waiting");
  routes["GET /api/runs/latest"] = () => ({ json: latest });
  routes["GET /api/workflow/progress"] = () => ({ json: [live] });
  open();
  const map = await stageMap();
  expect(within(map).getByRole("link", { name: "Swipes Waiting for you" }).getAttribute("aria-current")).toBe("step");
  await screen.findByRole("region", { name: "Swipes stage" });

  // Another tab continues the Swipes. The saved Run can still name Swipes for a moment.
  latest = run({ status: "running", plan: null, stage: "swipes", stages: { data: "done", strategy: "done", swipes: "done", plan: "running" } });
  live = progress("Plan", "running");
  const plan = await within(map).findByRole("link", { name: "Plan In progress" }, { timeout: 3500 });
  expect(plan.getAttribute("aria-current")).toBe("step");
  expect(within(map).getByRole("link", { name: "Swipes Done" })).toBeTruthy();
  const stage = await screen.findByRole("region", { name: "Plan stage" });
  expect(stage.textContent).toContain("Preparing the Plan");
});

test("a Run waiting for Swipes makes Swipes the current stage", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: run({ status: "paused", plan: null }) });
  open();
  const map = await stageMap();
  expect(within(map).getByRole("link", { name: /^Swipes/ }).getAttribute("aria-current")).toBe("step");
  expect(await screen.findByRole("region", { name: "Swipes stage" })).toBeTruthy();
});

test("opening a future stage cannot skip required work", async () => {
  routes["GET /api/runs/latest"] = () => ({ status: 404, json: { detail: "no Run yet" } });
  const view = open("/?stage=approval");
  expect(await screen.findByText(/Run the recommendation before approving this Plan/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Confirm approval" })).toBeNull();
  expect(calls).not.toContain("POST /api/plans/plan1/check");
  view.unmount();
  const apply = open("/?stage=apply");
  expect(await screen.findByText(/Approve the Plan before Apply/)).toBeTruthy();
  apply.unmount();
  open("/?stage=swipes");
  expect(await screen.findByText(/Start a Run in Data first/)).toBeTruthy();
});

test("a Run for an earlier Gameweek does not complete this Gameweek's stages", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: run({ gameweek: 13, approved: true }) });
  open();
  const map = await stageMap();
  expect(within(map).getByRole("link", { name: /^Data/ }).getAttribute("aria-current")).toBe("step");
});

test("Approval moves on to Apply, which keeps the checklist when stages are revisited", async () => {
  const user = userEvent.setup();
  open("/?stage=plan");
  await user.click(await screen.findByRole("button", { name: "Approve" }));
  const map = await stageMap();
  expect(within(map).getByRole("link", { name: /^Approval/ }).getAttribute("aria-current")).toBe("step");
  await user.click(await screen.findByRole("button", { name: "Confirm approval" }));
  expect(await screen.findByRole("checkbox", { name: /Make the transfer/ })).toBeTruthy();
  expect(calls.filter((call) => call.startsWith("POST /api/apply"))).toEqual([]);
  await waitFor(() => expect(within(map).getByRole("link", { name: /^Apply/ }).getAttribute("aria-current")).toBe("step"));
  expect(within(map).getByRole("link", { name: /^Approval/ }).textContent).toContain("Done");
  await user.click(within(map).getByRole("link", { name: /^Data/ }));
  await user.click(within(map).getByRole("link", { name: /^Apply/ }));
  expect(await screen.findByRole("checkbox", { name: /Make the transfer/ })).toBeTruthy();
});

test("a verified Apply completes the Apply stage and moves on to the Retrospective", async () => {
  const user = userEvent.setup();
  let latest = run({ approved: true, apply_outcome: { plan_id: "plan1", phase: "approved" } });
  routes["GET /api/runs/latest"] = () => ({ json: latest });
  routes["POST /api/apply/check"] = () => {
    latest = run({ approved: true, apply_outcome: { plan_id: "plan1", phase: "verified", status: "matched" } });
    return { json: applyState({ phase: "verified" }) };
  };
  open("/?stage=apply");
  await user.click(await screen.findByRole("button", { name: "Check FPL" }));
  expect(await screen.findByRole("region", { name: "Retrospective stage" })).toBeTruthy();
  const map = await stageMap();
  expect(within(map).getByRole("link", { name: /^Retrospective/ }).getAttribute("aria-current")).toBe("step");
  expect(within(map).getByRole("link", { name: /^Apply/ }).textContent).toContain("Done");
});

test("the Gameweek selector opens a past week's saved Plan read-only", async () => {
  const user = userEvent.setup();
  open();
  const selector = await screen.findByRole("combobox", { name: "Gameweek" });
  await user.selectOptions(selector, "12");
  expect(await screen.findByRole("heading", { level: 1, name: "Gameweek 12" })).toBeTruthy();
  const plan = await screen.findByRole("region", { name: "Plan stage" });
  expect(await within(plan).findByText("Saka → Palmer")).toBeTruthy();
  expect(within(plan).getByText(/read-only/i)).toBeTruthy();
  expect(within(plan).queryByRole("button")).toBeNull();
  const map = await stageMap();
  expect(stageNames(map)).toEqual(["Runs Saved", "Plan Saved", "Retrospective Pending"]);
  await user.click(within(map).getByRole("link", { name: /^Runs/ }));
  expect(await screen.findByRole("table", { name: "Saved Runs" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Run now" })).toBeNull();
});

test("a past week's pending Retrospective can be run", async () => {
  routes["GET /api/retrospectives/12"] = () => ({ json: { gameweek: 12, state: "ready", job_id: null } });
  routes["POST /api/retrospectives/12"] = () => ({ status: 202, json: { job_id: "j" } });
  routes["GET /api/retrospective-jobs/j"] = () => ({ json: { status: "running", progress: { stage: "compare", context: "Comparing.", percent: 50, state: "running" } } });
  const user = userEvent.setup();
  open("/?gw=12&stage=retrospective");
  await user.click(await screen.findByRole("button", { name: "Run Retrospective for Gameweek 12" }));
  await waitFor(() => expect(calls).toContain("POST /api/retrospectives/12"));
});

test("a generated Retrospective is marked for review until Done, on the selector and the stage map", async () => {
  let reviewedAt: string | null = null;
  routes["GET /api/retrospectives"] = () => ({ json: { retrospectives: [{ gameweek: 12, reviewed_at: reviewedAt, actual_points: 50, projected_points: null, projection_delta: null, bench_points: 0, captain: { chosen: null, best: null, points_lost: null }, hit: { cost: 0, gain: 0 }, chip: null, narrative: { went_well: [], went_wrong: [], improve: [], source: "deterministic" } }], lessons: [], lessons_enabled: true, auto_error: null } });
  routes["GET /api/retrospectives/12"] = () => ({ json: { gameweek: 12, state: reviewedAt ? "done" : "review", job_id: null } });
  routes["POST /api/retrospectives/12/done"] = () => { reviewedAt = "2026-12-07T10:00:00Z"; return { json: {} }; };
  const user = userEvent.setup();
  open("/?gw=12&stage=retrospective");
  const map = await stageMap();
  await waitFor(() => expect(stageNames(map)).toContain("Retrospective To review"));
  expect(screen.getByRole("option", { name: "GW 12 · to review" })).toBeTruthy();
  await user.click(await screen.findByRole("button", { name: "Done" }));
  await waitFor(() => expect(stageNames(map)).toContain("Retrospective Done"));
  expect(screen.getByRole("option", { name: "GW 12" })).toBeTruthy();
});

test("legacy links open the matching Workflow stage", async () => {
  for (const [path, stage] of [["/swipe", "Swipes"], ["/retrospective", "Retrospective"], ["/history", "Data"], ["/run", "Data"]]) {
    const view = open(path);
    expect(await screen.findByRole("region", { name: `${stage} stage` })).toBeTruthy();
    view.unmount();
  }
});

const approve = async (user: ReturnType<typeof userEvent.setup>) => {
  open("/?stage=plan");
  await user.click(await screen.findByRole("button", { name: "Approve" }));
  await user.click(await screen.findByRole("button", { name: "Confirm approval" }));
  await screen.findByRole("checkbox", { name: /Make the transfer/ });
};

test("a newer Run needs its own Approval before Apply", async () => {
  const user = userEvent.setup();
  await approve(user);
  routes["GET /api/runs/latest"] = () => ({ json: run({ run_id: "newer" }) });
  await user.click(within(await stageMap()).getByRole("link", { name: /^Data/ }));
  await user.click(within(await stageMap()).getByRole("link", { name: /^Apply/ }));
  expect(await screen.findByText(/Approve the Plan before Apply/)).toBeTruthy();
});

test("editing the Plan after Approval withdraws it and Apply needs a fresh Approval", async () => {
  routes["POST /api/plans/plan1/edit"] = () => {
    routes["GET /api/runs/latest"] = () => ({ json: run() });
    return { json: { ...review.plan, id: "edited" } };
  };
  const user = userEvent.setup();
  await approve(user);
  await user.click(within(await stageMap()).getByRole("link", { name: /^Plan/ }));
  expect(await screen.findByText(/This Plan is approved\. Editing it withdraws the Approval/)).toBeTruthy();
  const proposed = await screen.findByRole("region", { name: "Proposed team" });
  await user.click(screen.getByRole("button", { name: "Pick up captain badge" }));
  await user.click(within(proposed).getByTestId("player-2"));
  await waitFor(() => expect(calls).toContain("POST /api/plans/plan1/edit"));
  expect(await screen.findByText(/its Approval was withdrawn/)).toBeTruthy();
  await user.click(within(await stageMap()).getByRole("link", { name: /^Apply/ }));
  expect(await screen.findByText(/Approve the Plan before Apply/)).toBeTruthy();
});

test("the stage map says which stage is showing", async () => {
  open("/?stage=data");
  const map = await stageMap();
  expect(within(map).getByRole("link", { name: /^Data/ }).getAttribute("aria-current")).toBe("page");
  expect(within(map).getByRole("link", { name: /^Plan/ }).getAttribute("aria-current")).toBe("step");
});

test("returning to the Workflow does not wait for FPL again", async () => {
  const user = userEvent.setup();
  open("/?stage=plan");
  await stageMap();
  await user.click(screen.getByRole("link", { name: "Settings" }));
  await screen.findByRole("complementary", { name: "Settings sections" }, { timeout: 5000 }); // a separate chunk
  const answered = vi.mocked(fetch).getMockImplementation()!;
  vi.stubGlobal("fetch", vi.fn((url: string, init?: RequestInit) => url === "/api/preferences/options" ? new Promise<Response>(() => {}) : answered(url, init)));
  await user.click(screen.getByRole("link", { name: "Workflow" }));
  expect(await stageMap()).toBeTruthy();
});

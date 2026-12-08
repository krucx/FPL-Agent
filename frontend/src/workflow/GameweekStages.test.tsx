import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { clearReviewMemoryCache } from "../review/ReviewPage";
import { review } from "../review/fixtures";
import { clearWorkflowMemory } from "./WorkflowPage";

type Reply = { status?: number; json: unknown };
let bodies: Record<string, unknown>;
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

beforeEach(() => {
  clearReviewMemoryCache();
  clearWorkflowMemory();
  calls = [];
  bodies = {};
  routes = {
    "GET /api/settings": () => ({ json: { theme: "system" } }),
    "GET /api/preferences/options": () => ({ json: { gameweek: 14, positions: [] } }),
    "GET /api/preferences": () => ({ json: { preferences: { strategy: "Back secure starters.", presets: ["safe"], conviction_bets: [], formation: [], hit_policy: { margin: null, max_hits: null }, horizon: 5 }, presets: [{ key: "safe", label: "Play safe", description: "", rules: {} }] } }),
    "GET /api/players": () => ({ json: { gameweek: 14, snapshot_time: "2026-12-04T11:00:00Z", players: [] } }),
    "GET /api/runs/latest": () => ({ json: run() }),
    "GET /api/runs?limit=500": () => ({ json: [run(), pastRun] }),
    "GET /api/review": () => ({ json: review }),
    "POST /api/review/revalidate": () => ({ json: { stale: false, reasons: [] } }),
    "POST /api/plans/plan1/check": () => ({ json: { valid: true, reasons: [] } }),
    "POST /api/plans/plan1/approve": () => ({ json: { approved: true, checklist: { fpl_url: "https://fantasy.premierleague.com/transfers", steps: [{ n: 1, text: "Make the transfer" }] } } }),
    "GET /api/retrospectives": () => ({ json: { retrospectives: [], lessons: [], auto_error: null } }),
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    calls.push(key);
    if (init?.body) bodies[key] = JSON.parse(String(init.body));
    const handler = routes[key];
    if (!handler) return new Response("{}", { status: 404 });
    const reply = handler();
    return new Response(JSON.stringify(reply.json), { status: reply.status ?? 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

const open = (path = "/") => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
const stageMap = () => screen.findByRole("navigation", { name: "Gameweek stages" });
const stageLink = async (name: string) => within(await stageMap()).getByRole("link", { name: new RegExp(`^${name}`) });

const sources = [
  { id: "fpl", label: "FPL data (players, prices, fixtures)", required: true, status: "ok", detail: "Gameweek 14", fetched_at: "2026-12-04T11:58:00Z" },
  { id: "team", label: "Your FPL team", required: true, status: "ok", detail: "15 players", fetched_at: "2026-12-04T11:58:30Z" },
  { id: "priors", label: "Last season's history", required: false, status: "disabled", detail: "Off", fetched_at: null },
  { id: "odds", label: "Betting odds", required: false, status: "warning", detail: "Betting odds unavailable; the Run continued (TimeoutError).", fetched_at: null },
];
const stages = (patch: Record<string, string>) => ({ data: "done", strategy: "done", swipes: "done", plan: "done", ...patch });
const atStrategy = () => run({ status: "paused", plan: null, stage: "strategy", stages: stages({ strategy: "waiting", swipes: "pending", plan: "pending" }), sources, strategy_override: null });

test("with no Run, Data offers a single Start now action and follows the Run to Strategy", async () => {
  const user = userEvent.setup();
  routes["GET /api/runs/latest"] = () => ({ status: 404, json: { detail: "no Run yet" } });
  routes["POST /api/runs"] = () => {
    routes["GET /api/runs/latest"] = () => ({ json: atStrategy() });
    return { json: { run_id: "r14" } };
  };
  open("/?stage=data");
  const start = await screen.findByRole("button", { name: "Start now" });
  expect(screen.getAllByRole("button", { name: /Start|Run now/ })).toHaveLength(1);
  await user.click(start);
  expect(calls).toContain("POST /api/runs");
  expect(await screen.findByRole("region", { name: "Strategy stage" })).toBeTruthy();
  expect((await stageLink("Strategy")).getAttribute("aria-current")).toBe("step");
});

test("a missed schedule in Data waits for the owner to start the Run", async () => {
  const user = userEvent.setup();
  routes["GET /api/schedule"] = () => ({ json: { checked_gameweek: 14, missed_gameweek: 14 } });
  routes["GET /api/runs/latest"] = () => ({ status: 404, json: { detail: "no Run yet" } });
  routes["GET /api/runs?limit=500"] = () => ({ json: [] });
  routes["POST /api/runs"] = () => {
    routes["GET /api/runs/latest"] = () => ({ json: atStrategy() });
    return { json: { run_id: "r14" } };
  };

  open("/?stage=data");
  await screen.findByText("The scheduled Run for Gameweek 14 was missed while the app was stopped.");
  expect(calls).not.toContain("POST /api/runs");
  await user.click(screen.getByRole("button", { name: "Start now" }));
  expect(await screen.findByRole("button", { name: "Continue with this Strategy" })).toBeTruthy();
  expect(calls.filter((call) => call === "POST /api/runs")).toHaveLength(1);
});

test("Data shows each source's status and freshness, and warns about optional sources", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: atStrategy() });
  open("/?stage=data");
  const table = await screen.findByRole("table", { name: "Data sources" });
  const row = (name: RegExp) => within(table).getByRole("row", { name });
  expect(within(row(/Your FPL team/)).getByText("Ready")).toBeTruthy();
  expect(within(row(/Your FPL team/)).getByText("Required")).toBeTruthy();
  expect(within(row(/Betting odds/)).getByText("Warning")).toBeTruthy();
  expect(within(row(/FPL data/)).getByText(/Dec/)).toBeTruthy();
  expect(screen.getByRole("status", { name: "Data warnings" }).textContent).toMatch(/Betting odds unavailable/);
  expect(screen.queryByRole("button", { name: "Start now" })).toBeNull();
  expect(screen.getByRole("link", { name: "Continue to Strategy" })).toBeTruthy();
});

test("unavailable required data blocks the Plan and can be retried", async () => {
  const user = userEvent.setup();
  const failedSources = [{ ...sources[0] }, { ...sources[1], status: "failed", detail: "Could not get your FPL team after 3 tries: down", fetched_at: null }];
  routes["GET /api/runs/latest"] = () => ({ json: run({ status: "failed", plan: null, stage: "data", stages: stages({ data: "failed", strategy: "pending", swipes: "pending", plan: "pending" }), sources: failedSources, failure: { stage: "fetch", message: "Could not get your FPL team after 3 tries: down", manual_fallback: { text: "Nothing was changed.", url: "https://fantasy.premierleague.com/transfers" } } }) });
  routes["POST /api/runs/r14/retry"] = () => ({ json: { run_id: "r14" } });
  open("/?stage=data");
  expect((await screen.findByRole("alert")).textContent).toMatch(/Plan cannot be prepared/);
  await user.click(screen.getByRole("button", { name: "Retry data" }));
  expect(calls).toContain("POST /api/runs/r14/retry");
  expect(within(await stageMap()).getByRole("link", { name: /^Data/ }).textContent).toContain("Failed");
  expect((await stageLink("Plan")).textContent).toContain("Upcoming");
});

test("Strategy shows the saved default and continuing unchanged keeps it", async () => {
  const user = userEvent.setup();
  let latest = atStrategy();
  routes["GET /api/runs/latest"] = () => ({ json: latest });
  routes["POST /api/runs/r14/strategy"] = () => {
    latest = run({ status: "running", plan: null, stage: "swipes", stages: stages({ swipes: "running", plan: "pending" }) });
    return { json: latest };
  };
  open();
  expect((await stageLink("Strategy")).getAttribute("aria-current")).toBe("step");
  expect(await screen.findByText("Back secure starters.")).toBeTruthy();
  expect(screen.getByText("Saved default")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Continue with this Strategy" }));
  expect(bodies["POST /api/runs/r14/strategy"]).toEqual({});
  expect(await screen.findByRole("region", { name: "Swipes stage" })).toBeTruthy();
  expect((await stageLink("Swipes")).getAttribute("aria-current")).toBe("step");
});

test("a Gameweek-only Strategy override is sent with the Run and never saved to Settings", async () => {
  const user = userEvent.setup();
  routes["GET /api/runs/latest"] = () => ({ json: atStrategy() });
  routes["POST /api/runs/r14/strategy"] = () => ({ json: atStrategy() });
  open("/?stage=strategy");
  await user.click(await screen.findByRole("button", { name: "Change for this Gameweek" }));
  const text = screen.getByLabelText("Strategy for this Gameweek");
  await user.clear(text);
  await user.type(text, "Chase the double Gameweek.");
  await user.clear(screen.getByLabelText("Horizon (Gameweeks)"));
  await user.type(screen.getByLabelText("Horizon (Gameweeks)"), "3");
  await user.click(screen.getByRole("button", { name: "Use for this Gameweek" }));
  expect(bodies["POST /api/runs/r14/strategy"]).toEqual({ override: { strategy: "Chase the double Gameweek.", presets: ["safe"], horizon: 3 } });
  expect(calls).not.toContain("PUT /api/preferences");
});

test("an active override is shown as this Gameweek's Strategy", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: { ...atStrategy(), strategy_override: { strategy: "Chase the double Gameweek.", presets: [], horizon: 3 } } });
  open("/?stage=strategy");
  expect(await screen.findByText("Chase the double Gameweek.")).toBeTruthy();
  expect(screen.getByText("This Gameweek only")).toBeTruthy();
  expect(screen.getByText("3 Gameweeks")).toBeTruthy();
});

test("changing Strategy after Swipes warns that later stages become stale", async () => {
  const user = userEvent.setup();
  routes["POST /api/runs/r14/strategy"] = () => {
    const recomputing = run({ status: "running", stage: "swipes", stages: stages({ swipes: "stale", plan: "stale" }) });
    routes["GET /api/runs/latest"] = () => ({ json: recomputing });
    return { json: recomputing };
  };
  open();
  await user.click(await stageLink("Strategy"));
  await user.click(await screen.findByRole("button", { name: "Change for this Gameweek" }));
  expect(screen.getByText(/Swipes and the Plan become stale/)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Use for this Gameweek" }));
  expect(calls).toContain("POST /api/runs/r14/strategy");
  expect(await screen.findByRole("region", { name: "Swipes stage" })).toBeTruthy();
  expect((await stageLink("Swipes")).getAttribute("aria-current")).toBe("step");
});

test("the stage map names stale and bypassed stages", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: run({ status: "paused", stage: "swipes", stages: stages({ strategy: "bypassed", swipes: "waiting", plan: "stale" }), shortlist: [] }) });
  open();
  expect((await stageLink("Strategy")).textContent).toContain("Bypassed");
  expect((await stageLink("Plan")).textContent).toContain("Stale");
  expect((await stageLink("Swipes")).getAttribute("aria-current")).toBe("step");
});

test("Swipes while Strategy waits offers an acknowledged bypass of the Strategy review", async () => {
  const user = userEvent.setup();
  routes["GET /api/runs/latest"] = () => ({ json: atStrategy() });
  routes["POST /api/runs/r14/strategy"] = () => ({ json: atStrategy() });
  open("/?stage=swipes");
  expect(await screen.findByText(/Strategy review is waiting/)).toBeTruthy();
  const skip = screen.getByRole("button", { name: "Continue without Strategy review" }) as HTMLButtonElement;
  expect(skip.disabled).toBe(true);
  await user.click(screen.getByRole("checkbox", { name: /saved Strategy/ }));
  await user.click(skip);
  expect(bodies["POST /api/runs/r14/strategy"]).toEqual({ bypass: true });
});

test("Swipes says the Shortlist is being prepared instead of offering another start", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: run({ status: "running", plan: null, stage: "swipes", stages: stages({ swipes: "running", plan: "pending" }) }) });
  open("/?stage=swipes");
  expect(await screen.findByText(/Preparing the Shortlist/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Start/ })).toBeNull();
});

test("the Plan cannot be opened before Swipes or an acknowledged Continue", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: atStrategy() });
  open("/?stage=plan");
  expect(await screen.findByText(/The Plan is generated after Swipes/)).toBeTruthy();
  expect(calls).not.toContain("GET /api/review");
});

test("a stale Plan says why and is not offered for review", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: run({ status: "paused", stage: "swipes", stages: stages({ swipes: "waiting", plan: "stale" }) }) });
  open("/?stage=plan");
  expect(await screen.findByText(/This Plan is stale/)).toBeTruthy();
  expect(calls).not.toContain("GET /api/review");
});

test("a generated Plan shows its explanation with the editable comparison", async () => {
  const produced = { transfers: [{ out_id: 3, in_id: 9 }], captain: 4, chip: null };
  routes["GET /api/runs/latest"] = () => ({ json: run({ stage: "plan", stages: stages({}), plan: produced, explanation: { summary: "Bring in a form midfielder.", risks: ["Rotation risk."], source: "llm" } }) });
  open("/?stage=plan");
  expect(await screen.findByText("Bring in a form midfielder.")).toBeTruthy();
  expect(screen.getByText("Rotation risk.")).toBeTruthy();
  expect(calls).toContain("GET /api/review");
});

const signInWait = () => run({
  status: "paused", plan: null, stage: "data", stages: stages({ data: "waiting", strategy: "pending", swipes: "pending", plan: "pending" }),
  sources: [{ id: "team", label: "Your FPL team", required: true, status: "failed", detail: "FPL sign-in is missing", fetched_at: null }],
});

test("a sign-in wait offers Continue in Data and keeps the Run paused while it still fails", async () => {
  const user = userEvent.setup();
  routes["GET /api/runs/latest"] = () => ({ json: signInWait() });
  routes["POST /api/runs/r14/continue"] = () => ({ status: 409, json: { detail: "FPL sign-in could not be confirmed. The Run stays paused." } });
  open();

  const data = await screen.findByRole("region", { name: "Data stage" });
  expect(within(data).queryByRole("button", { name: "Start now" })).toBeNull();
  await user.click(within(data).getByRole("button", { name: "Continue" }));

  expect((await within(data).findByRole("alert")).textContent).toContain("could not be confirmed");
  expect(calls).toContain("POST /api/runs/r14/continue");
  expect(within(data).getByRole("button", { name: "Continue" })).toBeTruthy();
});

test("a sign-in wait leaves nothing to do in Swipes until Data continues", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: signInWait() });
  open("/?stage=swipes");

  const swipes = await screen.findByRole("region", { name: "Swipes stage" });
  expect(within(swipes).getByRole("button", { name: "Go to Data" })).toBeTruthy();
});

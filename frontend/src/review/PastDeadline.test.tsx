import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { clearReviewMemoryCache, PAST_DEADLINE_RETRY_MS, ReviewPage } from "./ReviewPage";
import { review } from "./fixtures";

// Past a Deadline: the review plans the next Gameweek and never shows a failure.
type Handler = () => { status?: number; json: unknown };
let routes: Record<string, Handler>;
let calls: string[];

const run = (gameweek: number, status = "done") => ({
  run_id: `run-${gameweek}`, status, started_at: "2026-12-06T15:00:00Z", gameweek,
  plan: { transfers: [] }, rules: null, explanation: null, notices: [], lessons_applied: [],
  failure: null, llm_calls: 1, finished_at: null, elapsed_s: null,
  progress: { stage: "fetch data", context: "Getting the latest FPL data and your team.", percent: 0, state: "running" },
});
const live = { ...review, gameweek: 15, deadline: "2026-12-12T13:30:00Z", gameweek_in_play: 14, plan: { ...review.plan, gameweek: 15 } };

beforeEach(() => {
  clearReviewMemoryCache();
  calls = [];
  routes = {
    "GET /api/schedule": () => ({ json: { checked_gameweek: 15, missed_gameweek: null } }),
    "GET /api/review": () => ({ json: live }),
    "GET /api/runs/latest": () => ({ json: run(15) }),
    "POST /api/review/revalidate": () => ({ json: { stale: false, reasons: [] } }),
    "GET /api/players": () => ({ json: { gameweek: 15, snapshot_time: null, players: [] } }),
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    calls.push(key);
    const h = routes[key];
    if (!h) return new Response("{}", { status: 404 });
    const r = h();
    return new Response(JSON.stringify(r.json), { status: r.status ?? 200 });
  }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("labels the locked Gameweek in play and the Gameweek the Plan is for", async () => {
  render(<ReviewPage />);
  expect(await screen.findByRole("heading", { name: "Gameweek 15" })).toBeTruthy();
  expect(screen.getByText("Gameweek 14 is in play and locked. This Plan is for Gameweek 15.")).toBeTruthy();
  expect(screen.getByText(/Projections use the statistics FPL has published so far/)).toBeTruthy();
  expect(screen.getByText("NEXT GAMEWEEK")).toBeTruthy();
  await waitFor(() => expect((screen.getByRole("button", { name: "Approve" }) as HTMLButtonElement).disabled).toBe(false));
});

test("an expired Snapshot starts a refresh Run with progress instead of an error", async () => {
  routes["GET /api/review"] = () => ({ status: 409, json: { detail: { code: "snapshot_expired", gameweek_in_play: 14, gameweek: 15, message: "Gameweek 14 is in play and locked. Getting FPL data for Gameweek 15." } } });
  routes["GET /api/runs/latest"] = () => ({ json: run(14) });
  routes["POST /api/runs"] = () => ({ status: 202, json: { run_id: "refresh" } });
  routes["GET /api/runs/refresh"] = () => ({ json: { ...run(15, "running"), run_id: "refresh" } });
  render(<ReviewPage />);
  expect(await screen.findByText("Gameweek 14 is in play and locked. Getting FPL data for Gameweek 15.")).toBeTruthy();
  await waitFor(() => expect(calls).toContain("POST /api/runs"));
  expect(await screen.findByRole("progressbar")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a missed scheduled Run waits for Start now even when the Snapshot expired", async () => {
  routes["GET /api/schedule"] = () => ({ json: { checked_gameweek: 15, missed_gameweek: 15 } });
  routes["GET /api/review"] = () => ({ status: 409, json: { detail: { code: "snapshot_expired", gameweek: 15, message: "Getting FPL data for Gameweek 15." } } });
  routes["GET /api/runs/latest"] = () => ({ json: run(14) });
  routes["POST /api/runs"] = () => ({ status: 202, json: { run_id: "refresh" } });
  routes["GET /api/runs/refresh"] = () => ({ json: { ...run(15, "running"), run_id: "refresh" } });

  render(<ReviewPage />);
  const start = await screen.findByRole("button", { name: "Start now" });
  expect(calls).not.toContain("POST /api/runs");
  fireEvent.click(start);
  expect(await screen.findByRole("progressbar")).toBeTruthy();
  expect(calls.filter((call) => call === "POST /api/runs")).toHaveLength(1);
});

test("an expired Snapshot follows a Run already in progress rather than starting another", async () => {
  routes["GET /api/review"] = () => ({ status: 409, json: { detail: { code: "snapshot_expired", gameweek_in_play: 14, gameweek: 15, message: "Gameweek 14 is in play and locked. Getting FPL data for Gameweek 15." } } });
  routes["GET /api/runs/latest"] = () => ({ json: run(15, "running") });
  routes["GET /api/runs/run-15"] = () => ({ json: run(15, "running") });
  render(<ReviewPage />);
  expect(await screen.findByRole("progressbar")).toBeTruthy();
  expect(calls).not.toContain("POST /api/runs");
});

test("while FPL has not opened the next Gameweek the page says it is retrying and retries", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  routes["GET /api/review"] = () => ({ status: 503, json: { detail: { code: "gameweek_not_open", gameweek: 15, message: "FPL has not opened Gameweek 15 yet, retrying." } } });
  render(<ReviewPage />);
  expect(await screen.findByText("FPL has not opened Gameweek 15 yet, retrying.")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  routes["GET /api/review"] = () => ({ json: live });
  vi.advanceTimersByTime(PAST_DEADLINE_RETRY_MS);
  expect(await screen.findByRole("heading", { name: "Gameweek 15" })).toBeTruthy();
});

test("Approve says why when FPL does not allow it yet", async () => {
  routes["GET /api/review"] = () => ({ json: { ...live, approval: { allowed: false, reason: "FPL has not opened Gameweek 15 yet. Approve becomes possible as soon as FPL opens it." } } });
  render(<ReviewPage />);
  const approve = await screen.findByRole("button", { name: "Approve" });
  await waitFor(() => expect(screen.getByText(/Approve becomes possible as soon as FPL opens it/)).toBeTruthy());
  expect((approve as HTMLButtonElement).disabled).toBe(true);
});

test("a review already open in the tab refreshes itself once its Deadline has passed", async () => {
  routes["GET /api/review"] = () => ({ json: review });
  routes["GET /api/runs/latest"] = () => ({ json: run(14) });
  const first = render(<ReviewPage />);
  await screen.findByRole("heading", { name: "Gameweek 14" });
  first.unmount();
  routes["POST /api/review/revalidate"] = () => ({ status: 409, json: { detail: { code: "snapshot_expired", gameweek_in_play: 14, gameweek: 15, message: "Gameweek 14 is in play and locked. Getting FPL data for Gameweek 15." } } });
  routes["POST /api/runs"] = () => ({ status: 202, json: { run_id: "refresh" } });
  routes["GET /api/runs/refresh"] = () => ({ json: { ...run(15, "running"), run_id: "refresh" } });
  render(<ReviewPage />);
  expect(await screen.findByText("Gameweek 14 is in play and locked. Getting FPL data for Gameweek 15.")).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "Gameweek 14" })).toBeNull();
  await waitFor(() => expect(calls).toContain("POST /api/runs"));
});

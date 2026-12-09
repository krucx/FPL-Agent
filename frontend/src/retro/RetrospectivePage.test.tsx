import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { RetrospectivePage } from "./RetrospectivePage";

const open = (page: ReactElement) => render(page, { wrapper: MemoryRouter });
const status = (state: string, gameweek = 12) => new Response(JSON.stringify({ gameweek, state, job_id: null }));
const lesson = { id: "lesson-1", scope: "position", target: 3, factor: -0.1, evidence_gws: 3, expires_gw: 18, enabled: true, note: "Midfielders underperformed across three Gameweeks." };
const choices = (captain: string, transfers: string[], xi: string[]) => ({ captain, vice_captain: "Saka", transfers, chip: null, starting_xi: xi });
const decisions = {
  plan_status: "approved_not_applied", compared_with: "approved",
  recommended: choices("Palmer", ["Rice → Mbeumo"], ["Isak", "Palmer"]),
  approved: choices("Haaland", ["Rice → Mbeumo"], ["Isak", "Palmer"]),
  actual: choices("Isak", [], ["Isak", "Watkins"]),
  changed: { approved: ["captain"], actual: ["captain", "transfers", "starting_xi"] },
};

let state: string;
let calls: string[];
let lessonOn: boolean;

beforeEach(() => {
  state = "review";
  calls = [];
  lessonOn = true;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? "GET"} ${url}`);
    if (url === "/api/retrospectives/season-actuals") return Response.json([{ gameweek: 1, actual_points: 48 }]);
    if (/^\/api\/retrospectives\/\d+$/.test(url) && !init?.method?.startsWith("P")) return status(state, Number(url.split("/").pop()));
    if (url === "/api/retrospectives/12/done") { state = "done"; return new Response("{}"); }
    if (url === "/api/retrospectives") return new Response(JSON.stringify({
      retrospectives: [{ gameweek: 12, decisions, reviewed_at: state === "done" ? "2026-12-07T10:00:00Z" : null, actual_points: 60, projected_points: 55, projection_delta: 5, bench_points: 8, captain: { chosen: 1, best: 1, points_lost: 0 }, hit: { cost: 0, gain: 0 }, chip: null, decision_comparison: { captain: { changed: false }, transfers: { changed: true } }, swipe_summary: { accept: 1 }, players: [{ player_id: 9, name: "Isak", position: 4, projected_points: 4.2, actual_points: 7, delta: 2.8 }], narrative: { went_well: [], went_wrong: [], improve: [], source: "deterministic" } }],
      lessons: [{ ...lesson, enabled: lessonOn }], lessons_enabled: lessonOn,
    }));
    if (url === "/api/lessons/lesson-1" && init?.method === "PUT" && !(lessonOn = false)) return new Response(JSON.stringify({ id: "lesson-1", scope: "position", target: 3, factor: -0.1, evidence_gws: 3, expires_gw: 18, enabled: false, note: "Midfielders underperformed across three Gameweeks." }));
    return new Response(JSON.stringify({ detail: "missing" }), { status: 404 });
  }));
});

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("shows the season trend and lets the owner switch off a Lesson", async () => {
  open(<RetrospectivePage gameweek={12} />);
  expect((await screen.findAllByText("60")).length).toBeGreaterThan(0);
  expect(screen.getByText("GW 12")).toBeTruthy();
  expect(screen.getByText("MID")).toBeTruthy();
  expect(screen.queryByRole("rowheader", { name: "Isak" })).toBeNull();
  expect(screen.getByText(/accept 1/)).toBeTruthy();
  const toggle = await screen.findByLabelText("Apply Lesson");
  fireEvent.click(toggle);
  expect((await screen.findByLabelText("Apply Lesson") as HTMLInputElement).checked).toBe(false);
  expect(screen.getByText("Midfielders underperformed across three Gameweeks.")).toBeTruthy();
  expect(await screen.findByText(/Lessons are off/)).toBeTruthy();
});

test("shows the owner decision and key retrospective outcomes", async () => {
  open(<RetrospectivePage gameweek={12} />);
  expect((await screen.findAllByText("55")).length).toBeGreaterThan(0);
  expect(screen.getAllByText("60").length).toBeGreaterThan(0);
  expect(screen.getByText("Bench points")).toBeTruthy();
  expect(screen.getByText("Hit cost")).toBeTruthy();
  expect(screen.getAllByText("Captain").length).toBeGreaterThan(0);
});

test("keeps the recommendation, the Approval and the FPL team apart and marks deviations", async () => {
  open(<RetrospectivePage gameweek={12} />);
  const captain = await screen.findByRole("group", { name: "Captain choice" });
  expect(captain.textContent).toContain("Agent recommendedPalmer");
  expect(captain.textContent).toContain("You approvedHaalandChanged from the recommendation");
  expect(captain.textContent).toContain("Your FPL teamIsakDiffers from the approved Plan");
  expect(screen.getByRole("group", { name: "Transfers choice" }).textContent).toContain("Your FPL teamNoneDiffers");
  expect(screen.getByRole("group", { name: "Starting XI choice" }).textContent).toContain("In: Watkins · Out: Palmer");
  expect(screen.getByRole("group", { name: "Vice-captain choice" }).textContent).not.toContain("Differs");
  expect(screen.getByText("The Plan was approved but Apply was never verified.")).toBeTruthy();
});

test("only Done records the review", async () => {
  const onChanged = vi.fn();
  open(<RetrospectivePage gameweek={12} onChanged={onChanged} />);
  expect(await screen.findByText(/Pending review/)).toBeTruthy();
  expect(calls.filter((call) => call.startsWith("POST"))).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(await screen.findByText(/^Reviewed on/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Done" })).toBeNull();
  expect(calls).toContain("POST /api/retrospectives/12/done");
  expect(onChanged).toHaveBeenCalled();
});

test("says Lessons apply without approval and follow the Settings value", async () => {
  open(<RetrospectivePage gameweek={12} />);
  expect(await screen.findByText(/Lessons are on: they adjust later Plans/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Change in Settings" }).getAttribute("href")).toBe("/settings/ai");
  expect(screen.queryByRole("button", { name: /approve/i })).toBeNull();
});

test("explains why a Gameweek has nothing to generate yet", async () => {
  state = "not_eligible";
  open(<RetrospectivePage gameweek={9} />);
  expect(await screen.findByText("No choices were recorded for Gameweek 9, so there is nothing to review.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Run Retrospective/ })).toBeNull();
});

test("retries a failed retrospective load", async () => {
  let loads = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/retrospectives/season-actuals") return Response.json([]);
    if (url !== "/api/retrospectives") return status("not_eligible");
    loads += 1;
    return loads === 1 ? new Response(JSON.stringify({ detail: "temporarily unavailable" }), { status: 503 }) : Response.json({ retrospectives: [], lessons: [], auto_error: null });
  }));
  open(<RetrospectivePage gameweek={12} />);
  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No finished Gameweeks to review yet.")).toBeTruthy();
  expect(loads).toBe(2);
});

test("the Gameweek in play says when its Retrospective becomes available, not an error", async () => {
  state = "not_final";
  open(<RetrospectivePage gameweek={14} />);
  expect((await screen.findByText("Available when Gameweek 14 finishes.")).getAttribute("role")).toBe("status");
  expect(screen.queryByText("Retrospective is unavailable")).toBeNull();
  expect(screen.queryByRole("button", { name: /Run Retrospective/ })).toBeNull();
});

test("an eligible pending Retrospective can be generated from its Gameweek", async () => {
  state = "ready";
  const base = vi.mocked(fetch).getMockImplementation()!;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/retrospectives/11" && init?.method === "POST") { state = "review"; return new Response(JSON.stringify({ job_id: "job-1" }), { status: 202 }); }
    if (url === "/api/retrospective-jobs/job-1") return Response.json({ status: "done", progress: { stage: "complete", context: "Retrospective saved.", percent: 100, state: "complete" } });
    return base(url, init);
  }));
  open(<RetrospectivePage gameweek={11} />);
  fireEvent.click(await screen.findByRole("button", { name: "Run Retrospective for Gameweek 11" }));
  expect(await screen.findByText(/Pending review/)).toBeTruthy();
});

test("a saved report stays readable when its status cannot be read", async () => {
  const base = vi.mocked(fetch).getMockImplementation()!;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => url === "/api/retrospectives/12"
    ? new Response(JSON.stringify({ detail: "FPL API unreachable" }), { status: 502 })
    : base(url, init)));
  open(<RetrospectivePage gameweek={12} />);
  expect(await screen.findByText("FPL API unreachable")).toBeTruthy();
  expect(await screen.findByRole("group", { name: "Captain choice" })).toBeTruthy();
});

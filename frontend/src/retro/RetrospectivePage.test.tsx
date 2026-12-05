import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { RetrospectivePage } from "./RetrospectivePage";

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/retrospectives") return new Response(JSON.stringify({
      retrospectives: [{ gameweek: 12, actual_points: 60, projected_points: 55, projection_delta: 5, bench_points: 8, captain: { chosen: 1, best: 1, points_lost: 0 }, hit: { cost: 0, gain: 0 }, chip: null, decision_comparison: { captain: { changed: false }, transfers: { changed: true } }, swipe_summary: { accept: 1 }, players: [{ player_id: 9, name: "Isak", position: 4, projected_points: 4.2, actual_points: 7, delta: 2.8 }], narrative: { went_well: [], went_wrong: [], improve: [], source: "deterministic" } }],
      lessons: [{ id: "lesson-1", scope: "position", target: 3, factor: -0.1, evidence_gws: 3, expires_gw: 18, enabled: true, note: "Midfielders underperformed across three Gameweeks." }],
    }));
    if (url === "/api/lessons/lesson-1" && init?.method === "PUT") return new Response(JSON.stringify({ id: "lesson-1", scope: "position", target: 3, factor: -0.1, evidence_gws: 3, expires_gw: 18, enabled: false, note: "Midfielders underperformed across three Gameweeks." }));
    return new Response(JSON.stringify({ detail: "missing" }), { status: 404 });
  }));
});

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("shows the season trend and lets the owner switch off a Lesson", async () => {
  render(<RetrospectivePage />);
  expect((await screen.findAllByText("60")).length).toBeGreaterThan(0);
  expect(screen.getByText("GW 12")).toBeTruthy();
  expect(screen.getByText("MID")).toBeTruthy();
  expect(screen.getByText("Isak")).toBeTruthy();
  expect(screen.getByText(/accept 1/)).toBeTruthy();
  expect(screen.getByText(/transfers changed/)).toBeTruthy();
  const toggle = await screen.findByLabelText("Apply Lesson");
  fireEvent.click(toggle);
  expect((await screen.findByLabelText("Apply Lesson") as HTMLInputElement).checked).toBe(false);
  expect(screen.getByText("Midfielders underperformed across three Gameweeks.")).toBeTruthy();
});

test("shows the owner decision and key retrospective outcomes", async () => {
  render(<RetrospectivePage />);
  expect((await screen.findAllByText("55")).length).toBeGreaterThan(0);
  expect(screen.getAllByText("60").length).toBeGreaterThan(0);
  expect(screen.getByText("Bench points")).toBeTruthy();
  expect(screen.getByText("Hit cost")).toBeTruthy();
  expect(screen.getByText("Captain")).toBeTruthy();
});

test("retries a failed retrospective load", async () => {
  let calls = 0;
  vi.stubGlobal("fetch", vi.fn(async () => {
    calls += 1;
    return calls === 1 ? new Response(JSON.stringify({ detail: "temporarily unavailable" }), { status: 503 }) : Response.json({ retrospectives: [], lessons: [], auto_error: null });
  }));
  render(<RetrospectivePage />);
  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No finished Gameweeks to review yet.")).toBeTruthy();
  expect(calls).toBe(2);
});

test("the Retrospective for the Gameweek in play says when it becomes available, not an error", async () => {
  const base = vi.mocked(fetch).getMockImplementation()!;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/preferences/options") return new Response(JSON.stringify({ gameweek: 15, positions: [] }));
    if (url === "/api/retrospectives/14" && init?.method === "POST") {
      return new Response(JSON.stringify({ detail: { code: "not_finished", gameweek: 14, message: "Available when Gameweek 14 finishes." } }), { status: 409 });
    }
    return base(url, init);
  }));
  render(<RetrospectivePage />);
  fireEvent.click(await screen.findByRole("button", { name: "Run latest finished Gameweek" }));
  expect((await screen.findByText("Available when Gameweek 14 finishes.")).getAttribute("role")).toBe("status");
  expect(screen.queryByText("Retrospective is unavailable")).toBeNull();
});

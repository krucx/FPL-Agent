import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import { RUN_CHANGED } from "../data/query";
import type { Run } from "../preferences/types";
import { DataStage } from "./DataStage";

const waiting = {
  run_id: "r15", status: "paused", gameweek: 15, started_at: "2026-12-05T10:00:00Z", plan: null, rules: null, explanation: null,
  notices: [], lessons_applied: [], failure: null, llm_calls: 0, finished_at: null, elapsed_s: null,
  stages: { data: "waiting", strategy: "pending", swipes: "pending", plan: "pending" }, sources: [],
} as unknown as Run;

afterEach(() => vi.unstubAllGlobals());

test("Continue in Data reads the Run again first and does nothing when it moved", async () => {
  const user = userEvent.setup();
  const posts: string[] = [];
  // Another tab already continued: the Run now waits for Strategy.
  const latest = { ...waiting, stages: { ...waiting.stages, data: "done", strategy: "waiting" } };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") posts.push(url);
    if (url === "/api/runs/latest") return new Response(JSON.stringify(latest));
    return new Response("{}", { status: 404 });
  }));
  const onChanged = vi.fn();
  render(<MemoryRouter><DataStage gameweek={15} run={waiting} positions={[]} onStarted={() => undefined} onChanged={onChanged} /></MemoryRouter>);
  await user.click(screen.getByRole("button", { name: "Continue" }));
  expect(await screen.findByText(RUN_CHANGED)).toBeTruthy();
  expect(posts).toEqual([]);
  expect(onChanged).not.toHaveBeenCalled();
});

test("Continue in Data posts once the Run is still where it was shown", async () => {
  const user = userEvent.setup();
  const posts: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") { posts.push(url); return new Response("{}"); }
    if (url === "/api/runs/latest") return new Response(JSON.stringify(waiting));
    return new Response("{}", { status: 404 });
  }));
  const onChanged = vi.fn();
  render(<MemoryRouter><DataStage gameweek={15} run={waiting} positions={[]} onStarted={() => undefined} onChanged={onChanged} /></MemoryRouter>);
  await user.click(screen.getByRole("button", { name: "Continue" }));
  await vi.waitFor(() => expect(onChanged).toHaveBeenCalled());
  expect(posts).toEqual(["/api/runs/r15/continue"]);
});

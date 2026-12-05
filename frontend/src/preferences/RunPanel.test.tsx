import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { RunPanel } from "./RunPanel";

const doneRun = {
  run_id: "run-1", status: "done", started_at: "2026-12-04T12:00:00Z", gameweek: 14,
  plan: { transfers: [] }, rules: null, explanation: null, notices: [], lessons_applied: [],
  failure: null, llm_calls: 0, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60,
};

afterEach(() => vi.unstubAllGlobals());

test("loading an already completed run does not report a new completion", async () => {
  const onComplete = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(doneRun))));

  render(<RunPanel pollMs={1000} playerLabel={() => "Player"} positions={[]} onComplete={onComplete} planGameweek={14} />);

  await screen.findByText(/This Plan was produced by a Run at/);
  expect(onComplete).not.toHaveBeenCalled();
});

test("a run that was active on load reports completion once", async () => {
  const onComplete = vi.fn();
  const runningRun = { ...doneRun, status: "running" };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(
    url === "/api/runs/latest" ? runningRun : doneRun,
  ))));

  render(<RunPanel pollMs={1000} playerLabel={() => "Player"} positions={[]} onComplete={onComplete} planGameweek={14} />);

  await screen.findByText(/This Plan was produced by a Run at/);
  await waitFor(() => expect(onComplete).toHaveBeenCalledTimes(1));
});

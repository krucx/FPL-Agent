import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { RunHistory } from "./RunHistory";

afterEach(() => vi.unstubAllGlobals());

test("lists run status, gameweek, outcome and trace links", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve([
            {
              run_id: "run-a",
              status: "done",
              gameweek: 14,
              started_at: "2026-12-04T10:00:00+00:00",
              plan: { captain: 1 },
              outcome: { actual_points: 61 },
              trace_url: "http://localhost:3000/project/local/traces/trace-a",
            },
          ]),
      }),
    ),
  );

  render(<RunHistory gameweek={14} />);

  expect(await screen.findByText("Gameweek 14")).toBeTruthy();
  expect(screen.getByText("Done", { exact: true })).toBeTruthy();
  expect(screen.getByText("61 points")).toBeTruthy();
  expect(screen.getByRole("link", { name: /Open trace/ }).getAttribute("href")).toBe(
    "http://localhost:3000/project/local/traces/trace-a",
  );
});

test("retries a failed run history load", async () => {
  let calls = 0;
  vi.stubGlobal("fetch", vi.fn(async () => {
    calls += 1;
    return calls === 1 ? new Response(JSON.stringify({ detail: "temporarily unavailable" }), { status: 503 }) : Response.json([]);
  }));
  render(<RunHistory gameweek={14} />);
  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No Runs saved")).toBeTruthy();
  expect(calls).toBe(2);
});

test("keeps the load alert visible while a retry is pending", async () => {
  let calls = 0;
  let release!: (response: Response) => void;
  vi.stubGlobal("fetch", vi.fn(() => {
    calls += 1;
    return calls === 1
      ? Promise.resolve(new Response(JSON.stringify({ detail: "temporarily unavailable" }), { status: 503 }))
      : new Promise<Response>((resolve) => { release = resolve; });
  }));
  render(<RunHistory gameweek={14} />);
  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(screen.getByRole("alert")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  release(Response.json([]));
  expect(await screen.findByText("No Runs saved")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

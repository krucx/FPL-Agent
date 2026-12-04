import { render, screen } from "@testing-library/react";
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

  render(<RunHistory />);

  expect(await screen.findByText("Gameweek 14")).toBeTruthy();
  expect(screen.getByText("Done", { exact: true })).toBeTruthy();
  expect(screen.getByText("61 points")).toBeTruthy();
  expect(screen.getByRole("link", { name: /Open trace/ }).getAttribute("href")).toBe(
    "http://localhost:3000/project/local/traces/trace-a",
  );
});

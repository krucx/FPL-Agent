import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { RunDetails } from "../preferences/RunPanel";
import type { Run } from "../preferences/types";
import { WorkflowNotifications } from "./WorkflowNotifications";
import { WorkflowProgress } from "./WorkflowProgress";

const pause = {
  reason: "FPL sign-in is missing or expired, so FPL cannot be read back.",
  steps: ["Run `make fpl-login` in your FPL-Agent folder.", "Press Check FPL in Apply."],
  action: { label: "Go to Apply", stage: "apply" },
};
const detail = `Nothing is running. ${pause.reason}`;

function serve(body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body))));
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.localStorage?.clear(); });

function expectSteps(scope: HTMLElement) {
  const steps = within(scope).getAllByRole("listitem").filter((item) => item.closest("ol"));
  expect(steps.map((item) => item.textContent)).toEqual(["Run make fpl-login in your FPL-Agent folder.", "Press Check FPL in Apply."]);
  expect(within(scope).getByText("make fpl-login").tagName).toBe("CODE");
  expect(within(scope).getByRole("link", { name: "Go to Apply" }).getAttribute("href")).toBe("/?stage=apply");
}

it("shows a paused Run as paused, with what unblocks it and no activity", async () => {
  serve([{ run_id: "r", gameweek: 15, stage: "Apply", status: "waiting", detail, completed_tasks: [], attempt: 1, percent: null, estimate: null, pause }]);
  render(<MemoryRouter><WorkflowProgress gameweek={15} onRunChange={() => undefined} /></MemoryRouter>);

  const card = await screen.findByRole("region", { name: "Workflow progress" });
  expect(within(card).getByRole("heading", { name: "Paused at Apply" })).toBeTruthy();
  expect(within(card).getByText("GW 15")).toBeTruthy();
  expect(within(card).getByText(detail)).toBeTruthy();
  expect(within(card).queryByRole("progressbar")).toBeNull();
  expect(card.textContent).not.toMatch(/Running|Finding/);
  expectSteps(card);
});

it("says what is already prepared for the owner's next step", async () => {
  const ready_ahead = "The Plan's numbers for your Swipes so far are ready.";
  serve([{ run_id: "r", gameweek: 15, stage: "Swipes", status: "waiting", detail: "Nothing is running. Your Swipes are needed.", completed_tasks: [], attempt: 1, percent: null, estimate: null, pause: null, ready_ahead }]);
  render(<MemoryRouter><WorkflowProgress gameweek={15} onRunChange={() => undefined} /></MemoryRouter>);

  const card = await screen.findByRole("region", { name: "Workflow progress" });
  expect(within(card).getByText(ready_ahead)).toBeTruthy();
});

it("repeats the same words in the in-app notification", async () => {
  serve([{ id: "run_paused:r:apply", kind: "run_paused", gameweek: 15, run_id: "r", occurred_at: "2026-12-05T10:00:00+00:00", stage: "Apply", detail, pause }]);
  render(<MemoryRouter><WorkflowNotifications onFollow={() => undefined} /></MemoryRouter>);

  fireEvent.click(await screen.findByRole("button", { name: /Notifications 1/ }));
  const panel = screen.getByRole("region", { name: "Notifications" });
  expect(within(panel).getByText("Paused at Apply")).toBeTruthy();
  expect(within(panel).getByText(detail)).toBeTruthy();
  expectSteps(panel);
});

it.each([
  [{ stage: "swipes" }, "Paused at Swipes"],
  [{ stage: "strategy" }, "Paused at Strategy"],
  [{ stage: "plan", approved: true }, "Paused at Apply"],
])("names where a paused Run stopped in its details", (fields, label) => {
  const run = { run_id: "r", status: "paused", gameweek: 15, notices: [], lessons_applied: [], rules: null, explanation: null, elapsed_s: null, llm_calls: 0, ...fields } as unknown as Run;
  render(<RunDetails run={run} playerLabel={String} positions={[]} showExplanation={false} />);

  expect(screen.getByText(new RegExp(`${label} · Gameweek 15`))).toBeTruthy();
});

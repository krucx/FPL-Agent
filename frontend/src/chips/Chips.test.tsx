import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { clearReviewMemoryCache, ReviewPage } from "../review/ReviewPage";
import { review } from "../review/fixtures";
import type { ChipReport } from "./types";

const chips: ChipReport = {
  slots: [
    { name: "bboost", label: "Bench Boost", start: 1, stop: 19, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "bboost", supported: true },
    { name: "wildcard", label: "Wildcard", start: 2, stop: 19, number: 1, remaining: 0, status: "used", used_event: 12, icon_key: "wildcard", supported: true },
    { name: "manager", label: "Manager", start: 10, stop: 30, number: 1, remaining: 1, status: "available", used_event: null, icon_key: "manager", supported: false },
    { name: "freehit", label: "Free Hit", start: 22, stop: 38, number: 1, remaining: 1, status: "upcoming", used_event: null, icon_key: "freehit", supported: true },
    { name: "3xc", label: "Triple Captain", start: 1, stop: 13, number: 1, remaining: 1, status: "expired", used_event: null, icon_key: "3xc", supported: true },
  ],
  advice: [
    { name: "bboost", label: "Bench Boost", action: "play", gameweek: 14, value: 25.6, window_start: 1, window_stop: 19, reason: "Your bench is projected 25.6 points this Gameweek." },
    { name: "manager", label: "Manager", action: "unsupported", gameweek: 14, value: null, window_start: 10, window_stop: 30, reason: "FPL lists the manager chip but the agent does not judge it." },
  ],
  recommended: { name: "bboost", label: "Bench Boost", action: "play", gameweek: 14, value: 25.6, window_start: 1, window_stop: 19, reason: "Your bench is projected 25.6 points this Gameweek." },
  warnings: ["Bench Boost expires after Gameweek 19 and is still unused."],
  schedule: [{ name: "bboost", label: "Bench Boost", gameweek: 14, value: 25.6, reason: "Best available value this Gameweek.", provisional: true, use_it_or_lose_it: false, window_start: 1, window_stop: 19 }],
  verdict: { action: "hold", reason: "No chip meets its threshold today." },
};
const withChip = { ...review, chips, plan: { ...review.plan, chip: "bboost" } };

let bodies: unknown[];
let edits: unknown[];
beforeEach(() => {
  edits = [];
  clearReviewMemoryCache();
  window.localStorage?.removeItem("fpl-section:chip-advice");
  bodies = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    if (key === "GET /api/review") return new Response(JSON.stringify(withChip));
    if (key === "GET /api/runs/latest") return new Response(JSON.stringify({
      run_id: "chip-run", status: "done", started_at: "2026-12-04T12:00:00Z", gameweek: 14,
      plan: { transfers: [] }, rules: null, explanation: null, notices: [], lessons_applied: [],
      failure: null, llm_calls: 1, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60,
      approved: false,
    }));
    if (key === "POST /api/plans/plan1/check") return new Response(JSON.stringify({ valid: true, reasons: [] }));
    if (key === "POST /api/plans/plan1/approve") {
      bodies.push(init?.body ? JSON.parse(init.body as string) : undefined);
      return new Response(JSON.stringify({ plan_id: "plan1", phase: "approved" }));
    }
    if (key === "POST /api/plans/plan1/edit") {
      edits.push(init?.body ? JSON.parse(init.body as string) : undefined);
      return new Response(JSON.stringify({ ...review.plan, id: "plan2", chip: null, chip_comparison: null }));
    }
    return new Response("{}", { status: 404 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

test("the Plan shows chip windows, the recommendation, the expiry warning and unsupported chips", async () => {
  const user = userEvent.setup();
  render(<ReviewPage />);
  expect(await screen.findByText(/Play Bench Boost/)).toBeTruthy();
  expect(screen.getByText(/Hold:/)).toBeTruthy();
  await user.click(await screen.findByRole("button", { name: "Chip status" }));
  const panel = await screen.findByRole("region", { name: "Chips" });
  await user.click(within(panel).getByText("Bench Boost"));
  expect(within(panel).getByText(/projected 25\.6 points/)).toBeTruthy();
  expect(within(panel).getByText("Scheduled: GW14")).toBeTruthy();
  expect(within(panel).getByText("Provisional beyond published fixtures")).toBeTruthy();
  expect(within(await screen.findByRole("alert")).getByText(/expires after Gameweek 19 and is still unused/)).toBeTruthy();
  expect(within(panel).getByText("Wildcard")).toBeTruthy();
  expect(within(panel).getByText("Used in GW12")).toBeTruthy();
  expect(within(panel).getByText("Upcoming", { exact: true })).toBeTruthy();
  expect(within(panel).getByText("Expired", { exact: true })).toBeTruthy();
  expect(within(panel).getByText("Unsupported")).toBeTruthy();
  expect(within(panel).getByText("Manager")).toBeTruthy();
});

test("a Plan without a selected chip shows the verdict inline", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => `${init?.method ?? "GET"} ${url}` === "GET /api/review"
    ? new Response(JSON.stringify({ ...review, chips }))
    : new Response("{}", { status: 404 })));
  render(<ReviewPage />);
  expect(await screen.findByText("Agent advice — Hold: No chip meets its threshold today.")).toBeTruthy();
});

test("chip helpers are exclusive and close on outside click or Escape with focus restored", async () => {
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: "Chip status" }));
  const panel = await screen.findByRole("region", { name: "Chips" });
  const first = within(panel).getByRole("button", { name: /Bench Boost/ });
  const second = within(panel).getByRole("button", { name: /Wildcard/ });

  await user.hover(first);
  expect(within(panel).queryByText(/projected 25\.6 points/)).toBeNull();
  await user.click(first);
  expect(first.getAttribute("aria-expanded")).toBe("true");
  await user.click(second);
  expect(first.getAttribute("aria-expanded")).toBe("false");
  expect(second.getAttribute("aria-expanded")).toBe("true");
  await user.keyboard("{Escape}");
  expect(second.getAttribute("aria-expanded")).toBe("false");
  expect(document.activeElement).toBe(second);

  await user.click(first);
  await user.click(screen.getByRole("heading", { name: "Plan" }));
  expect(first.getAttribute("aria-expanded")).toBe("false");
  expect(document.activeElement).toBe(first);
});

test("chip history that cannot be read is shown instead of empty available chips", async () => {
  const unavailable: ChipReport = {
    slots: [], advice: [], recommended: null, warnings: ["Chip history unavailable: sign in to check"],
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => `${init?.method ?? "GET"} ${url}` === "GET /api/review"
    ? new Response(JSON.stringify({ ...review, chips: unavailable }))
    : new Response("{}", { status: 404 })));
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: "Chip status" }));
  expect(await screen.findByText("Chip history unavailable: sign in to check")).toBeTruthy();
  expect(screen.queryByRole("list", { name: "Chip windows" })).toBeNull();
});

test("a Plan with a Chip cannot be approved until the Chip is confirmed", async () => {
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: "Approve" }));
  await screen.findByText("Plan is still valid.");
  expect(screen.getByText("Chip: Bench Boost", { exact: false })).toBeTruthy();
  const box = screen.getByRole("checkbox", { name: /playing Bench Boost/i }) as HTMLInputElement;
  expect(box.checked).toBe(false);
  expect((screen.getByRole("button", { name: "Confirm approval" }) as HTMLButtonElement).disabled).toBe(true);
  expect(bodies).toEqual([]);
});

test("confirming the Chip approves the Plan with it and nothing is applied", async () => {
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: "Approve" }));
  await screen.findByText("Plan is still valid.");
  await user.click(screen.getByRole("checkbox", { name: /playing Bench Boost/i }));
  await user.click(screen.getByRole("button", { name: "Confirm approval" }));
  expect(await screen.findByRole("link", { name: "Go to Apply" })).toBeTruthy();
  expect(bodies).toEqual([{ play_chip: true }]);
});

test("declining the Chip returns to a recalculated no-Chip Plan before Approval", async () => {
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: "Approve" }));
  await screen.findByText("Plan is still valid.");
  await user.click(screen.getByRole("button", { name: "Decline Bench Boost and recalculate" }));
  expect(await screen.findByText(/Chip declined\. The Plan was recalculated without it/)).toBeTruthy();
  expect(edits).toEqual([{ chip: null }]);
  expect(bodies).toEqual([]);
  expect(screen.getByRole("button", { name: "Approve" })).toBeTruthy();
});

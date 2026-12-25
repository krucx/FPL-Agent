import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { ApplyState } from "../review/types";
import { APPLY_CHANGED, ApplyStage } from "./ApplyStage";

const base: ApplyState = {
  plan_id: "plan1", gameweek: 14, phase: "approved", approved_at: "2026-12-04T12:05:00Z",
  chip: { name: "bboost", label: "Bench Boost" },
  changes: {
    transfers: [{ out: { id: 1, name: "Saka", price: 100 }, in: { id: 2, name: "Palmer", price: 105 } }],
    xi: [{ id: 2, name: "Palmer" }, { id: 3, name: "Isak" }], bench: [{ id: 4, name: "Dubravka" }],
    captain: { id: 2, name: "Palmer" }, vice_captain: { id: 3, name: "Isak" }, hit_cost: 4, bank_after: 5,
  },
  checklist: { fpl_url: "https://fantasy.premierleague.com/transfers", steps: [{ n: 1, text: "Make the transfer" }, { n: 2, text: "Set the captain" }], done: [2] },
  outcome: null, dry_run: false, transfers_write_verified: true, valid: true, reasons: [],
};

let state: ApplyState;
let calls: { key: string; body: unknown }[];
let replies: Record<string, (body: unknown) => { status?: number; json: unknown }>;

beforeEach(() => {
  state = base;
  calls = [];
  replies = {
    "GET /api/apply": () => ({ json: state }),
    "POST /api/apply/confirm": () => ({ json: { ...state, phase: "verified", outcome: { status: "matched", message: "FPL read-back matches the approved Plan.", differences: [], checked_at: "2026-12-04T12:06:00Z" } } }),
    "POST /api/apply/check": () => ({ json: { ...state, phase: "verified", outcome: { status: "matched", message: "ok", differences: [] } } }),
    "PUT /api/apply/checklist": (body) => ({ json: { ...state, checklist: { ...state.checklist, done: (body as { done: number[] }).done } } }),
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ key, body });
    const reply = replies[key]?.(body) ?? { status: 404, json: {} };
    return new Response(JSON.stringify(reply.json), { status: reply.status ?? 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

const show = () => render(<ApplyStage onChanged={() => undefined} onApprove={() => undefined} onOverBudget={() => undefined} />);
const writes = () => calls.filter((call) => call.key === "POST /api/apply/confirm");

test("Apply shows the exact changes and writes only after its own explicit confirmation", async () => {
  const user = userEvent.setup();
  show();
  const changes = await screen.findByRole("region", { name: "Changes to make on FPL" });
  expect(within(changes).getByText(/Saka \(£10\.0m\) → Palmer \(£10\.5m\)/)).toBeTruthy();
  expect(within(changes).getByText("Palmer, Isak")).toBeTruthy();
  expect(within(changes).getByText("Dubravka")).toBeTruthy();
  expect(within(changes).getByText("Bench Boost (confirmed at Approval)")).toBeTruthy();
  expect(within(changes).getByText("−4 points")).toBeTruthy();
  const apply = screen.getByRole("button", { name: "Apply to FPL" }) as HTMLButtonElement;
  expect(apply.disabled).toBe(true);
  await user.click(screen.getByRole("checkbox", { name: "I confirm writing these changes to my FPL team" }));
  await user.click(apply);
  expect(await screen.findByText("FPL read-back matches the approved Plan. Apply is complete.")).toBeTruthy();
  expect(writes()).toEqual([{ key: "POST /api/apply/confirm", body: { plan_id: "plan1", confirm: true } }]);
});

test("dry run offers no write, only the manual checklist and an FPL read-back", async () => {
  state = { ...base, dry_run: true };
  show();
  expect(await screen.findByText(/Dry run is on, so the app sends nothing to FPL/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Apply to FPL" })).toBeNull();
  expect(screen.getByRole("button", { name: "Check FPL" })).toBeTruthy();
});

test("the manual checklist keeps its ticks on the server", async () => {
  const user = userEvent.setup();
  show();
  const list = await screen.findByRole("region", { name: "Manual checklist" });
  expect((within(list).getByRole("checkbox", { name: "Set the captain" }) as HTMLInputElement).checked).toBe(true);
  await user.click(within(list).getByRole("checkbox", { name: "Make the transfer" }));
  await waitFor(() => expect(calls.at(-1)).toEqual({ key: "PUT /api/apply/checklist", body: { plan_id: "plan1", done: [2, 1] } }));
  expect(within(list).getByRole("link", { name: "Open the FPL transfers page" }).getAttribute("href")).toBe("https://fantasy.premierleague.com/transfers");
});

test("an unverified write blocks another write until FPL is read back", async () => {
  state = { ...base, phase: "before_write", outcome: { status: "unavailable", message: "FPL could not be read back (timeout). Apply stays unverified until it can.", differences: [] } };
  const user = userEvent.setup();
  show();
  expect(await screen.findByText("Apply is unverified.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Apply to FPL|Apply remaining/ })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Check FPL" }));
  await waitFor(() => expect(calls.some((call) => call.key === "POST /api/apply/check")).toBe(true));
  expect(writes()).toEqual([]);
});

test("remaining differences need a fresh confirmation tied to that read-back", async () => {
  state = { ...base, phase: "incomplete", outcome: { status: "mismatch", message: "FPL still differs from the approved Plan.", differences: ["Captain should be Palmer (FPL has Isak)."], check_id: "c1" } };
  const user = userEvent.setup();
  show();
  expect(await screen.findByText("Captain should be Palmer (FPL has Isak).")).toBeTruthy();
  await user.click(screen.getByRole("checkbox", { name: /writing the remaining changes/ }));
  await user.click(screen.getByRole("button", { name: "Apply remaining changes" }));
  await waitFor(() => expect(writes()).toEqual([{ key: "POST /api/apply/confirm", body: { plan_id: "plan1", confirm: true, check_id: "c1" } }]));
});

test("an approval that no longer stands asks for a fresh Approval and cannot write", async () => {
  state = { ...base, valid: false, reasons: ["The Plan changed after Approval."] };
  show();
  expect(await screen.findByText("The Plan changed after Approval.")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Apply to FPL" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getAllByRole("button", { name: "Go to Approval" }).length).toBe(1);
});

test("opening Apply reads only what is stored", async () => {
  show();
  await screen.findByRole("region", { name: "Changes to make on FPL" });
  expect(calls.filter((call) => call.key.startsWith("POST"))).toEqual([]);
});

test("a difference found by Apply stays on screen, and nothing more can be written", async () => {
  const user = userEvent.setup();
  replies["POST /api/apply/confirm"] = () => {
    // The Approval is withdrawn by now.
    replies["GET /api/apply"] = () => ({ status: 404, json: {} });
    return { status: 409, json: { detail: { reasons: ["Saka price changed from 10.0m to 9.9m"] } } };
  };
  show();
  await user.click(await screen.findByRole("checkbox", { name: "I confirm writing these changes to my FPL team" }));
  await user.click(screen.getByRole("button", { name: "Apply to FPL" }));
  expect(await screen.findByRole("button", { name: "Go to Approval" })).toBeTruthy();
  const listed = screen.getAllByRole("listitem").map((item) => item.textContent);
  expect(listed).toContain("Saka price changed from 10.0m to 9.9m");
  const consent = screen.getByRole("checkbox", { name: "I confirm writing these changes to my FPL team" }) as HTMLInputElement;
  expect([consent.disabled, consent.checked]).toEqual([true, false]);
  expect(screen.getByText("Nothing was sent to FPL. Approve the Plan again before Apply.")).toBeTruthy();
});

test("an over-budget Apply returns to the Plan when live prices change", async () => {
  const user = userEvent.setup();
  const onOverBudget = vi.fn();
  replies["POST /api/apply/confirm"] = () => ({ status: 409, json: {
    detail: { code: "over_budget", message: "£0.2m over budget: replace players to free at least £0.2m" },
  } });
  render(<ApplyStage onChanged={() => undefined} onApprove={() => undefined} onOverBudget={onOverBudget} />);
  await user.click(await screen.findByRole("checkbox", { name: "I confirm writing these changes to my FPL team" }));
  await user.click(screen.getByRole("button", { name: "Apply to FPL" }));

  await waitFor(() => expect(onOverBudget).toHaveBeenCalledOnce());
});

test("Apply reads the server again first and sends nothing when the approved Plan moved", async () => {
  const user = userEvent.setup();
  show();
  await user.click(await screen.findByRole("checkbox", { name: "I confirm writing these changes to my FPL team" }));
  // Another tab approved a different revision while this one was open.
  state = { ...base, plan_id: "plan2" };
  await user.click(screen.getByRole("button", { name: "Apply to FPL" }));
  expect(await screen.findByText(APPLY_CHANGED)).toBeTruthy();
  expect(writes()).toEqual([]);
  expect((screen.getByRole("checkbox", { name: "I confirm writing these changes to my FPL team" }) as HTMLInputElement).checked).toBe(false);
});

test("a revisit shows the saved Apply at once and refreshes it quietly", async () => {
  const first = show();
  await screen.findByRole("region", { name: "Changes to make on FPL" });
  first.unmount();
  state = { ...base, checklist: { ...base.checklist, done: [1, 2] } };
  show();
  // No loading step: the saved copy is on screen in the same render.
  const list = screen.getByRole("region", { name: "Manual checklist" });
  expect((within(list).getByRole("checkbox", { name: "Make the transfer" }) as HTMLInputElement).checked).toBe(false);
  await waitFor(() => expect((within(list).getByRole("checkbox", { name: "Make the transfer" }) as HTMLInputElement).checked).toBe(true));
});

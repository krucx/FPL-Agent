import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ReviewPage } from "./ReviewPage";
import { PLAN_MOVED } from "./ApproveScreen";
import { review } from "./fixtures";

type Handler = (body: unknown) => { status?: number; json: unknown };
let routes: Record<string, Handler>;
let calls: { path: string; body: unknown }[];

beforeEach(() => {
  window.localStorage?.removeItem("fpl-section:edit-proposed-plan");
  calls = [];
  routes = {
    "GET /api/review": () => ({ json: review }),
    "GET /api/runs/latest": () => ({ json: {
      run_id: "current-run", status: "done", started_at: "2026-12-04T12:00:00Z", gameweek: 14,
      plan: { transfers: [] }, rules: null, explanation: null, notices: [], lessons_applied: [],
      failure: null, llm_calls: 1, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60,
    } }),
    "POST /api/review/revalidate": () => ({ json: { stale: false, reasons: [] } }),
    "GET /api/players": () => ({ json: { gameweek: 14, snapshot_time: "2026-12-04T11:00:00Z", players: [...review.plan.xi, ...review.plan.bench, ...review.plan.transfers.map((t) => t.out), ...review.swap_candidates].map((p) => ({ id: p.id, web_name: p.name, full_name: p.name, club_name: p.club, club_code: p.club, position: ({ GK: "Goalkeeper", DEF: "Defender", MID: "Midfielder", FWD: "Forward" } as const)[p.position], price: p.price / 10, availability: p.status === "a" ? "Available" : p.news, photo_url: null, badge_url: null, projected_points: p.projected_points })) } }),
    "POST /api/plans/plan1/approve": () => ({
      json: {
        approved: true,
        checklist: {
          fpl_url: "https://fantasy.premierleague.com/transfers",
          steps: [{ n: 1, text: "Open the FPL transfers page" }, { n: 2, text: "Transfer out Saka and in Palmer" }],
        },
      },
    }),
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ path: key, body });
    const h = routes[key];
    if (!h) return new Response("{}", { status: 404 });
    const r = h(body);
    return new Response(JSON.stringify(r.json), { status: r.status ?? 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

test("returns from navigation using the saved Plan and refreshes it in the background", async () => {
  const first = render(<ReviewPage />);
  await screen.findByRole("heading", { name: "Plan" });
  first.unmount();
  const second = render(<ReviewPage />);
  expect(screen.getByRole("heading", { name: "Plan" })).toBeTruthy();
  expect(screen.queryByRole("status", { name: "Loading…" })).toBeNull();
  await screen.findByText(/Plan produced by Run/);
  await waitFor(() => expect(calls.filter((call) => call.path === "GET /api/review")).toHaveLength(2));
  await waitFor(() => expect(calls.filter((call) => call.path === "POST /api/review/revalidate")).toHaveLength(2));
  second.unmount();
});

test("an edit made during background revalidation stays on screen", async () => {
  let finishRevalidation: ((value: Response) => void) | undefined;
  routes["POST /api/review/revalidate"] = () => ({ json: { stale: false, reasons: [] } });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ path: key, body });
    if (key === "POST /api/review/revalidate") {
      return await new Promise<Response>((resolve) => { finishRevalidation = resolve; });
    }
    if (key === "POST /api/plans/plan1/edit") {
      return new Response(JSON.stringify({ ...review.plan, id: "edited-plan", captain: review.plan.xi[1], edited_by_owner: true }));
    }
    const handler = routes[key];
    if (!handler) return new Response("{}", { status: 404 });
    const result = handler(body);
    return new Response(JSON.stringify(result.json), { status: result.status ?? 200 });
  }));
  const user = userEvent.setup();
  render(<ReviewPage />);
  await screen.findByRole("heading", { name: "Plan" });
  const proposed = screen.getByRole("region", { name: "Proposed team" });
  await user.click(screen.getByRole("button", { name: "Pick up captain badge" }));
  await user.click(within(proposed).getByTestId("player-2"));
  await screen.findByRole("button", { name: "Undo" });
  await waitFor(() => expect(finishRevalidation).toBeTruthy());
  finishRevalidation?.(new Response(JSON.stringify({ stale: true, reasons: ["Snapshot changed"] })));
  await screen.findByText(/Snapshot changed while this Plan was open/);
  expect(within(proposed).getByTitle("Captain")).toBeTruthy();
  expect(calls.some((call) => call.path === "POST /api/plans/plan1/edit")).toBe(true);
});

test("shows both teams with prices, flags, captain and one merged bench", async () => {
  render(<ReviewPage />);
  const backToShortlist = await screen.findByRole("link", { name: "Back to Shortlist" });
  expect(backToShortlist.classList.contains("button-secondary")).toBe(true);
  expect(screen.getByRole("button", { name: "Approve" }).classList.contains("button-primary")).toBe(true);
  const team = await screen.findByRole("region", { name: "Current team" });
  expect(within(team).getByText("Haaland")).toBeTruthy();
  expect(within(team).getByTestId("player-1").querySelector(".card-details")?.getAttribute("title")).toContain("£6.0m");
  expect(within(team).getByRole("img", { name: "Doubtful, 75% chance of playing" })).toBeTruthy();
  expect(within(team).getByTitle("Captain")).toBeTruthy();
  expect(within(screen.getByRole("region", { name: "Proposed team" })).getAllByText(/Flekken/)[0]).toBeTruthy();
  expect(screen.getByRole("region", { name: "Proposed team" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Team comparison" }).getAttribute("aria-expanded")).toBe("true");
});

test("first-run Plan is provisional and cannot be approved", async () => {
  routes["GET /api/runs/latest"] = () => ({ status: 404, json: { detail: "no Run yet" } });
  render(<ReviewPage />);
  expect(await screen.findByText("Provisional Plan · no Run yet")).toBeTruthy();
  const approve = screen.getByRole("button", { name: /^Approve$/ }) as HTMLButtonElement;
  expect(approve.disabled).toBe(true);
  expect(screen.getByText("Run the recommendation before approving this Plan.")).toBeTruthy();
});

test("fixture grid highlights doubles and blanks", async () => {
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: /^Fixtures/ }));
  const grid = await screen.findByRole("table", { name: "Fixture difficulty" });
  expect(grid.querySelectorAll('[data-kind="double"]').length).toBe(1);
  expect(grid.querySelectorAll('[data-kind="blank"]').length).toBe(1);
});

test("plan diff shows transfers, bank, hit, captains and the comparison", async () => {
  render(<ReviewPage />);
  const plan = await screen.findByRole("region", { name: "Proposed Plan" });
  expect(within(plan).getByRole("group", { name: /Transfer: out Saka, in Palmer/ })).toBeTruthy();
  expect(within(plan).getByRole("group", { name: /Out: Saka/ })).toBeTruthy();
  expect(within(plan).getByRole("group", { name: /In: Palmer/ })).toBeTruthy();
  expect(within(plan).getByText("No hit")).toBeTruthy();
  expect(within(plan).getByRole("group", { name: "Plan summary" }).textContent).toContain("61.3 vs 57.8 · +3.5 net");
  expect(plan.textContent).not.toContain("after the hit");
});

test("a hit Plan labels the projected gain as after the hit", async () => {
  routes["GET /api/review"] = () => ({ json: { ...review, plan: { ...review.plan, hit_cost: 4 } } });
  render(<ReviewPage />);
  const plan = await screen.findByRole("region", { name: "Proposed Plan" });
  expect(plan.textContent).toContain("after the hit");
});

test("a previous Run explanation is hidden when it may describe a different Plan", async () => {
  routes["GET /api/runs/latest"] = () => ({ json: {
    run_id: "earlier-run", status: "done", started_at: "2026-12-04T12:00:00Z", gameweek: 14,
    plan: { transfers: [] }, rules: null,
    explanation: { summary: "Keep the squad as it is and roll the free transfer.", risks: [], source: "llm" },
    notices: [], lessons_applied: [], failure: null, llm_calls: 1, finished_at: "2026-12-04T12:01:00Z", elapsed_s: 60,
  } });
  render(<ReviewPage />);
  expect(await screen.findByText(/Plan produced by Run · Dec 4, 2026/)).toBeTruthy();
  expect((screen.getByRole("button", { name: "Approve" }) as HTMLButtonElement).disabled).toBe(false);
  await screen.findByRole("region", { name: "Proposed Plan" });
  expect(screen.queryByText("Keep the squad as it is and roll the free transfer.")).toBeNull();
  const summary = screen.getByRole("group", { name: "Plan summary" });
  expect(within(summary).getByRole("group", { name: /Transfer: out Saka, in Palmer/ })).toBeTruthy();
  expect(summary.textContent).toContain("61.3 vs 57.8 · +3.5 net");
});

test("approve opens warnings without reading FPL, then records Approval without applying", async () => {
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: /^Approve$/ }));
  expect(screen.getByRole("region", { name: "Approve" }).textContent).not.toContain("after the hit");
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(/Doubtful: Palmer/)).toBeTruthy();
  expect(calls.filter((c) => c.path.startsWith("POST /api/plans"))).toEqual([]);

  expect(screen.getByText(/Nothing is changed on FPL: Apply asks for its own confirmation next/)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Confirm approval" }));
  expect(await screen.findByRole("link", { name: "Go to Apply" })).toBeTruthy();
  expect(calls.filter((c) => c.path.includes("/apply"))).toEqual([]);
});

test("an Approval that finds the Plan no longer fits shows the new Plan and does not approve", async () => {
  const replacement = { ...review.plan, id: "plan2" };
  routes["POST /api/plans/plan1/approve"] = () => ({
    status: 409,
    json: { detail: { reasons: ["Palmer price changed from 10.5m to 10.6m"], valid: false, plan_changed: true, replacement } },
  });
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: /^Approve$/ }));
  await user.click(await screen.findByRole("button", { name: "Confirm approval" }));
  expect(await screen.findByText("Palmer price changed from 10.5m to 10.6m")).toBeTruthy();
  expect(screen.getByText("This Plan no longer fits FPL's latest data.")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Confirm approval" }) as HTMLButtonElement).disabled).toBe(true);
  expect(calls.some((c) => c.path.endsWith("/check"))).toBe(false);
  await user.click(screen.getByRole("button", { name: "Review updated Plan" }));
  expect(await screen.findByRole("heading", { name: "Proposed Plan for GW14" })).toBeTruthy();
});

test("differences the Plan survives are listed, and the next press approves", async () => {
  let presses = 0;
  const approve = routes["POST /api/plans/plan1/approve"];
  routes["POST /api/plans/plan1/approve"] = (body) => ++presses > 1 ? approve(body) : {
    status: 409,
    json: { detail: { reasons: ["Saka price changed from 10.0m to 9.9m"], valid: true, plan_changed: false, replacement: review.plan } },
  };
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: /^Approve$/ }));
  await user.click(await screen.findByRole("button", { name: "Confirm approval" }));
  const found = await screen.findByRole("status", { name: "FPL changes since this Plan was prepared" });
  expect(within(found).getByText("Saka price changed from 10.0m to 9.9m")).toBeTruthy();
  expect(found.textContent).toContain("rechecked on that data. Check it, then confirm.");
  // The review is read before the press and again after it (not FPL), so the Plan page shows
  // the data the Approval read.
  await waitFor(() => expect(calls.filter((call) => call.path === "GET /api/review")).toHaveLength(3));
  await user.click(screen.getByRole("button", { name: "Confirm approval" }));
  expect(await screen.findByRole("link", { name: "Go to Apply" })).toBeTruthy();
  expect(calls.some((c) => c.path.endsWith("/check"))).toBe(false);
});

test("differences an earlier press or Apply found are listed on opening Approval", async () => {
  routes["GET /api/review"] = () => ({ json: { ...review, plan: { ...review.plan, changes: ["Saka price changed from 10.0m to 9.9m"] } } });
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: /^Approve$/ }));
  expect(within(await screen.findByRole("status", { name: "FPL changes since this Plan was prepared" })).getByText("Saka price changed from 10.0m to 9.9m")).toBeTruthy();
});

test("dragging the captain badge changes captain through the exact edit API", async () => {
  routes["POST /api/plans/plan1/edit"] = () => ({ json: { ...review.plan, edited_by_owner: true, captain: review.plan.xi[1] } });
  const user = userEvent.setup(); render(<ReviewPage />);
  await screen.findByRole("region", { name: "Proposed Plan" });
  const proposed = screen.getByRole("region", { name: "Proposed team" });
  await user.click(screen.getByRole("button", { name: "Pick up captain badge" }));
  await user.click(within(proposed).getByTestId("player-2"));
  await waitFor(() => expect(calls.find((c) => c.path.endsWith("/edit"))?.body).toEqual({ captain: 2 }));
  expect(await screen.findByText("Plan updated")).toBeTruthy();
  expect(screen.queryByText("Edit this Plan")).toBeNull();
});

test("dragging the vice-captain badge onto an XI player changes vice-captain", async () => {
  routes["POST /api/plans/plan1/edit"] = () => ({ json: { ...review.plan, edited_by_owner: true } });
  const user = userEvent.setup(); render(<ReviewPage />);
  await screen.findByRole("region", { name: "Proposed Plan" });
  const proposed = screen.getByRole("region", { name: "Proposed team" });
  await user.click(screen.getByRole("button", { name: "Pick up vice-captain badge" }));
  await user.click(within(proposed).getByTestId("player-2"));
  await waitFor(() => expect(calls.find((c) => c.path.endsWith("/edit"))?.body).toEqual({ vice_captain: 2 }));
});

test("card lineup swap uses manual edit and shows the backend refusal", async () => {
  routes["POST /api/plans/plan1/edit"] = () => ({ status: 422, json: { detail: "that swap clashes with: Lock X" } });
  const user = userEvent.setup(); render(<ReviewPage />);
  await screen.findByRole("region", { name: "Proposed Plan" });
  const proposed = screen.getByRole("region", { name: "Proposed team" });
  await user.click(within(proposed).getByTestId("player-2"));
  await user.click(within(proposed).getByTestId("player-6"));
  expect(await screen.findByText(/clashes with: Lock X/)).toBeTruthy();
  expect(calls.find((c) => c.path.endsWith("/edit"))?.body).toEqual({ lineup: { out: 2, in: 6 } });
});

test("a missing snapshot shows the reason and can retry", async () => {
  routes["GET /api/review"] = () => ({ status: 503, json: { detail: "no stored Snapshot" } });
  render(<ReviewPage />);
  expect(await screen.findByText(/no stored Snapshot/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
});

test("undo and reset use the manual edit API", async () => {
  routes["POST /api/plans/plan1/edit"] = () => ({ json: { ...review.plan, edited_by_owner: true } });
  const user = userEvent.setup(); render(<ReviewPage />);
  await screen.findByRole("region", { name: "Proposed Plan" });
  const proposed = screen.getByRole("region", { name: "Proposed team" });
  await user.click(screen.getByRole("button", { name: "Pick up captain badge" }));
  await user.click(within(proposed).getByTestId("player-2"));
  await user.click(await screen.findByRole("button", { name: "Undo" }));
  await waitFor(() => expect(calls.filter((call) => call.path.endsWith("/edit")).at(-1)?.body).toEqual({ undo: true }));
});

const liverpool = (id: number, name: string, position: string, price: number) => ({ id, web_name: name, full_name: name, club_name: "Liverpool", club_code: "LIV", position, price, availability: "Available", photo_url: null, badge_url: null, projected_points: 6.4 });
const withCandidates = () => {
  const base = routes["GET /api/players"]!;
  routes["GET /api/players"] = (body) => { const result = base(body) as { json: { players: unknown[] } }; return { json: { ...result.json, players: [...result.json.players.filter((x) => ![20, 21].includes((x as { id: number }).id)), liverpool(20, "Salah", "Midfielder", 6), liverpool(21, "Isak", "Forward", 6), liverpool(22, "Gakpo", "Midfielder", 5.5)] } }; };
};

test("the Replace button on a Proposed card opens the replacement modal for that player, bench included", async () => {
  withCandidates();
  const user = userEvent.setup(); render(<ReviewPage />);
  await screen.findByRole("region", { name: "Proposed Plan" });
  const proposed = screen.getByRole("region", { name: "Proposed team" });
  await user.click(within(within(proposed).getByTestId("player-9")).getByRole("button", { name: "Replace Palmer" }));
  const dialog = await screen.findByRole("dialog", { name: "Replace Palmer" });
  expect(within(dialog).getByText("Salah")).toBeTruthy();
  expect(within(dialog).queryByText("Isak")).toBeNull(); // position locked to midfielders
  expect(calls.some((call) => call.path.endsWith("/edit"))).toBe(false);
  await user.click(within(dialog).getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  await user.click(within(within(proposed).getByTestId("player-6")).getByRole("button", { name: "Replace Bench Def" }));
  expect(await screen.findByRole("dialog", { name: "Replace Bench Def" })).toBeTruthy();
  const current = screen.getByRole("region", { name: "Current team" });
  expect(within(current).queryByRole("button", { name: /^Replace / })).toBeNull();
});

test("the Add player slot opens the same modal for the picked-up player and picking edits the Plan as before", async () => {
  withCandidates();
  routes["POST /api/plans/plan1/edit"] = () => ({ json: { ...review.plan, edited_by_owner: true } });
  const user = userEvent.setup(); render(<ReviewPage />);
  await screen.findByRole("region", { name: "Proposed Plan" });
  await user.click(screen.getByTestId("player-9"));
  await user.click(screen.getByRole("button", { name: "Add player to bench" }));
  const dialog = await screen.findByRole("dialog", { name: "Replace Palmer" });
  await user.click(within(dialog).getByRole("option", { name: /Salah/ }));
  expect(screen.queryByRole("dialog")).toBeNull();
  await waitFor(() => expect(calls.filter((call) => call.path.endsWith("/edit")).at(-1)?.body).toEqual({ transfer: { out: 9, in: 20 } }));
});

test("reset restores the agent proposal through the manual edit API", async () => {
  routes["POST /api/plans/plan1/edit"] = () => ({ json: { ...review.plan, edited_by_owner: true } });
  const user = userEvent.setup(); render(<ReviewPage />);
  await screen.findByRole("region", { name: "Proposed Plan" });
  const proposed = screen.getByRole("region", { name: "Proposed team" });
  await user.click(screen.getByRole("button", { name: "Pick up captain badge" }));
  await user.click(within(proposed).getByTestId("player-2"));
  await user.click(await screen.findByRole("button", { name: "Reset to the agent's Plan" }));
  await waitFor(() => expect(calls.filter((call) => call.path.endsWith("/edit")).at(-1)?.body).toEqual({ reset: true }));
});

test("Confirm approval shows each step while it works and ends with what to do next", async () => {
  let reply: (value: Response) => void = () => undefined;
  const steps = {
    kind: "approve", title: "Approving the Plan", status: "running", step: "Checking your team against FPL…",
    completed: ["Reading FPL's latest prices and fixtures…"], percent: 25, message: null,
  };
  let started = false;
  routes["GET /api/actions/approve"] = () => started ? { json: steps } : { status: 404, json: { detail: "none" } };
  const fetch = vi.mocked(globalThis.fetch);
  const base = fetch.getMockImplementation()!;
  fetch.mockImplementation(async (url, init) => {
    if (String(url) === "/api/plans/plan1/approve") { started = true; return new Promise<Response>((resolve) => { reply = resolve; }); }
    return base(url, init);
  });
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: /^Approve$/ }));

  await user.click(await screen.findByRole("button", { name: "Confirm approval" }));
  const working = screen.getByRole("button", { name: "Approving…" }) as HTMLButtonElement;
  expect(working.disabled).toBe(true);
  const card = screen.getByRole("region", { name: "Approving the Plan" });
  await waitFor(() => expect(within(card).getByText("Checking your team against FPL…")).toBeTruthy());
  expect(within(card).getByRole("progressbar").hasAttribute("aria-valuenow")).toBe(false); // no guessed percentage

  reply(new Response(JSON.stringify({ detail: "FPL API unreachable: ConnectError" }), { status: 503 }));
  expect(await within(card).findByText("Nothing was approved: FPL API unreachable: ConnectError")).toBeTruthy();
  expect(within(card).getByText(/Press Confirm approval to try again/)).toBeTruthy();
  expect((screen.getByRole("button", { name: "Confirm approval" }) as HTMLButtonElement).disabled).toBe(false);
});

test("Approval reads the Plan again first and approves nothing when it moved", async () => {
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: /^Approve$/ }));
  // An edit in another tab made a new revision while Approval was open.
  routes["GET /api/review"] = () => ({ json: { ...review, plan: { ...review.plan, id: "plan2" } } });
  await user.click(await screen.findByRole("button", { name: "Confirm approval" }));
  expect(await screen.findByText(PLAN_MOVED)).toBeTruthy();
  expect(calls.some((call) => call.path === "POST /api/plans/plan1/approve")).toBe(false);
});

test("Approval stops when a newer Run replaced the one that produced the Plan", async () => {
  const user = userEvent.setup();
  render(<ReviewPage />);
  await user.click(await screen.findByRole("button", { name: /^Approve$/ }));
  const current = routes["GET /api/runs/latest"]!(undefined).json as object;
  routes["GET /api/runs/latest"] = () => ({ json: { ...current, run_id: "newer", status: "running" } });
  await user.click(await screen.findByRole("button", { name: "Confirm approval" }));
  // The newer Run is shown, and Approval waits for it.
  expect(await screen.findByText("Run the recommendation before approving this Plan.")).toBeTruthy();
  expect(calls.some((call) => call.path === "POST /api/plans/plan1/approve")).toBe(false);
});

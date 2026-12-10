import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { RUN_MOVED, SwipePage } from "./SwipePage";

const run = {
  run_id: "run-1",
  status: "running",
  plan: null,
  swipes: [],
  shortlist: [
    { player_id: 101, name: "Target", team: "ARS", position: 3, price: 7.2, form: 5.1, xgi: 3.2, availability: "Available", reason: "form 5.1; available status.", category: "transfer", label: "Picked by code", fixtures: [{ opponent: "CHE", difficulty: 3, home: true }] },
    { player_id: 102, name: "Bench", team: "LIV", position: 2, price: 5.0, form: 1, xgi: 0.2, availability: "Available", reason: "form 1; consider starting him.", category: "bench", fixtures: [] },
  ],
};

let bodies: unknown[];
// The server's copy of the Run: Swipes and Continue change it, like the backend.
let server: Record<string, unknown>;
beforeEach(() => {
  bodies = [];
  server = run;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/players") return new Response(JSON.stringify({ players: Array.from({ length: 700 }, (_, i) => ({ id: i === 100 ? 101 : 1000 + i, web_name: "Target", full_name: "Target", club_name: "Arsenal", club_code: "ARS", position: "Midfielder", price: 7.2, availability: "Available", photo_url: `/assets/players/${i + 1}.png`, badge_url: "/assets/clubs/1.png" })) }));
    if (url === "/api/runs/latest") return new Response(JSON.stringify(server));
    if (url === "/api/runs/run-1/swipes" && init?.method === "PUT") {
      bodies.push(JSON.parse(init.body as string));
      server = { ...server, swipes: (bodies.at(-1) as { reactions: unknown[] }).reactions };
      return new Response(JSON.stringify(server));
    }
    if (url === "/api/runs/run-1/continue") { server = { ...server, status: "done", plan: {} }; return new Response(JSON.stringify(server)); }
    return new Response("{}", { status: 404 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

test("buttons and keyboard save transfer and bench Swipes before Continue", async () => {
  const user = userEvent.setup();
  render(<SwipePage />);
  expect(await screen.findByText(/£7.2m/)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: /Accept/ }));
  expect(await screen.findByText("Should he start?")).toBeTruthy();
  fireEvent.keyDown(window, { key: "ArrowRight" });
  await screen.findByText("Review complete");
  expect(bodies).toEqual([
    { reactions: [{ player_id: 101, kind: "accept" }] },
    { reactions: [{ player_id: 101, kind: "accept" }, { player_id: 102, kind: "start" }] },
  ]);
  await user.click(screen.getByRole("button", { name: "Continue to Plan" }));
  expect(await screen.findByRole("link", { name: "Return to Plan" })).toBeTruthy();
});

test("a card shows who picked it", async () => {
  render(<SwipePage />);
  await screen.findByText(/£7.2m/);
  expect(screen.getByText("Picked by code").className).toContain("swipe-label");
});

test("a card curated by the LLM shows its reason without the Picked by code label", async () => {
  const curated = { ...run.shortlist[0], label: undefined, picked_by: "llm", reason: "Costs £7.2m with an easy run." };
  server = { ...run, shortlist: [curated] };
  render(<SwipePage />);
  expect(await screen.findByText("Costs £7.2m with an easy run.")).toBeTruthy();
  expect(screen.queryByText("Picked by code")).toBeNull();
  expect(document.querySelector(".swipe-label")).toBeNull();
});

test("Shortlist cards use photos from the complete local players index", async () => {
  render(<SwipePage />);
  await screen.findByText(/£7.2m/);
  await waitFor(() => {
    const image = document.querySelector(".swipe-player img:not(.player-badge)") as HTMLImageElement;
    expect(image.src).toContain("/assets/players/101.png");
  });
});

test("supports undo, backtracking and revisiting a saved reaction", async () => {
  const user = userEvent.setup();
  render(<SwipePage />);
  await screen.findByText(/£7.2m/);
  await user.click(screen.getByRole("button", { name: /Accept/ }));
  expect(await screen.findByText("Should he start?")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toMatch(/saved/i);
  await user.click(screen.getByRole("button", { name: "Back" }));
  expect(await screen.findByText(/£7.2m/)).toBeTruthy();
  expect(screen.getByRole("button", { name: /1 Accept/i })).toBeTruthy();
  await user.click(screen.getByRole("button", { name: /Reject/ }));
  expect(await screen.findByText("Should he start?")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: /Undo/i }));
  expect(await screen.findByText(/£7.2m/)).toBeTruthy();
  expect(bodies.at(-1)).toEqual({ reactions: [{ player_id: 101, kind: "accept" }] });
});

test("overview opens a card and editing replaces its saved reaction", async () => {
  const user = userEvent.setup();
  render(<SwipePage />);
  await screen.findByText(/£7.2m/);
  await user.click(screen.getByRole("button", { name: /Accept/ }));
  await user.click(screen.getByRole("button", { name: /1 Accept/i }));
  await user.click(screen.getByRole("button", { name: /Reject/ }));
  expect(bodies.at(-1)).toEqual({ reactions: [{ player_id: 101, kind: "reject" }] });
});

for (const kind of ["accept", "reject", "skip", "lock"] as const) {
  test(`shows the saved ${kind} stamp when a card is revisited`, async () => {
    const savedRun = { ...run, swipes: [{ player_id: 101, kind }] };
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/api/runs/latest") return new Response(JSON.stringify(savedRun));
      return new Response("{}", { status: 404 });
    }));
    const user = userEvent.setup();
    render(<SwipePage />);
    await screen.findByText("Should he start?");
    await user.click(screen.getByRole("button", { name: new RegExp(`1 ${kind}`, "i") }));
    const label = kind[0].toUpperCase() + kind.slice(1);
    expect(screen.getByText(label, { selector: ".swipe-stamp" })).toBeTruthy();
    expect(screen.getByText(label, { selector: ".current-reaction strong" })).toBeTruthy();
  });
}

test("continuing with unreviewed cards needs acknowledgement", async () => {
  const user = userEvent.setup();
  const sent: unknown[] = [];
  const fetch = globalThis.fetch;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/runs/run-1/continue") sent.push(JSON.parse(String(init?.body ?? "null")));
    return fetch(url, init);
  }));
  render(<SwipePage />);
  await user.click(await screen.findByRole("button", { name: "Continue with Swipes so far" }));
  const confirm = screen.getByRole("button", { name: "Continue to Plan" }) as HTMLButtonElement;
  expect(confirm.disabled).toBe(true);
  expect(screen.getByText(/2 cards are not reviewed/)).toBeTruthy();
  await user.click(screen.getByRole("checkbox", { name: /uses the agent's Shortlist/ }));
  await user.click(confirm);
  await waitFor(() => expect(sent).toEqual([{ acknowledged: true }]));
});

test("a stale Plan from before a Strategy change is not offered instead of Continue", async () => {
  const fetch = globalThis.fetch;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => url === "/api/runs/latest"
    ? new Response(JSON.stringify({ ...run, status: "paused", plan: { transfers: [] } }))
    : fetch(url, init)));
  render(<SwipePage />);
  expect(await screen.findByRole("button", { name: "Continue with Swipes so far" })).toBeTruthy();
  expect(screen.queryByRole("link", { name: "Return to Plan" })).toBeNull();
});

test("Continue reads the Run again first and continues nothing when its Swipes moved", async () => {
  const user = userEvent.setup();
  const continued = () => (fetch as unknown as { mock: { calls: [string][] } }).mock.calls.some(([url]) => url === "/api/runs/run-1/continue");
  render(<SwipePage />);
  await screen.findByText(/£7.2m/);
  await user.click(screen.getByRole("button", { name: /Accept/ }));
  await screen.findByText("Should he start?");
  // Another tab swiped the bench card meanwhile.
  server = { ...server, swipes: [{ player_id: 101, kind: "accept" }, { player_id: 102, kind: "no_preference" }] };
  await user.click(screen.getByRole("button", { name: "Continue with Swipes so far" }));
  await user.click(screen.getByRole("checkbox"));
  await user.click(screen.getByRole("button", { name: /^Continue/ }));
  expect(await screen.findByText(RUN_MOVED)).toBeTruthy();
  expect(continued()).toBe(false);
  // The server's Swipes are shown: both cards are reviewed.
  expect(await screen.findByText("Review complete")).toBeTruthy();
});

test("a revisit shows the saved Shortlist at once and keeps the card in view", async () => {
  const user = userEvent.setup();
  const first = render(<SwipePage />);
  await screen.findByText(/£7.2m/);
  await user.click(screen.getByRole("button", { name: /Accept/ }));
  await screen.findByText("Should he start?");
  first.unmount();
  render(<SwipePage />);
  expect(screen.getByText("Should he start?")).toBeTruthy();
});

const sources = [
  { expert: "Ann", publisher: "FPL Weekly", link: "https://ann.example/gw15", date: "2026-12-08" },
  { expert: "Bob", publisher: "Pitch Notes", link: "https://bob.example/gw15", date: "2026-12-07" },
];

test("a card names its expert sources with links, or says No expert input", async () => {
  const user = userEvent.setup();
  server = { ...run, shortlist: [{ ...run.shortlist[0], experts: sources }, { ...run.shortlist[1], experts: [] }] };
  render(<SwipePage />);
  await screen.findByText(/£7.2m/);
  const links = screen.getAllByRole("link", { name: /Ann|Bob/ }) as HTMLAnchorElement[];
  expect(links.map((a) => [a.textContent, a.href])).toEqual([
    ["Ann · FPL Weekly", "https://ann.example/gw15"],
    ["Bob · Pitch Notes", "https://bob.example/gw15"],
  ]);
  expect(links[0].rel).toContain("noopener");
  expect(screen.queryByText("No expert input")).toBeNull();
  await user.click(screen.getByRole("button", { name: /Accept/ }));
  await screen.findByText("Should he start?");
  expect(screen.getByText("No expert input")).toBeTruthy();
});

test("a card from a Run without research says No expert input", async () => {
  render(<SwipePage />);
  expect(await screen.findByText("No expert input")).toBeTruthy();
});

test("the page says why no card has expert input", async () => {
  server = { ...run, expert_notice: "No expert advice found for this Gameweek." };
  render(<SwipePage />);
  expect(await screen.findByText("No expert advice found for this Gameweek.")).toBeTruthy();
});

test("Refresh expert views reruns research, then shows the new cards from the first", async () => {
  const user = userEvent.setup();
  const fetch = globalThis.fetch;
  let posted = 0;
  const fresh = { ...run, status: "paused", swipes: [], shortlist: [{ ...run.shortlist[0], player_id: 103, name: "Fresh", experts: sources }, run.shortlist[1]] };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/runs/run-1/expert-views/refresh" && init?.method === "POST") {
      posted += 1;
      server = { ...run, status: "running" };
      return new Response(JSON.stringify(server), { status: 202 });
    }
    if (url === "/api/runs/latest" && posted) {
      server = fresh;
      return new Response(JSON.stringify(server));
    }
    return fetch(url, init);
  }));
  render(<SwipePage />);
  await screen.findByText(/£7.2m/);
  await user.click(screen.getByRole("button", { name: "Refresh expert views" }));
  expect(await screen.findByText("Fresh", { selector: "h3" }, { timeout: 4000 })).toBeTruthy();
  expect(posted).toBe(1);
  expect(screen.getByText("Card 1 of 2", { exact: false })).toBeTruthy();
  expect(screen.getByRole("link", { name: /Ann/ })).toBeTruthy();
});

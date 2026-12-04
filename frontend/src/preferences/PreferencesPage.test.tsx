import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { PreferencesPage } from "./PreferencesPage";
import { RunPanel } from "./RunPanel";
import type { Preferences, Run } from "./types";
import type { Player } from "../players/search";

const EMPTY: Preferences = {
  strategy: "",
  presets: [],
  conviction_bets: [],
  formation: [],
  hit_policy: { margin: null, max_hits: null },
  horizon: 5,
  auto_apply_unapproved: false,
};

const PRESETS = [
  { key: "safe", label: "Play it safe", description: "Discount doubtful players.", rules: {} },
  { key: "bank_transfers", label: "Save free transfers", description: "Bank it.", rules: {} },
];

const OPTIONS = {
  gameweek: 14,
  positions: [
    { id: 1, name: "Goalkeeper", short: "GKP", min_play: 1, max_play: 1 },
    { id: 4, name: "Forward", short: "FWD", min_play: 1, max_play: 3 },
  ],
  players: [
    { id: 7, name: "Saka", team: "ARS", position: 3 },
    { id: 9, name: "Isak", team: "NEW", position: 4 },
  ],
};
const PLAYERS: Player[] = [
  { id: 7, web_name: "Saka", full_name: "Bukayo Saka", club_name: "Arsenal", club_code: "ARS", position: "Midfielder", price: 10, availability: "Available", photo_url: null, badge_url: null },
  { id: 9, web_name: "Isak", full_name: "Alexander Isak", club_name: "Newcastle United", club_code: "NEW", position: "Forward", price: 8, availability: "Available", photo_url: null, badge_url: null },
];

type Handler = (init: RequestInit | undefined) => { status?: number; body: unknown };
let routes: Record<string, Handler>;
let calls: { key: string; body: unknown }[];

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  calls = [];
  routes = {
    "GET /api/preferences": () => ({ body: { preferences: EMPTY, presets: PRESETS } }),
    "GET /api/preferences/options": () => ({ body: OPTIONS }),
    "GET /api/players": () => ({ body: { gameweek: 14, snapshot_time: "2026-12-04T12:00:00Z", players: PLAYERS } }),
    "GET /api/runs/latest": () => ({ status: 404, body: { detail: "no Run yet" } }),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const key = `${init?.method ?? "GET"} ${url}`;
      calls.push({ key, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const handler = routes[key];
      if (!handler) return json(404, { detail: "not found" });
      const { status = 200, body } = handler(init);
      return json(status, body);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("edits and saves strategy, presets, a Conviction bet, formation and Hit policy", async () => {
  routes["PUT /api/preferences"] = (init) => ({
    body: { preferences: JSON.parse(String(init?.body)), presets: PRESETS },
  });
  render(<PreferencesPage />);

  const strategy = await screen.findByLabelText("Strategy");
  fireEvent.change(strategy, { target: { value: "No hits unless a double Gameweek" } });
  fireEvent.click(screen.getByLabelText(/Play it safe/));

  fireEvent.change(screen.getByLabelText("Player"), { target: { value: "Isak" } });
  fireEvent.click(await screen.findByRole("option", { name: /Isak/ }));
  fireEvent.change(screen.getByLabelText("Bet"), { target: { value: "ban" } });
  fireEvent.change(screen.getByLabelText("Until Gameweek"), { target: { value: "16" } });
  fireEvent.click(screen.getByRole("button", { name: "Add bet" }));
  expect(screen.getByText(/Ban Isak \(NEW\) until Gameweek 16/)).toBeTruthy();

  fireEvent.change(screen.getByLabelText("Forward max"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("Hit margin (points)"), { target: { value: "4" } });
  fireEvent.click(screen.getByRole("button", { name: "Save preferences" }));

  await screen.findByText("Saved.");
  const put = calls.find((c) => c.key === "PUT /api/preferences");
  expect(put?.body).toEqual({
    ...EMPTY,
    strategy: "No hits unless a double Gameweek",
    presets: ["safe"],
    conviction_bets: [{ player_id: 9, kind: "ban", until_gw: 16 }],
    formation: [{ position: 4, min: 1, max: 2 }],
    hit_policy: { margin: 4, max_hits: null },
  });
});

test("shows why the server refused the preferences", async () => {
  routes["PUT /api/preferences"] = () => ({
    status: 422,
    body: { detail: "players not in the latest FPL data: [9]" },
  });
  render(<PreferencesPage />);

  fireEvent.click(await screen.findByRole("button", { name: "Save preferences" }));

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("players not in the latest FPL data");
});

test("removes a Conviction bet", async () => {
  routes["GET /api/preferences"] = () => ({
    body: {
      preferences: { ...EMPTY, conviction_bets: [{ player_id: 7, kind: "lock", until_gw: null }] },
      presets: PRESETS,
    },
  });
  render(<PreferencesPage />);

  const row = await screen.findByText(/Lock Saka \(ARS\)/);
  fireEvent.click(within(row.closest("li")!).getByRole("button", { name: "Remove" }));

  expect(screen.queryByText(/Lock Saka/)).toBeNull();
});

const DONE: Run = {
  run_id: "abc",
  status: "done",
  started_at: "2026-12-04T12:00:00+00:00",
  gameweek: 14,
  plan: null,
  rules: { risk_aversion: 1, hit_margin: 3, max_hits: 1, free_transfer_value: 1, horizon: 5, formation: {}, locks: [], bans: [] },
  explanation: { summary: "Roll the free transfer.", risks: ["Isak is doubtful."], source: "llm" },
  notices: ["Your strategy text could not be interpreted (down); this Plan uses your saved presets."],
  lessons_applied: [],
  failure: null,
  llm_calls: 1,
  finished_at: "2026-12-04T12:01:00+00:00",
  elapsed_s: 60,
};

test("runs on demand and shows the explanation, rules and notices", async () => {
  routes["POST /api/runs"] = () => ({ status: 202, body: { run_id: "abc" } });
  routes["GET /api/runs/abc"] = () => ({ body: DONE });
  render(<RunPanel pollMs={1} playerLabel={(id) => `player ${id}`} positions={[]} />);

  fireEvent.click(await screen.findByRole("button", { name: "Run now" }));

  await screen.findByText("Roll the free transfer.");
  expect(screen.getByText("Isak is doubtful.")).toBeTruthy();
  expect(screen.getByText(/could not be interpreted/)).toBeTruthy();
  expect(screen.getByText(/Risk aversion/)).toBeTruthy();
});

test("a failed run shows the failure and the manual fallback link", async () => {
  routes["GET /api/runs/latest"] = () => ({
    body: {
      ...DONE,
      status: "failed",
      explanation: null,
      rules: null,
      notices: [],
      failure: {
        stage: "fetch",
        message: "Could not get current FPL data after 3 tries",
        manual_fallback: { text: "Nothing was changed on your FPL team.", url: "https://fantasy.premierleague.com/transfers" },
      },
    },
  });
  render(<RunPanel pollMs={1} playerLabel={(id) => `player ${id}`} positions={[]} />);

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Could not get current FPL data");
  const link = within(alert).getByRole("link");
  expect(link.getAttribute("href")).toBe("https://fantasy.premierleague.com/transfers");
});

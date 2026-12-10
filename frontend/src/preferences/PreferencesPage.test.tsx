import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { PreferencesPage } from "./PreferencesPage";
import { ThemeProvider } from "../theme";

const initial = {
  strategy: "", presets: [], conviction_bets: [], formation: [],
  hit_policy: { margin: null, max_hits: null }, horizon: 5,
};
const presets = [{ key: "safe", label: "Play it safe", description: "Discount doubtful players.", rules: {} }];
const options = { gameweek: 14, positions: [
  { id: 1, name: "Goalkeeper", short: "GKP", min_play: 1, max_play: 1 },
  { id: 2, name: "Defender", short: "DEF", min_play: 3, max_play: 5 },
  { id: 3, name: "Midfielder", short: "MID", min_play: 2, max_play: 5 },
  { id: 4, name: "Forward", short: "FWD", min_play: 1, max_play: 3 },
] };
const calls: Array<{ method: string; body?: unknown }> = [];
let failSave = false;

beforeEach(() => {
  calls.length = 0;
  failSave = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url.endsWith("/api/preferences") && method === "GET") return Response.json({ preferences: initial, presets });
    if (url.endsWith("/api/preferences/options")) return Response.json(options);
    if (url.endsWith("/api/players")) return Response.json({ players: [], snapshot_time: null, gameweek: 14 });
    if (url.endsWith("/api/runs/latest")) return Response.json({ detail: "no run" }, { status: 404 });
    if (method === "PUT") return failSave ? Response.json({ detail: "server rejected" }, { status: 422 }) : Response.json({ preferences: JSON.parse(String(init?.body)) });
    return Response.json({ detail: "not found" }, { status: 404 });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function renderSettings(path = "/settings/strategy") {
  return render(<ThemeProvider><MemoryRouter initialEntries={[path]}><Routes><Route path="/settings/*" element={<PreferencesPage />} /></Routes></MemoryRouter></ThemeProvider>);
}

test("deep links to Preferences subsections and saves toggles immediately with undo", async () => {
  renderSettings("/settings/strategy");
  expect(await screen.findByRole("heading", { name: "Strategy and presets" })).toBeTruthy();
  expect(screen.getByText("Each change applies from the next Run.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Play it safe" }));
  await waitFor(() => expect(calls.some((call) => call.method === "PUT" && (call.body as { presets: string[] }).presets.includes("safe"))).toBe(true));
  expect(await screen.findByRole("status")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  await waitFor(() => expect((calls.filter((call) => call.method === "PUT").at(-1)?.body as { presets: string[] }).presets).toEqual([]));
});

test("strategy text saves on blur and a rejected save preserves the last saved text", async () => {
  failSave = true;
  renderSettings();
  const strategy = await screen.findByRole("textbox", { name: "Strategy" });
  fireEvent.change(strategy, { target: { value: "Prefer attacking defenders" } });
  fireEvent.blur(strategy);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect((strategy as HTMLTextAreaElement).value).toBe("");
});

test("formation preview lists compact labelled formations and explains newly excluded tiles", async () => {
  renderSettings("/settings/formation");
  expect(await screen.findByRole("heading", { name: "Formation" })).toBeTruthy();
  const list = await screen.findByRole("list", { name: "Possible formations" });
  expect(list.querySelectorAll("li")).toHaveLength(8);
  expect(screen.getByText("3-4-3")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Increase Midfielder min" }));
  expect(await screen.findByRole("listitem", { name: /excluded/i })).toBeTruthy();
  expect(screen.getByText(/Midfielder requires at least 3 starters/i)).toBeTruthy();
  expect(list.querySelector(".pitch-mini")?.getAttribute("aria-hidden")).toBe("true");
});

test("retries failed Settings subsection loads", async () => {
  let failed = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    if (url.endsWith("/api/preferences") && method === "GET" && !failed) { failed = true; return Response.json({ detail: "temporarily unavailable" }, { status: 503 }); }
    if (url.endsWith("/api/preferences") && method === "GET") return Response.json({ preferences: initial, presets });
    if (url.endsWith("/api/preferences/options")) return Response.json(options);
    if (url.endsWith("/api/players")) return Response.json({ players: [] });
    return Response.json({ detail: "not found" }, { status: 404 });
  }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("heading", { name: "Strategy and presets" })).toBeTruthy();
});

test("retries failed Agent and app subsection loads", async () => {
  let failed = false;
  let settingsCalls = 0;
  const settings = { reminder_minutes: 120, backend_order: ["claude", "codex"], call_cap: 12, retry_cap: 3, lessons_enabled: true, projection_minutes_from_starts: true, projection_team_strength: false, projection_strength_blend_weight: 0.5, theme: "system", dry_run: true, confirm_live_writes: false, transfers_write_verified: false, fpl_signed_in: false, last_successful_fetch: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/api/preferences")) return Response.json({ preferences: initial, presets });
    if (url.endsWith("/api/preferences/options")) return Response.json(options);
    if (url.endsWith("/api/players")) return Response.json({ players: [] });
    if (url.endsWith("/api/settings")) {
      settingsCalls += 1;
      // The theme and the section share one read of Settings.
      if (settingsCalls === 1 && !failed) { failed = true; return Response.json({ detail: "temporarily unavailable" }, { status: 503 }); }
      return Response.json(settings);
    }
    return Response.json({ detail: "not found" }, { status: 404 });
  }));
  renderSettings("/settings/reminders");
  fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("heading", { name: "Reminders and automation" })).toBeTruthy();
});

test("projection inputs have independent persisted switches and a configurable blend", async () => {
  let settings = { reminder_minutes: 120, backend_order: ["claude", "codex"], call_cap: 12, retry_cap: 3, lessons_enabled: true, projection_minutes_from_starts: true, projection_team_strength: false, projection_strength_blend_weight: 0.5, theme: "system" as const, dry_run: true, confirm_live_writes: false, transfers_write_verified: false, fpl_signed_in: false, last_successful_fetch: null };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    if (url.endsWith("/api/preferences")) return Response.json({ preferences: initial, presets });
    if (url.endsWith("/api/preferences/options")) return Response.json(options);
    if (url.endsWith("/api/players")) return Response.json({ players: [] });
    if (url.endsWith("/api/settings") && method === "PUT") {
      settings = JSON.parse(String(init?.body));
      return Response.json(settings);
    }
    if (url.endsWith("/api/settings")) return Response.json(settings);
    return Response.json({ detail: "not found" }, { status: 404 });
  }));
  renderSettings("/settings/ai");
  expect(await screen.findByRole("heading", { name: "AI and Lessons" })).toBeTruthy();
  const minutesSwitch = await screen.findByRole("switch", { name: "Use starts and substitute minutes" });
  const strengthSwitch = screen.getByRole("switch", { name: "Use club strength in fixture projections" });
  expect((minutesSwitch as HTMLInputElement).checked).toBe(true);
  expect((strengthSwitch as HTMLInputElement).checked).toBe(false);
  fireEvent.click(strengthSwitch);
  expect(await screen.findByRole("spinbutton", { name: "Club strength blend" })).toBeTruthy();
  await waitFor(() => expect(settings.projection_team_strength).toBe(true));
  fireEvent.click(minutesSwitch);
  await waitFor(() => expect(settings.projection_minutes_from_starts).toBe(false));
});

test("Settings says whether Lessons are used, in words, and links to the short list", async () => {
  const fetch = vi.mocked(globalThis.fetch);
  const baseFetch = fetch.getMockImplementation()!;
  let settings = { backend_order: ["claude", "codex"], lessons_enabled: true };
  fetch.mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.endsWith("/api/settings")) {
      if (init?.method === "PUT") settings = JSON.parse(String(init.body));
      return Response.json(settings);
    }
    if (url.endsWith("/api/retrospectives")) return Response.json({ lessons_gameweek: 14, lessons: [
      { id: "a", factor: 0.1, enabled: true }, { id: "b", factor: -0.1, enabled: true }, { id: "c", factor: -0.1, enabled: false },
    ] });
    return baseFetch(input, init);
  });

  renderSettings("/settings/ai");
  expect(await screen.findByText(/3 current Lessons: 1 to favour, 1 to avoid, 1 you ignored\./)).toBeTruthy();
  expect(screen.getByRole("link", { name: "See the Lessons" }).getAttribute("href")).toBe("/?gw=14&stage=retrospective");
  expect(screen.getByText("Used in your projections")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Ignore all Lessons" }));
  expect(await screen.findByText("Ignored: no Lesson is being used")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Use Lessons" })).toBeTruthy();
  await waitFor(() => expect(settings.lessons_enabled).toBe(false));
});

test("checks subscriptions on demand and shows how to renew an expired sign-in", async () => {
  const fetch = vi.mocked(globalThis.fetch);
  const baseFetch = fetch.getMockImplementation()!;
  const check = vi.fn(() => Response.json({ claude: "token_expired", codex: "available" }));
  fetch.mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.endsWith("/api/settings/llm-status") && init?.method === "POST") return check();
    if (url.endsWith("/api/settings")) return Response.json({ backend_order: ["claude", "codex"] });
    return baseFetch(input, init);
  });

  renderSettings("/settings/ai");
  const button = await screen.findByRole("button", { name: "Check subscriptions" });
  expect(check).not.toHaveBeenCalled();
  fireEvent.click(button);
  expect(await screen.findByText("Claude Code · Sign-in expired")).toBeTruthy();
  expect(screen.getByText("Codex · Available")).toBeTruthy();
  expect(screen.getByText("make llm-login")).toBeTruthy();
});

test("shows each subscription check as it answers and cannot be pressed twice", async () => {
  const fetch = vi.mocked(globalThis.fetch);
  const baseFetch = fetch.getMockImplementation()!;
  let answer: (reply: Response) => void = () => undefined;
  let progress: unknown = null;
  fetch.mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.endsWith("/api/settings/llm-status") && init?.method === "POST") return new Promise<Response>((resolve) => { answer = resolve; });
    if (url.endsWith("/api/actions/llm-check")) return progress ? Response.json(progress) : Response.json({ detail: "none" }, { status: 404 });
    if (url.endsWith("/api/settings")) return Response.json({ backend_order: ["claude", "codex"] });
    return baseFetch(input, init);
  });

  renderSettings("/settings/ai");
  fireEvent.click(await screen.findByRole("button", { name: "Check subscriptions" }));
  const button = screen.getByRole("button", { name: "Checking subscriptions…" });
  expect(button.hasAttribute("disabled")).toBe(true);
  progress = { kind: "llm-check", title: "Checking subscriptions", status: "running", step: "Asking Claude Code and Codex for a one-word reply…", completed: ["Checked Codex"], percent: 50, message: null };
  const card = await screen.findByRole("region", { name: "Checking subscriptions" });
  await waitFor(() => expect(card.textContent).toContain("Latest completed · Checked Codex"));

  answer(Response.json({ detail: "boom" }, { status: 500 }));
  expect(await screen.findByText("Could not check the subscriptions. Try again.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Check subscriptions" }).hasAttribute("disabled")).toBe(false);
});

test("loads the players index only when Conviction bets are opened", async () => {
  const urls: string[] = [];
  const fetch = vi.mocked(globalThis.fetch);
  const baseFetch = fetch.getMockImplementation()!;
  fetch.mockImplementation(async (input, init) => { urls.push(String(input)); return baseFetch(input as string, init); });
  renderSettings("/settings/strategy");
  expect(await screen.findByRole("heading", { name: "Strategy and presets" })).toBeTruthy();
  await waitFor(() => expect(urls.some((url) => url.endsWith("/api/preferences/options"))).toBe(true));
  expect(urls.some((url) => url.endsWith("/api/players"))).toBe(false);
  fireEvent.click(screen.getByRole("link", { name: "Conviction bets" }));
  expect(await screen.findByRole("heading", { name: "Conviction bets" })).toBeTruthy();
  await waitFor(() => expect(urls.filter((url) => url.endsWith("/api/players"))).toHaveLength(1));
  fireEvent.click(screen.getByRole("link", { name: "Formation" }));
  fireEvent.click(await screen.findByRole("link", { name: "Conviction bets" }));
  expect(await screen.findByRole("heading", { name: "Conviction bets" })).toBeTruthy();
  expect(urls.filter((url) => url.endsWith("/api/players"))).toHaveLength(1);
});

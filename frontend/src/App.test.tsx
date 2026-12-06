import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";

afterEach(() => {
  vi.unstubAllGlobals();
});

test("renders three areas and routes legacy links into their areas", async () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  render(<MemoryRouter initialEntries={["/"]}><App /></MemoryRouter>);
  expect(screen.getByRole("link", { name: "This Gameweek" }).getAttribute("href")).toBe("/");
  expect(screen.getByRole("link", { name: "History" }).getAttribute("href")).toBe("/history");
  expect(screen.getByRole("link", { name: "Settings" }).getAttribute("href")).toBe("/settings");
  expect(screen.queryByRole("link", { name: "UI components" })).toBeNull();
  cleanup();
  render(<MemoryRouter initialEntries={["/retrospective"]}><App /></MemoryRouter>);
  expect(await screen.findByRole("heading", { name: "Retrospective" })).toBeTruthy();
});

test("supports Light, Dark and System theme selection persisted in local storage", () => {
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value) });
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  render(<MemoryRouter initialEntries={["/settings/strategy"]}><App /></MemoryRouter>);
  const theme = screen.getAllByRole("combobox", { name: "Theme" })[0];
  fireEvent.change(theme, { target: { value: "dark" } });
  expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
  expect(window.localStorage.getItem("fpl-theme")).toBe("dark");
  fireEvent.change(theme, { target: { value: "system" } });
  expect(document.documentElement.getAttribute("data-theme")).toBe("system");
});

test("header and Appearance share the saved theme across navigation and reload", async () => {
  let settings = { reminder_minutes: 120, auto_apply_unapproved: false, backend_order: ["claude", "codex"], call_cap: 12, retry_cap: 3, lessons_enabled: true, projection_minutes_from_starts: true, projection_team_strength: false, projection_strength_blend_weight: 0.5, theme: "system", dry_run: true, confirm_live_writes: false, transfers_write_verified: false, fpl_signed_in: false, last_successful_fetch: null };
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value) });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/api/settings")) { if (init?.method === "PUT") settings = JSON.parse(String(init.body)); return Response.json(settings); }
    if (url.endsWith("/api/preferences")) return Response.json({ preferences: { strategy: "", presets: [], conviction_bets: [], formation: [], hit_policy: { margin: null, max_hits: null }, horizon: 5, auto_apply_unapproved: false }, presets: [] });
    if (url.endsWith("/api/preferences/options")) return Response.json({ gameweek: null, positions: [] });
    if (url.endsWith("/api/players")) return Response.json({ players: [] });
    return Response.json({ detail: "not found" }, { status: 404 });
  }));
  const view = render(<MemoryRouter initialEntries={["/"]}><App /></MemoryRouter>);
  await screen.findByRole("link", { name: "Settings" });
  await new Promise((resolve) => setTimeout(resolve, 0));
  fireEvent.change(screen.getByRole("combobox", { name: "Theme" }), { target: { value: "light" } });
  await waitFor(() => expect((JSON.parse(String((vi.mocked(fetch).mock.calls.find((call) => call[0] === "/api/settings" && call[1]?.method === "PUT")?.[1]?.body))).theme)).toBe("light"));
  fireEvent.click(screen.getByRole("link", { name: "Settings" }));
  fireEvent.click(await screen.findByRole("link", { name: "Appearance and connection" }));
  expect(await screen.findByRole("combobox", { name: "Theme preference" })).toHaveProperty("value", "light");
  expect(screen.getByRole("combobox", { name: "Theme" })).toHaveProperty("value", "light");
  view.unmount();
  render(<MemoryRouter initialEntries={["/"]}><App /></MemoryRouter>);
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Theme" })).toHaveProperty("value", "light"));
});

test("keeps a device theme and reports an error when the saved setting cannot be written", async () => {
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value) });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/api/settings")) return init?.method === "PUT" ? Response.json({ detail: "offline" }, { status: 503 }) : Response.json({ theme: "system" });
    return Response.json({ detail: "not found" }, { status: 404 });
  }));
  render(<MemoryRouter initialEntries={["/"]}><App /></MemoryRouter>);
  fireEvent.change(screen.getByRole("combobox", { name: "Theme" }), { target: { value: "light" } });
  expect((await screen.findByText(/could not be saved to Settings/)).getAttribute("role")).toBe("alert");
  expect(screen.getByRole("combobox", { name: "Theme" })).toHaveProperty("value", "light");
  expect(storage.get("fpl-theme")).toBe("light");
});

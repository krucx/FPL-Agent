import { cleanup, fireEvent, render, screen } from "@testing-library/react";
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

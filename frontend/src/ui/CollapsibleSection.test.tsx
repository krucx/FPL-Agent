import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { CollapsibleSection } from "./CollapsibleSection";

let values: Map<string, string>;
beforeEach(() => {
  values = new Map();
  Object.defineProperty(window, "localStorage", { configurable: true, value: {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
    clear: () => values.clear(),
  } });
});
afterEach(() => vi.restoreAllMocks());

test("uses its default, exposes an accessible control, and toggles with keyboard", async () => {
  render(<CollapsibleSection id="team" title="Team comparison" defaultOpen summary="3 lines"><p>Current team</p></CollapsibleSection>);

  const button = screen.getByRole("button", { name: "Team comparison" });
  expect(button.getAttribute("aria-expanded")).toBe("true");
  const contentId = button.getAttribute("aria-controls");
  expect(contentId).toBeTruthy();
  expect(document.getElementById(contentId!)).toBeTruthy();
  expect(screen.queryByText("3 lines")).toBeNull();
  expect(screen.getByText("Current team")).toBeTruthy();
  const user = userEvent.setup();
  button.focus();
  await user.keyboard(" ");
  expect(button.getAttribute("aria-expanded")).toBe("false");
  expect(screen.getByText("Current team").parentElement?.hasAttribute("hidden")).toBe(true);
  expect(screen.getByText("3 lines")).toBeTruthy();
  await user.keyboard("{Enter}");
  expect(button.getAttribute("aria-expanded")).toBe("true");
  expect(screen.getByText("Current team")).toBeTruthy();
});

test("remembers the open state per section and falls back when storage throws", async () => {
  const first = render(<CollapsibleSection id="fixtures" title="Fixtures" defaultOpen={false}><p>Fixture grid</p></CollapsibleSection>);
  await userEvent.setup().click(screen.getByRole("button", { name: "Fixtures" }));
  expect(values.get("fpl-section:fixtures")).toBe("open");
  first.unmount();
  render(<CollapsibleSection id="fixtures" title="Fixtures" defaultOpen={false}><p>Fixture grid</p></CollapsibleSection>);
  expect(screen.getByRole("button", { name: "Fixtures" }).getAttribute("aria-expanded")).toBe("true");

  vi.spyOn(window.localStorage, "getItem").mockImplementation(() => { throw new Error("storage unavailable"); });
  vi.spyOn(window.localStorage, "setItem").mockImplementation(() => { throw new Error("storage unavailable"); });
  const fallback = render(<CollapsibleSection id="run-details" title="Run details" defaultOpen={false}><p>Details</p></CollapsibleSection>);
  expect(screen.getByRole("button", { name: "Run details" }).getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(screen.getByRole("button", { name: "Run details" }));
  expect(screen.getByText("Details")).toBeTruthy();
  fallback.unmount();
});

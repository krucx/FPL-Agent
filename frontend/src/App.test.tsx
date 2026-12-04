import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";

afterEach(() => vi.unstubAllGlobals());

test("shows the shell and sends the root path to the review", async () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  render(
    <MemoryRouter initialEntries={["/"]}>
      <App />
    </MemoryRouter>,
  );
  expect(screen.getByText("FPL Agent")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Review" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Preferences" })).toBeTruthy();
  expect(await screen.findByRole("status")).toBeTruthy(); // review is loading
});

import { act, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { lazyPage } from "./lazyPage";

test("shows a loading line, then the page, and loads the chunk once", async () => {
  const load = vi.fn(async () => function Page() { return <h1>Loaded page</h1>; });
  const Page = lazyPage(load);
  render(<Page />);
  expect(screen.getByRole("status").textContent).toBe("Loading…");
  expect(await screen.findByRole("heading", { name: "Loaded page" })).toBeTruthy();
  render(<Page />);
  expect(screen.getAllByRole("heading", { name: "Loaded page" })).toHaveLength(2);
  expect(load).toHaveBeenCalledTimes(1);
});

test("a preloaded page renders at once and a failed load is tried again", async () => {
  let fail = true;
  const load = vi.fn(async () => {
    if (fail) throw new Error("offline");
    return function Page() { return <h1>Second try</h1>; };
  });
  const Page = lazyPage(load);
  await expect(Page.preload()).rejects.toThrow("offline");
  fail = false;
  await act(async () => { await Page.preload(); });
  render(<Page />);
  expect(screen.getByRole("heading", { name: "Second try" })).toBeTruthy();
  expect(load).toHaveBeenCalledTimes(2);
});

test("a chunk that fails to load says so and loads again on Retry", async () => {
  let fail = true;
  const Page = lazyPage(async () => {
    if (fail) throw new Error("Failed to fetch dynamically imported module");
    return function Loaded() { return <h1>After retry</h1>; };
  });
  render(<Page />);
  expect((await screen.findByRole("alert")).textContent).toContain("Failed to fetch");
  fail = false;
  act(() => { screen.getByRole("button", { name: "Retry" }).click(); });
  expect(await screen.findByRole("heading", { name: "After retry" })).toBeTruthy();
});

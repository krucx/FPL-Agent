import { render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { p } from "./fixtures";
import { Pitch } from "./Pitch";

test("keeps the pitch card compact and exposes extra player details in its tooltip", async () => {
  render(<Pitch label="Proposed team" xi={[p(1, "A very long player name", "MID", { price: 150, current_price: 153, news: "Muscle injury", status: "d" })]} bench={[]} captain={1} vice={null} />);
  const card = screen.getByTestId("player-1");
  expect(card.querySelector(".player-title")?.textContent).toContain("A very long player name");
  expect(within(card).getByText("4.2 pts")).toBeTruthy();
  expect(within(card).getByText("£15.0m")).toBeTruthy();
  expect(within(card).getByText("now £15.3m")).toBeTruthy();
  expect(card.querySelector(".card-details")?.getAttribute("title")).toContain("£15.0m · now £15.3m");
  expect(card.querySelector(".card-details")?.getAttribute("title")).toContain("Muscle injury");
  expect(within(card).queryByText(/Muscle injury/)).toBeNull();
});

test("announces editable player cards as named actions with keyboard instructions", () => {
  render(<Pitch label="Proposed team" xi={[p(2, "Salah", "MID", { club: "Liverpool" })]} bench={[]} captain={2} vice={null} editable />);
  const action = screen.getByRole("button", { name: "Salah £6.0m 4.2 pts" });
  expect(action.getAttribute("aria-describedby")).toBeTruthy();
  expect(action.getAttribute("aria-description")).toContain("Midfielder for Liverpool");
  expect(action.getAttribute("aria-description")).toContain("use an arrow key to choose a target");
  expect(screen.getByRole("button", { name: "Pick up captain badge" })).toBeTruthy();
});

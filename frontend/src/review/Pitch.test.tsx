import { render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { p } from "./fixtures";
import { Pitch } from "./Pitch";

test("keeps the pitch card compact and exposes extra player details in its tooltip", async () => {
  render(<Pitch label="Proposed team" xi={[p(1, "A very long player name", "MID", { news: "Muscle injury", status: "d" })]} bench={[]} captain={1} vice={null} />);
  const card = screen.getByTestId("player-1");
  expect(card.querySelector(".player-title")?.textContent).toContain("A very long player name");
  expect(within(card).getByText("4.2 pts")).toBeTruthy();
  expect(within(card).queryByText("£6.0m")).toBeNull();
  expect(card.querySelector(".card-details")?.getAttribute("title")).toContain("£6.0m");
  expect(card.querySelector(".card-details")?.getAttribute("title")).toContain("Muscle injury");
  expect(within(card).queryByText(/Muscle injury/)).toBeNull();
});

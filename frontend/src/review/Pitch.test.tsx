import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { p } from "./fixtures";
import { Pitch } from "./Pitch";

test("keeps the pitch card compact and exposes full player details by keyboard", async () => {
  const user = userEvent.setup();
  render(<Pitch label="Proposed team" xi={[p(1, "A very long player name", "MID", { news: "Muscle injury", status: "d" })]} bench={[]} captain={1} vice={null} />);
  const card = screen.getByTestId("player-1");
  const summary = card.querySelector("summary");
  expect(summary?.textContent).toContain("A very long player name");
  expect(within(card).getByText("4.2 pts")).toBeTruthy();
  expect(within(card).queryByText("£6.0m")).toBeNull();
  await user.click(summary!);
  expect(within(card).getByText(/£6.0m/)).toBeTruthy();
  expect(within(card).getByText(/Muscle injury/)).toBeTruthy();
  expect(card.querySelector("details")?.hasAttribute("open")).toBe(true);
});

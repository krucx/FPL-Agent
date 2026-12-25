import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import type { Player as SearchPlayer } from "../players/search";
import { p, review } from "./fixtures";
import { ReplaceModal, type Insight } from "./ReplaceModal";

const sp = (id: number, name: string, club: string, position: string, price: number, extra: Partial<SearchPlayer> = {}): SearchPlayer => ({
  id, web_name: name, full_name: name, club_name: club === "ARS" ? "Arsenal" : club === "AVL" ? "Aston Villa" : "Chelsea", club_code: club,
  position, price, availability: "Available", photo_url: null, badge_url: null, ...extra,
});
const insight = (projected_points: number, form: number, ownership = 10): Insight => ({
  projected_points, form, ownership,
  fixtures: [{ gameweek: 14, opponent: "AVL", home: true, difficulty: 2 }, { gameweek: 15, opponent: "BOU", home: false, difficulty: 4 }, { gameweek: 16, opponent: "CHE", home: true, difficulty: 3 }],
});
// The Plan holds three ARS players besides the outgoing Palmer (MID), so a fourth ARS player is refused.
const plan = { ...review.plan, bank_after: 20, xi: [...review.plan.xi, p(30, "Ars Two", "DEF"), p(31, "Ars Three", "DEF")], bench: [...review.plan.bench] };
const outgoing = plan.xi.find((player) => player.id === 9)!;
const players = [
  sp(40, "Cheap Mid", "CHE", "Midfielder", 6.0), sp(41, "Star Mid", "CHE", "Midfielder", 7.0), sp(42, "Villa Mid", "AVL", "Midfielder", 5.5, { availability: "Injured · Knee" }),
  sp(43, "Arsenal Mid", "ARS", "Midfielder", 6.5), sp(44, "Rich Mid", "CHE", "Midfielder", 14.0), sp(45, "A Defender", "CHE", "Defender", 5.0),
];
const insights: Record<string, Insight> = { 40: insight(3, 8), 41: insight(6, 4, 55.5), 42: insight(5, 6), 43: insight(9, 9), 44: insight(7, 2) };

function open(onPick = vi.fn(), onClose = vi.fn()) {
  render(<ReplaceModal outgoing={outgoing} plan={plan} players={players} insights={insights} onPick={onPick} onClose={onClose} />);
  return { onPick, onClose, dialog: screen.getByRole("dialog") };
}
const names = (dialog: HTMLElement) => within(within(dialog).getByRole("listbox")).getAllByRole("option").map((row) => within(row).getByRole("heading", { level: 3 }).textContent);

test("locks the position to the outgoing player and sorts by projected points", () => {
  const { dialog } = open();
  expect(screen.getByText(/Replace Palmer/)).toBeTruthy();
  expect(names(dialog)).toEqual(["Arsenal Mid", "Rich Mid", "Star Mid", "Villa Mid", "Cheap Mid"]);
  expect(within(dialog).queryByText("A Defender")).toBeNull();
  expect(within(dialog).queryByLabelText("Filter by position")).toBeNull();
});

test("sorts by form or price", async () => {
  const user = userEvent.setup(); const { dialog } = open();
  await user.click(within(dialog).getByRole("button", { name: "Form" }));
  expect(names(dialog)).toEqual(["Arsenal Mid", "Cheap Mid", "Villa Mid", "Star Mid", "Rich Mid"]);
  await user.click(within(dialog).getByRole("button", { name: "Price" }));
  expect(names(dialog)).toEqual(["Rich Mid", "Star Mid", "Arsenal Mid", "Cheap Mid", "Villa Mid"]);
});

test("shows price, form, projection, three fixtures, ownership and availability", () => {
  const { dialog } = open();
  const row = within(dialog).getByRole("option", { name: /Star Mid/ });
  expect(row.textContent).toContain("£7.0m");
  expect(row.textContent).toContain("Form 4.0");
  expect(row.textContent).toContain("6.0 pts");
  expect(row.textContent).toContain("55.5%");
  expect(row.textContent).toContain("AVL (H)");
  expect(row.textContent).toContain("BOU (A)");
  expect(row.textContent).toContain("CHE (H)");
  expect(within(dialog).getByRole("option", { name: /Villa Mid/ }).textContent).toContain("Injured · Knee");
});

test("search, club, max price and availability filters work together", async () => {
  const user = userEvent.setup(); const { dialog } = open();
  await user.selectOptions(within(dialog).getByLabelText("Filter by club"), "CHE");
  expect(names(dialog)).toEqual(["Rich Mid", "Star Mid", "Cheap Mid"]);
  await user.type(within(dialog).getByLabelText("Max price"), "7");
  expect(names(dialog)).toEqual(["Star Mid", "Cheap Mid"]);
  await user.type(within(dialog).getByRole("searchbox", { name: "Search by name" }), "star");
  expect(names(dialog)).toEqual(["Star Mid"]);
  await user.selectOptions(within(dialog).getByLabelText("Filter by availability"), "Unavailable");
  expect(within(dialog).getByText("No matching players")).toBeTruthy();
});

test("a fourth player from one club stays listed, greyed out, with the reason, and cannot be picked", async () => {
  const user = userEvent.setup(); const { dialog, onPick } = open();
  const row = within(dialog).getByRole("option", { name: /Arsenal Mid/ });
  expect(row.getAttribute("aria-disabled")).toBe("true");
  expect(row.textContent).toContain("Already 3 from Arsenal");
  await user.click(row);
  expect(onPick).not.toHaveBeenCalled();
});

test("keeps today's affordability: players above the Bank are listed but not pickable", async () => {
  const user = userEvent.setup(); const { dialog, onPick } = open();
  const row = within(dialog).getByRole("option", { name: /Rich Mid/ });
  expect(row.getAttribute("aria-disabled")).toBe("true");
  await user.click(row);
  expect(onPick).not.toHaveBeenCalled();
});

test("stays open on a click inside, picks a player, and closes on the button or Escape", async () => {
  const user = userEvent.setup(); const { dialog, onPick, onClose } = open();
  await user.click(within(dialog).getByRole("searchbox", { name: "Search by name" }));
  await user.click(within(dialog).getByText(/Replace Palmer/));
  expect(onClose).not.toHaveBeenCalled();
  await user.click(within(dialog).getByRole("option", { name: /Star Mid/ }));
  expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: 41 }));
  await user.click(within(dialog).getByRole("button", { name: "Close" }));
  expect(onClose).toHaveBeenCalledTimes(1);
  await user.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalledTimes(2);
});

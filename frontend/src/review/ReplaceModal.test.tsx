import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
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
const plan = { ...review.plan, bank_after: 20, xi: [...review.plan.xi.map((player) => player.id === 9 ? { ...player, price: 105 } : player), p(30, "Ars Two", "DEF"), p(31, "Ars Three", "DEF")], bench: [...review.plan.bench] };
const outgoing = plan.xi.find((player) => player.id === 9)!;
const players = [
  sp(40, "Cheap Mid", "CHE", "Midfielder", 6.0), sp(41, "Star Mid", "CHE", "Midfielder", 7.0), sp(42, "Villa Mid", "AVL", "Midfielder", 5.5, { availability: "Injured · Knee" }),
  sp(43, "Arsenal Mid", "ARS", "Midfielder", 6.5), sp(44, "Rich Mid", "CHE", "Midfielder", 14.0), sp(45, "A Defender", "CHE", "Defender", 5.0),
];
const insights: Record<string, Insight> = { 40: insight(3, 8), 41: insight(6, 4, 55.5), 42: insight(5, 6), 43: insight(9, 9), 44: insight(7, 2) };

function open(onPick = vi.fn(), onClose = vi.fn(), list = players, shown = plan) {
  render(<ReplaceModal outgoing={outgoing} plan={shown} players={list} insights={insights} onPick={onPick} onClose={onClose} />);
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

test("every row shows what is left or how far over the Bank the swap goes", () => {
  const { dialog } = open();
  expect(within(dialog).getByText(/£12\.5m to spend on this swap/)).toBeTruthy();
  expect(within(dialog).getByRole("option", { name: /Star Mid/ }).textContent).toContain("✓ £5.5m left");
  expect(within(dialog).getByRole("option", { name: /Cheap Mid/ }).textContent).toContain("✓ £6.5m left");
  const rich = within(dialog).getByRole("option", { name: /Rich Mid/ });
  expect(rich.textContent).toContain("£1.5m over");
  expect(rich.textContent).not.toContain("✓");
});

test("a swap that lands exactly on £0.0m fits", () => {
  const { dialog } = open(vi.fn(), vi.fn(), [...players, sp(46, "Exact Mid", "CHE", "Midfielder", 12.5)]);
  const row = within(dialog).getByRole("option", { name: /Exact Mid/ });
  expect(row.textContent).toContain("✓ £0.0m left");
  expect(row.getAttribute("aria-disabled")).toBe("false");
});

test("prices are compared in whole tenths, so £12.3m exactly fits", () => {
  const { dialog } = open(vi.fn(), vi.fn(), [sp(47, "Odd Mid", "CHE", "Midfielder", 12.3)], { ...plan, bank_after: 18 });
  expect(within(dialog).getByRole("option", { name: /Odd Mid/ }).textContent).toContain("✓ £0.0m left");
});

test("an over-budget player can be picked", async () => {
  const user = userEvent.setup(); const { dialog, onPick } = open();
  const row = within(dialog).getByRole("option", { name: /Rich Mid/ });
  expect(row.getAttribute("aria-disabled")).toBe("false");
  await user.click(row);
  expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: 44 }));
});

test("a second edit after an over-budget one measures from the negative Bank after", () => {
  const over = { ...plan, bank_after: -15 };
  const { dialog } = open(vi.fn(), vi.fn(), players, over);
  expect(within(dialog).getByText(/£9\.0m to spend on this swap/)).toBeTruthy();
  expect(within(dialog).getByRole("option", { name: /Star Mid/ }).textContent).toContain("✓ £2.0m left");
  expect(within(dialog).getByRole("option", { name: /Rich Mid/ }).textContent).toContain("£5.0m over");
});

test("the text still makes sense when the swap starts from a negative amount", () => {
  const { dialog } = open(vi.fn(), vi.fn(), players, { ...plan, bank_after: -130 });
  expect(within(dialog).getByText(/£2\.5m over budget before this swap/)).toBeTruthy();
  expect(within(dialog).queryByText(/to spend/)).toBeNull();
});

test("an owned player the Plan sells costs his Selling price, not his current price", async () => {
  const user = userEvent.setup();
  const saka = p(3, "Saka", "MID", { price: 100 });
  const withSale = { ...plan, transfers: [{ out: saka, in: outgoing, points_diff: 1 }] };
  const sakaRow = sp(3, "Saka", "CHE", "Midfielder", 13.0);
  const { dialog, onPick } = open(vi.fn(), vi.fn(), [...players.filter((x) => x.id !== 3), sakaRow], { ...withSale, bank_after: 20 });
  const row = within(dialog).getByRole("option", { name: /Saka/ });
  expect(row.textContent).toContain("✓ £2.5m left");
  expect(row.textContent).toContain("£10.0m");
  expect(row.textContent).toContain("now £13.0m");
  await user.type(within(dialog).getByLabelText("Max price"), "10");
  expect(names(dialog)).toContain("Saka");
  await user.click(within(dialog).getByRole("option", { name: /Saka/ }));
  expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: 3 }));
});

test("the max price filter uses the same number as the budget label", async () => {
  const user = userEvent.setup(); const { dialog } = open();
  await user.type(within(dialog).getByLabelText("Max price"), "6.5");
  expect(names(dialog)).toEqual(["Arsenal Mid", "Villa Mid", "Cheap Mid"]);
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

test("a player without insights never shows the players-index projection under the Projected label", () => {
  const { dialog } = open(vi.fn(), vi.fn(), [...players, sp(48, "No Insight", "CHE", "Midfielder", 5.0, { projected_points: 8.4 })]);
  const row = within(dialog).getByRole("option", { name: /No Insight/ });
  expect(row.textContent).not.toContain("8.4");
  expect(within(row).getByText("Projected points").nextElementSibling?.textContent).toBe("–");
  expect(names(dialog).at(-1)).toBe("No Insight");
});

test("focus returns to the button that opened it after Escape", async () => {
  const user = userEvent.setup();
  function Host() {
    const [shown, setShown] = useState(false);
    return <><button onClick={() => setShown(true)}>Replace Palmer</button>
      {shown && <ReplaceModal outgoing={outgoing} plan={plan} players={players} insights={insights} onPick={vi.fn()} onClose={() => setShown(false)} />}</>;
  }
  render(<Host />);
  const opener = screen.getByRole("button", { name: "Replace Palmer" });
  await user.click(opener);
  await screen.findByRole("dialog");
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(opener);
});

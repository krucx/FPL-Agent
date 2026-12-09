import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import CardsAndExperts, { type CardsDoc, type ExpertsDoc } from "./CardsAndExperts";

afterEach(cleanup);

const card = (id: number, name: string, projected: number | null, actual: number) => ({ id, name, team: "ARS", position: 3, category: "transfer", projected, actual });
const cards: CardsDoc = {
  groups: [
    { cite: "cards:accept", decision: "accept", label: "Accepted", cards: [card(4, "Dan", 6, 12), card(5, "Eve", 5, 2)], actual: 14, projected: 11, average: 7 },
    { cite: "cards:reject", decision: "reject", label: "Rejected", cards: [card(6, "Fay", 4, 9)], actual: 9, projected: 4, average: 9 },
  ],
  comparison: {
    cite: "curation", available: true, both: 1, code_targets: 8,
    curated: { players: [{ id: 4, name: "Dan", rank: 1, actual: 12 }, { id: 6, name: "Fay", rank: 2, actual: 9 }], actual: 21, average: 10.5 },
    code: { players: [{ id: 5, name: "Eve", rank: 1, actual: 2 }, { id: 4, name: "Dan", rank: 2, actual: 12 }], actual: 14, average: 7 },
  },
};
const experts: ExpertsDoc = {
  notice: null,
  picks: [
    { gameweek: 13, expert: "Ann Pundit", publisher: "Site A", link: "https://a.example/x", player_id: 4, name: "Dan", kept: true, why: null, actual: 12 },
    { gameweek: 13, expert: "Ann Pundit", publisher: "Site A", link: "https://a.example/x", player_id: 6, name: "Fay", kept: false, why: "Data contradicts it.", actual: 9 },
  ],
  records: [
    { expert: "Ann Pundit", publisher: "Site A", gameweeks: [12, 13], kept: { picks: 2, actual: 18, average: 9, unscored: 0 }, dropped: { picks: 1, actual: 9, average: 9, unscored: 0 } },
  ],
};

test("card outcomes are grouped by Swipe", () => {
  render(<CardsAndExperts cards={cards} experts={experts} />);
  const section = screen.getByRole("region", { name: "Cards and experts" });
  const accepted = within(section).getByText("Accepted").closest("li")!;
  expect(accepted.textContent).toContain("2 cards");
  expect(accepted.textContent).toContain("14 points against 11 projected");
  expect(accepted.textContent).toContain("Dan 12");
  expect(within(section).getByText("Rejected").closest("li")!.textContent).toContain("Fay 9");
});

test("curated cards are compared with code's top 8", () => {
  render(<CardsAndExperts cards={cards} experts={experts} />);
  const comparison = screen.getByRole("heading", { name: "Curated cards against code's top 8" }).parentElement!;
  expect(comparison.textContent).toContain("10.5 points a card");
  expect(comparison.textContent).toContain("7 points a card");
  expect(comparison.textContent).toContain("1 player in both");
});

test("the comparison says why it is unavailable", () => {
  render(<CardsAndExperts cards={{ groups: [], comparison: { cite: "curation", available: false, reason: "The cards were picked by code, so there is no curation to compare." } }} experts={{ notice: null, picks: [], records: [] }} />);
  expect(screen.getByText(/picked by code, so there is no curation/)).toBeTruthy();
  expect(screen.getByText(/No Shortlist cards were shown/)).toBeTruthy();
});

test("each expert pick shows whether it was kept or dropped, and its points", () => {
  render(<CardsAndExperts cards={cards} experts={experts} />);
  const table = screen.getByRole("table", { name: "Expert picks this Gameweek" });
  expect(within(table).getByRole("row", { name: /Dan/ }).textContent).toContain("Kept");
  const dropped = within(table).getByRole("row", { name: /Fay/ });
  expect(dropped.textContent).toContain("Dropped");
  expect(dropped.textContent).toContain("Data contradicts it.");
  expect(dropped.textContent).toContain("9");
});

test("each expert's season record covers kept and dropped picks and is shown only", () => {
  render(<CardsAndExperts cards={cards} experts={experts} />);
  const row = within(screen.getByRole("table", { name: "Expert season records" })).getByRole("row", { name: /Ann Pundit/ });
  expect(row.textContent).toContain("2 picks · 9 a pick");
  expect(row.textContent).toContain("1 pick · 9 a pick");
  expect(screen.getByText(/do not change how much any expert counts/)).toBeTruthy();
});

test("research that failed says there was no expert input", () => {
  render(<CardsAndExperts cards={cards} experts={{ notice: "No provider is configured for expert research.", picks: [], records: [] }} />);
  expect(screen.getByText(/No expert input: No provider is configured/)).toBeTruthy();
});

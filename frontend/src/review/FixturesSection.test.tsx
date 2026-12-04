import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { FixturesSection } from "./FixturesSection";
import type { FixtureGridData } from "./types";
import type { Player } from "../players/search";

const grid: FixtureGridData = {
  gameweeks: [14, 15],
  rows: [{ team_id: 1, team: "ARS", cells: [
    { gameweek: 14, kind: "single", fixtures: [{ opponent: "AVL", home: true, difficulty: 2 }] },
    { gameweek: 15, kind: "double", fixtures: [{ opponent: "ARS", home: false, difficulty: 4 }] },
  ] }],
};
const player = (club_code: string, badge_url: string | null): Player => ({
  id: club_code.length, web_name: "Player", full_name: "Player", club_name: club_code,
  club_code, position: "Midfielder", price: 5, availability: "Available", photo_url: null, badge_url,
});

beforeEach(() => {
  Object.defineProperty(window, "localStorage", { configurable: true, value: { getItem: () => null, setItem: () => undefined } });
});
afterEach(() => vi.restoreAllMocks());

test("fixture section is collapsed by default and shows cached badges for clubs and opponents", async () => {
  const user = userEvent.setup();
  render(<FixturesSection grid={grid} players={[player("ARS", "/assets/clubs/1.png"), player("AVL", "/assets/clubs/2.png")]} />);
  const toggle = screen.getByRole("button", { name: /^Fixtures/ });
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  expect(screen.getByText("2 Gameweeks · 1 club")).toBeTruthy();
  await user.click(toggle);
  const table = screen.getByRole("table", { name: "Fixture difficulty" });
  expect(table.querySelectorAll("img")).toHaveLength(3);
  expect(table.textContent).toContain("GW14");
  expect(table.textContent).toContain("GW15");
  expect(table.textContent).toContain("2");
});

test("missing or blank cached badges show the club short name in an accent circle", async () => {
  const user = userEvent.setup();
  render(<FixturesSection grid={grid} players={[player("ARS", "")]} />);
  await user.click(screen.getByRole("button", { name: /^Fixtures/ }));
  const table = screen.getByRole("table", { name: "Fixture difficulty" });
  expect(within(table).getAllByText("ARS")).toHaveLength(2);
  expect(within(table).getByText("AVL")).toBeTruthy();
  expect(table.querySelectorAll(".fixture-badge-fallback")).toHaveLength(3);
  expect(table.querySelectorAll("img")).toHaveLength(0);
});

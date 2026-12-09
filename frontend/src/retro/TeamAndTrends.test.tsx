import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { Notes, Trends, YourTeam, type ReviewNotes, type TeamDoc, type TrendsDoc } from "./TeamAndTrends";

afterEach(cleanup);

const team: TeamDoc = {
  alternatives_available: true,
  players: [
    { id: 2, cite: "player:2", name: "Isak", position: "FWD", role: "starter", captain: true, vice_captain: false, projected: 6, actual: 2, minutes: 90, alternative: { id: 9, name: "Watkins", price: 8.5, actual: 12 } },
    { id: 3, cite: "player:3", name: "Rice", position: "MID", role: "bench", captain: false, vice_captain: false, projected: null, actual: 3, minutes: 0, alternative: null },
  ],
  transfers: [{ cite: "transfer:4-3", in: { id: 3, name: "Rice", projected: null, actual: 3 }, out: { id: 4, name: "Saka", projected: 5, actual: 12 }, difference: -9 }],
};
const trends: TrendsDoc = {
  gameweeks: [9, 10, 11, 12, 13],
  groups: [
    { cite: "trend:1-3", club: "Bournemouth", position: "MID", projected: 50, actual: 36, difference: -14, below: 4, above: 1, goals: 3, clean_sheets: 0, xg: 4.2, owned: true, flag: "cold_owned" },
    { cite: "trend:2-2", club: "Arsenal", position: "DEF", projected: 40, actual: 52, difference: 12, below: 1, above: 4, goals: 2, clean_sheets: 3, xg: 1.1, owned: false, flag: "hot_unowned" },
    { cite: "trend:3-4", club: "Fulham", position: "FWD", projected: 30, actual: 31, difference: 1, below: 2, above: 3, goals: 1, clean_sheets: 0, xg: 2, owned: false, flag: null },
  ],
};

test("Your team lists projected and actual points, roles, transfers and the best affordable alternative", () => {
  render(<YourTeam team={team} />);
  const section = screen.getByRole("region", { name: "Your team" });
  const isak = within(section).getByRole("row", { name: /Isak/ });
  expect(isak.textContent).toContain("Captain");
  expect(isak.textContent).toContain("6");
  expect(isak.textContent).toContain("Watkins");
  expect(isak.textContent).toContain("£8.5m");
  expect(within(section).getByRole("row", { name: /Rice/ }).textContent).toContain("Bench");
  expect(within(section).getByText(/Rice in/).closest("li")!.textContent).toContain("Saka out");
});

test("Your team says when the Deadline prices were not saved", () => {
  render(<YourTeam team={{ ...team, alternatives_available: false }} />);
  expect(screen.getByText(/best affordable alternative needs the prices saved/i)).toBeTruthy();
});

test("trends flag the groups you hold that are cold and the hot groups you lack", () => {
  render(<Trends trends={trends} />);
  const section = screen.getByRole("region", { name: "Club and position trends" });
  expect(within(section).getByText(/Bournemouth MID/).closest("li")!.textContent).toContain("Cold, and you hold them");
  expect(within(section).getByText(/Arsenal DEF/).closest("li")!.textContent).toContain("Hot, and you do not hold them");
  expect(within(section).queryByText(/Fulham FWD/)).toBeNull();
  expect(section.textContent).toContain("Gameweeks 9 to 13");
});

test("each part is a collapsible section", () => {
  render(<YourTeam team={team} />);
  const trigger = screen.getByRole("button", { name: /Your team/ });
  expect(trigger.getAttribute("aria-expanded")).toBe("true");
  fireEvent.click(trigger);
  expect(trigger.getAttribute("aria-expanded")).toBe("false");
});

test("notes show the row each one cites", () => {
  const notes: ReviewNotes = { source: "llm", went_well: [{ text: "Isak held.", cite: "player:2" }], went_wrong: [{ text: "Cold.", cite: "trend:1-3" }], improve: [] };
  render(<Notes notes={notes} team={team} trends={trends} />);
  expect(screen.getByText("Isak held.").closest("p")!.textContent).toContain("Your team: Isak");
  expect(screen.getByText("Cold.").closest("p")!.textContent).toContain("Trends: Bournemouth MID");
});

test("notes written before citations still show", () => {
  const notes = { source: "llm", went_well: ["An old line."], went_wrong: [], improve: [] } as unknown as ReviewNotes;
  render(<Notes notes={notes} />);
  expect(screen.getByText("An old line.")).toBeTruthy();
});

test("notes name the card group, the curation comparison and the expert picks they cite", () => {
  const notes: ReviewNotes = { source: "code", went_well: [{ text: "Accepted held.", cite: "cards:accept" }, { text: "Curation won.", cite: "curation" }], went_wrong: [{ text: "Dropped did well.", cite: "experts" }], improve: [] };
  const cards = { groups: [{ cite: "cards:accept", decision: "accept", label: "Accepted", cards: [], actual: 0, projected: null, average: 0 }], comparison: { cite: "curation", available: false as const, reason: "" } };
  render(<Notes notes={notes} cards={cards} />);
  expect(screen.getByText("Accepted held.").closest("p")!.textContent).toContain("Cards: Accepted");
  expect(screen.getByText("Curation won.").closest("p")!.textContent).toContain("curated against code's top 8");
  expect(screen.getByText("Dropped did well.").closest("p")!.textContent).toContain("Experts: kept against dropped picks");
});

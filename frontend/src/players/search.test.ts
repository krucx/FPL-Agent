import { expect, test } from "vitest";
import { rankPlayers, searchChips, type Player } from "./search";

const players: Player[] = [
  { id: 1, web_name: "Ødegaard", full_name: "Martin Ødegaard", club_name: "Arsenal", club_code: "ARS", position: "Midfielder", price: 8.5, availability: "Available", photo_url: null, badge_url: null },
  { id: 2, web_name: "Odegaardson", full_name: "Odd Odegaardson", club_name: "Brighton", club_code: "BHA", position: "Defender", price: 4.5, availability: "Available", photo_url: null, badge_url: null },
  { id: 3, web_name: "Saliba", full_name: "William Saliba", club_name: "Arsenal", club_code: "ARS", position: "Defender", price: 6.0, availability: "Available", photo_url: null, badge_url: null },
];

test("search folds accents, tolerates small typos, recognizes positions and club codes", () => {
  expect(rankPlayers(players, "odegaard")[0]?.id).toBe(1);
  expect(rankPlayers(players, "salib")[0]?.id).toBe(3);
  expect(rankPlayers(players, "mid ars").map((p) => p.id)).toContain(1);
  expect(rankPlayers(players, "BHA")[0]?.id).toBe(2);
  expect(searchChips("mid ars", players)).toEqual(["Position: Midfielder", "Club: Arsenal"]);
});


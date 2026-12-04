import { render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { PlanSummary } from "./PlanSummary";
import { review } from "./fixtures";

const players = [...review.plan.xi, ...review.plan.bench, ...review.plan.transfers.map((t) => t.out)].map((p) => ({
  id: p.id, web_name: p.name, full_name: p.name, club_name: p.club, club_code: p.club,
  position: ({ GK: "Goalkeeper", DEF: "Defender", MID: "Midfielder", FWD: "Forward" } as const)[p.position],
  price: p.price / 10, availability: "Available", photo_url: `/assets/players/${p.id}.png`, badge_url: "/assets/clubs/1.png",
}));

test("renders transfers and captaincy as player cards with grounded stats", () => {
  render(<PlanSummary plan={review.plan} players={players} />);
  expect(screen.getByRole("group", { name: /Transfer: out Saka, in Palmer, gain \+3\.5 points/ })).toBeTruthy();
  const saka = screen.getByRole("group", { name: "Out: Saka, ARS, Midfielder, £10.0m" });
  expect(within(saka).getByText("Saka")).toBeTruthy();
  expect(saka.querySelector("img[src='/assets/players/3.png']")).toBeTruthy();
  expect(saka.querySelector("img.player-badge")).toBeTruthy();
  expect(screen.getByRole("group", { name: /Captain: Haaland/ })).toBeTruthy();
  expect(screen.getByRole("group", { name: /Vice-captain: Palmer/ })).toBeTruthy();
  expect(screen.getByText("£0.0m", { selector: ".plan-stat-value" })).toBeTruthy();
  expect(document.querySelector(".plan-stats")?.textContent).toContain("61.3 vs 57.8 · +3.5 net");
});

test("labels a hit and negative net gain in words and visually", () => {
  render(<PlanSummary plan={{ ...review.plan, hit_cost: 4, net_gain: -1.2 }} players={players} />);
  expect(screen.getByText("4 point hit", { selector: ".plan-stat-value" })).toBeTruthy();
  expect(document.querySelector(".plan-stat-negative")?.textContent).toContain("−1.2 net loss");
  expect(document.querySelector(".plan-stat-hit")).toBeTruthy();
  expect(document.querySelector(".plan-stat-negative")).toBeTruthy();
});

test("shows a friendly banked transfer empty state", () => {
  render(<PlanSummary plan={{ ...review.plan, transfers: [] }} players={players} />);
  expect(screen.getByText("No transfers this Gameweek. Your free transfer is banked.")).toBeTruthy();
});

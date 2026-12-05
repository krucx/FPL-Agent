import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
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

test("offers only available supported chips and reports the owner's selection against no chip", async () => {
  const onEdit = vi.fn();
  const chips = {
    slots: [
      { name: "bboost", label: "Bench Boost", start: 1, stop: 19, number: 1, remaining: 1, status: "available" as const, used_event: null, icon_key: "bboost", supported: true },
      { name: "wildcard", label: "Wildcard", start: 2, stop: 19, number: 1, remaining: 0, status: "used" as const, used_event: 12, icon_key: "wildcard", supported: true },
      { name: "manager", label: "Manager", start: 10, stop: 30, number: 1, remaining: 1, status: "available" as const, used_event: null, icon_key: "manager", supported: false },
    ],
    advice: [{ name: "bboost", label: "Bench Boost", action: "hold" as const, gameweek: 14, value: 0, window_start: 1, window_stop: 19, reason: "The agent advises holding this chip." }],
    recommended: null,
    warnings: [],
    verdict: { action: "hold" as const, reason: "The agent advises holding this chip." },
  };
  const user = userEvent.setup();
  render(<PlanSummary plan={{ ...review.plan, chip: "bboost", chip_comparison: { projected_points_without_chip: 60, hit_cost_without_chip: 4, projected_difference: -2.5 } }} players={players} chips={chips} onEdit={onEdit} />);
  const selector = screen.getByRole("combobox", { name: "Choose a chip to play" });
  expect(within(selector).getByRole("option", { name: "Bench Boost" })).toBeTruthy();
  expect(within(selector).queryByRole("option", { name: "Wildcard" })).toBeNull();
  expect(within(selector).queryByRole("option", { name: "Manager" })).toBeNull();
  expect(screen.getByText("-2.5 projected points vs no chip")).toBeTruthy();
  expect(screen.getByText(/Agent advice — Hold: The agent advises holding this chip/)).toBeTruthy();
  await user.selectOptions(selector, "");
  expect(onEdit).toHaveBeenCalledWith({ chip: null });
});

test("asks before a Wildcard replaces manual edits and sends explicit confirmation", async () => {
  const onEdit = vi.fn();
  const chips = {
    slots: [{ name: "wildcard", label: "Wildcard", start: 2, stop: 19, number: 1, remaining: 1, status: "available" as const, used_event: null, icon_key: "wildcard", supported: true }],
    advice: [], recommended: null, warnings: [],
  };
  const user = userEvent.setup();
  vi.stubGlobal("confirm", vi.fn(() => true));
  render(<PlanSummary plan={{ ...review.plan, edited_by_owner: true, has_manual_edits: true }} players={players} chips={chips} onEdit={onEdit} />);
  await user.selectOptions(screen.getByRole("combobox", { name: "Choose a chip to play" }), "wildcard");
  expect(window.confirm).toHaveBeenCalled();
  expect(onEdit).toHaveBeenCalledWith({ chip: "wildcard", confirm_discard: true });
  vi.unstubAllGlobals();
});

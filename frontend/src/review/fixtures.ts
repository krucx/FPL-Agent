import { noChips } from "../chips/types";
import type { Player, Review } from "./types";

export const p = (id: number, name: string, position: Player["position"], extra: Partial<Player> = {}): Player => ({
  id, name, position, club: "ARS", price: 60, status: "a", chance: null, news: "",
  projected_points: 4.2, horizon_points: 20, ...extra,
});

const xi = [p(1, "Raya", "GK"), p(2, "Gabriel", "DEF"), p(3, "Saka", "MID", { status: "d", chance: 75, news: "Knock" }),
  p(4, "Haaland", "FWD")];
const bench = [p(5, "Flekken", "GK"), p(6, "Bench Def", "DEF")];

export const review: Review = {
  gameweek: 14,
  deadline: "2026-12-05T11:00:00Z",
  dry_run: true,
  transfers_write_verified: false,
  current_team: { xi, bench, captain: 4, vice_captain: 3, bank: 5, free_transfers: 1 },
  fixture_grid: {
    gameweeks: [14, 15],
    rows: [
      { team_id: 1, team: "ARS", cells: [
        { gameweek: 14, kind: "single", fixtures: [{ opponent: "AVL", home: true, difficulty: 2 }] },
        { gameweek: 15, kind: "double", fixtures: [{ opponent: "BOU", home: false, difficulty: 3 }, { opponent: "BRE", home: true, difficulty: 4 }] },
      ] },
      { team_id: 2, team: "AVL", cells: [
        { gameweek: 14, kind: "single", fixtures: [{ opponent: "ARS", home: false, difficulty: 4 }] },
        { gameweek: 15, kind: "blank", fixtures: [] },
      ] },
    ],
  },
  plan: {
    id: "plan1", gameweek: 14, horizon: 5,
    transfers: [{ out: p(3, "Saka", "MID", { price: 100 }), in: p(9, "Palmer", "MID", { price: 105 }), points_diff: 3.5 }],
    bank_after: 0, hit_cost: 0, hits: 0, free_transfers_used: 1, free_transfers_next: 1,
    captain: p(4, "Haaland", "FWD"), vice_captain: p(9, "Palmer", "MID"),
    xi: [p(1, "Raya", "GK"), p(2, "Gabriel", "DEF"), p(9, "Palmer", "MID"), p(4, "Haaland", "FWD")],
    bench, projected_points: 61.3, keep_points: 57.8, net_gain: 3.5, chip: null,
    warnings: ["Doubtful: Palmer (75% chance of playing)"],
    lineup_limits: { size: 4, positions: { 1: { minimum: 1, maximum: 1 }, 2: { minimum: 1, maximum: 2 }, 3: { minimum: 0, maximum: 1 }, 4: { minimum: 1, maximum: 1 } } },
  },
  chips: noChips,
  swap_candidates: [p(20, "Salah", "MID", { price: 100 }), p(21, "Isak", "FWD", { price: 90 })],
  replacement_insights: {
    20: { projected_points: 6.4, form: 7.1, ownership: 48.2, fixtures: [{ gameweek: 14, opponent: "AVL", home: true, difficulty: 2 }, { gameweek: 15, opponent: "BOU", home: false, difficulty: 3 }, { gameweek: 16, opponent: "BRE", home: true, difficulty: 4 }] },
    21: { projected_points: 5.1, form: 5.5, ownership: 12.0, fixtures: [] },
  },
};

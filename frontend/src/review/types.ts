import type { ChipReport } from "../chips/types";

// Shapes returned by GET /api/review and the plan endpoints. Prices are tenths of a million.
export interface Player {
  id: number;
  name: string;
  position: "GK" | "DEF" | "MID" | "FWD";
  club: string;
  price: number;
  status: string;
  chance: number | null;
  news: string;
  projected_points: number;
  horizon_points: number;
}

export interface CurrentTeam {
  xi: Player[];
  bench: Player[];
  captain: number | null;
  vice_captain: number | null;
  bank: number;
  free_transfers: number;
}

export interface FixtureCell {
  gameweek: number;
  kind: "single" | "double" | "blank";
  fixtures: { opponent: string; home: boolean; difficulty: number }[];
}

export interface FixtureGridData {
  gameweeks: number[];
  rows: { team_id: number; team: string; cells: FixtureCell[] }[];
}

export interface Transfer {
  out: Player;
  in: Player;
  points_diff: number;
}

export interface Plan {
  id: string;
  gameweek: number;
  horizon: number;
  transfers: Transfer[];
  bank_after: number;
  hit_cost: number;
  hits: number;
  free_transfers_used: number;
  free_transfers_next: number;
  captain: Player;
  vice_captain: Player;
  xi: Player[];
  bench: Player[];
  projected_points: number;
  keep_points: number;
  net_gain: number;
  chip: string | null;
  warnings: string[];
  chip_comparison?: { projected_points_without_chip: number; hit_cost_without_chip: number; projected_difference: number } | null;
  edited_by_owner?: boolean;
  has_manual_edits?: boolean;
  explanation_scope?: "current_plan" | "describes_agent_plan";
  lineup_limits?: { size: number; positions: Record<string, { minimum: number; maximum: number }> };
}

export interface Review {
  gameweek: number;
  deadline: string | null;
  // The Gameweek whose Deadline has passed and that is still being played (team locked).
  gameweek_in_play?: number | null;
  approval?: { allowed: boolean; reason: string | null };
  dry_run: boolean;
  transfers_write_verified: boolean;
  current_team: CurrentTeam;
  fixture_grid: FixtureGridData;
  plan: Plan;
  chips: ChipReport;
  swap_candidates: Player[];
}

export interface Checklist {
  fpl_url: string;
  steps: { n: number; text: string }[];
  apply?: { success: boolean; message: string };
}

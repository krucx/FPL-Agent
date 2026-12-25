import type { ChipReport } from "../chips/types";
import type { Insight } from "./ReplaceModal";

// Shapes returned by GET /api/review and the plan endpoints. Prices are tenths of a million.
export interface Player {
  id: number;
  name: string;
  position: "GK" | "DEF" | "MID" | "FWD";
  club: string;
  price: number;
  current_price?: number;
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
  // FPL differences an Approval or Apply found, until the Plan is approved.
  changes?: string[];
  has_manual_edits?: boolean;
  explanation_scope?: "current_plan" | "describes_agent_plan";
  lineup_limits?: { size: number; positions: Record<string, { minimum: number; maximum: number }> };
}

export interface Review {
  gameweek: number;
  deadline: string | null;
  prices_as_of?: string;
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
  // Per player id: projection, form, ownership and next fixtures for the replacement modal.
  replacement_insights: Record<string, Insight>;
}

export interface Checklist {
  fpl_url: string;
  steps: { n: number; text: string }[];
}

// Approval and Apply for the current Run's Plan (backend: fpl_agent.review.apply).
// approved: confirmed, nothing sent; before_write: a write may have reached FPL and only a
// read-back resolves it; incomplete: FPL still differs; verified: FPL matches the Plan.
export type ApplyPhase = "approved" | "before_write" | "incomplete" | "verified";
export interface ApplyPlayer { id: number; name: string }
export interface ApplyOutcome {
  status: "writing" | "matched" | "mismatch" | "unavailable";
  message: string;
  differences: string[];
  checked_at?: string;
  check_id?: string;
}
export interface ApplyState {
  plan_id: string;
  gameweek: number;
  phase: ApplyPhase;
  approved_at: string;
  chip: { name: string; label: string } | null;
  changes: {
    transfers: { out: ApplyPlayer & { price: number }; in: ApplyPlayer & { price: number } }[];
    xi: ApplyPlayer[];
    bench: ApplyPlayer[];
    captain: ApplyPlayer;
    vice_captain: ApplyPlayer;
    hit_cost: number;
    bank_after: number;
  };
  checklist: Checklist & { done: number[] };
  outcome: ApplyOutcome | null;
  dry_run: boolean;
  transfers_write_verified: boolean;
  // Whether the approved revision still stands; otherwise it needs a fresh Approval.
  valid: boolean;
  reasons: string[];
}

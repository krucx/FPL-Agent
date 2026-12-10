// Shapes of the workflow API (backend: fpl_agent.workflow).

export type BetKind = "lock" | "ban";

export interface ConvictionBet {
  player_id: number;
  kind: BetKind;
  until_gw: number | null;
}

export interface FormationBound {
  position: number;
  min: number;
  max: number;
}

export interface Preferences {
  strategy: string;
  presets: string[];
  conviction_bets: ConvictionBet[];
  formation: FormationBound[];
  hit_policy: { margin: number | null; max_hits: number | null };
  horizon: number;
}

export interface Preset {
  key: string;
  label: string;
  description: string;
  rules: Record<string, number>;
}

export interface Position {
  id: number;
  name: string;
  short: string;
  min_play: number;
  max_play: number;
}

export interface Options {
  gameweek: number | null;
  positions: Position[];
}

export interface PlayersIndex {
  gameweek: number | null;
  snapshot_time: string | null;
  players: import("../players/search").Player[];
}

export interface SolverRules {
  risk_aversion: number;
  hit_margin: number;
  max_hits: number;
  free_transfer_value: number;
  horizon: number;
  formation: Record<string, [number, number]>;
  locks: number[];
  bans: number[];
}

export interface Run {
  run_id: string;
  approved?: boolean;
  // The Approval and Apply state of this Run's Plan; null before Approval.
  apply_outcome?: { plan_id: string; phase: "approved" | "before_write" | "incomplete" | "verified"; status?: string } | null;
  status: "running" | "paused" | "done" | "failed";
  started_at: string;
  gameweek: number | null;
  plan: Record<string, unknown> | null;
  shortlist?: unknown[];
  rules: SolverRules | null;
  explanation: { summary: string; risks: string[]; source: "llm" | "deterministic" } | null;
  notices: string[];
  lessons_applied: string[];
  pre_run_team?: { player_ids: number[] } | null;
  failure: {
    stage: string;
    message: string;
    manual_fallback: { text: string; url: string };
  } | null;
  llm_calls: number;
  finished_at: string | null;
  elapsed_s: number | null;
  progress?: { stage: string; context: string; percent: number; state: "running" | "complete" | "failed" };
  // Where the Run stands in the Gameweek workflow (backend: fpl_agent.workflow.stages).
  stage?: WorkflowStage | null;
  stages?: Partial<Record<WorkflowStage, WorkflowStageStatus>>;
  sources?: DataSource[];
  strategy_override?: StrategyOverride | null;
  // Set when this Run showed the previous Gameweek's pending Retrospective.
  prior_retrospective_gameweek?: number | null;
}

export type WorkflowStage = "data" | "prior_retrospective" | "strategy" | "swipes" | "plan";
export type WorkflowStageStatus = "pending" | "running" | "waiting" | "done" | "bypassed" | "stale" | "failed";

export interface DataSource {
  id: string;
  label: string;
  required: boolean;
  status: "ok" | "warning" | "failed" | "disabled" | "pending";
  detail: string;
  fetched_at: string | null;
}

// A Gameweek-only Strategy; the saved default in Settings stays as it is.
export interface StrategyOverride {
  strategy: string;
  presets: string[];
  horizon: number;
}

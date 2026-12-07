import type { Run } from "../preferences/types";

// The stage map's one source of truth. A later ticket that adds a bypass (and its
// acknowledgement) changes `currentStage`, so the map and the stage content agree.
export type StageId = "data" | "strategy" | "swipes" | "plan" | "approval" | "apply" | "retrospective" | "runs";
export type StageState = "Done" | "Current" | "Upcoming" | "Saved" | "Pending" | "Empty";
export interface Stage { id: StageId; label: string; state: StageState }

const LABELS: Record<StageId, string> = { data: "Data", strategy: "Strategy", swipes: "Swipes", plan: "Plan", approval: "Approval", apply: "Apply", retrospective: "Retrospective", runs: "Runs" };
const CURRENT_WEEK: StageId[] = ["data", "strategy", "swipes", "plan", "approval", "apply", "retrospective"];

// The latest Run only counts for the Gameweek it was started for. A Run that has not
// read FPL yet has no Gameweek and counts for the current one.
export function runFor(run: Run | null, gameweek: number | null): Run | null {
  return run && (run.gameweek == null || gameweek == null || run.gameweek === gameweek) ? run : null;
}

export function currentStage(run: Run | null): StageId {
  if (!run || run.status === "failed") return "data";
  if (run.status === "paused") return "swipes";
  if (run.status === "running") return run.shortlist?.length ? "plan" : "data";
  return run.approved ? "apply" : "plan";
}

export function currentWeekStages(run: Run | null): Stage[] {
  const current = CURRENT_WEEK.indexOf(currentStage(run));
  return CURRENT_WEEK.map((id, index) => ({ id, label: LABELS[id], state: index < current ? "Done" : index === current ? "Current" : "Upcoming" }));
}

export function pastWeekStages(saved: { runs: boolean; plan: boolean; retrospective: boolean }): Stage[] {
  return [
    { id: "runs", label: LABELS.runs, state: saved.runs ? "Saved" : "Empty" },
    { id: "plan", label: LABELS.plan, state: saved.plan ? "Saved" : "Empty" },
    { id: "retrospective", label: LABELS.retrospective, state: saved.retrospective ? "Done" : "Pending" },
  ];
}

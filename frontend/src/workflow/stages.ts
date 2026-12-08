import type { Run, WorkflowStage } from "../preferences/types";

// The stage map's one source of truth. A Run reports its own stage and each stage's status
// (backend: fpl_agent.workflow.stages); the later stages follow Approval.
export type StageId = "data" | "prior_retrospective" | "strategy" | "swipes" | "plan" | "approval" | "apply" | "retrospective" | "runs";
export type StageState = "Done" | "Current" | "Upcoming" | "Saved" | "Pending" | "Empty" | "Bypassed" | "Stale" | "Failed" | "To review";
// A generated Retrospective is pending review until the owner selects Done.
export type RetroState = "review" | "done";
export interface Stage { id: StageId; label: string; state: StageState; current?: boolean }

export const LABELS: Record<StageId, string> = { data: "Data", prior_retrospective: "Prior Retrospective", strategy: "Strategy", swipes: "Swipes", plan: "Plan", approval: "Approval", apply: "Apply", retrospective: "Retrospective", runs: "Runs" };
const CURRENT_WEEK: StageId[] = ["data", "prior_retrospective", "strategy", "swipes", "plan", "approval", "apply", "retrospective"];
const RUN_STAGES: WorkflowStage[] = ["data", "prior_retrospective", "strategy", "swipes", "plan"];

// The latest Run only counts for the Gameweek it was started for. A Run that has not
// read FPL yet has no Gameweek and counts for the current one.
export function runFor(run: Run | null, gameweek: number | null): Run | null {
  return run && (run.gameweek == null || gameweek == null || run.gameweek === gameweek) ? run : null;
}

// Apply is complete only when FPL was read back and matches the approved Plan.
export function applied(run: Run | null): boolean {
  return Boolean(run?.approved && run.apply_outcome?.phase === "verified");
}

export function currentStage(run: Run | null): StageId {
  if (!run) return "data";
  if (run.approved) return applied(run) ? "retrospective" : "apply";
  if (run.status === "done") return "plan";
  if (run.stage) return run.stage;
  // A Run saved before stages were recorded.
  if (run.status === "failed") return "data";
  if (run.status === "paused") return "swipes";
  return run.shortlist?.length ? "plan" : "data";
}

export function currentWeekStages(run: Run | null, retrospective: RetroState | undefined, activeStage: StageId): Stage[] {
  // The prior Retrospective appears only for a Run that showed it.
  const ids = CURRENT_WEEK.filter((id) => id !== "prior_retrospective" || run?.stages?.prior_retrospective);
  const current = ids.indexOf(activeStage);
  return ids.map((id, index) => {
    const status = RUN_STAGES.includes(id as WorkflowStage) ? run?.stages?.[id as WorkflowStage] : undefined;
    const state: StageState = id === "retrospective" && retrospective ? retrospectiveState(retrospective)
      : status === "failed" ? "Failed"
      : status === "stale" ? "Stale"
      : index === current ? "Current"
      : index > current ? "Upcoming"
      : status === "bypassed" ? "Bypassed" : "Done";
    return { id, label: LABELS[id], state, current: index === current };
  });
}

function retrospectiveState(state: RetroState): StageState {
  return state === "done" ? "Done" : "To review";
}

export function pastWeekStages(saved: { runs: boolean; plan: boolean; retrospective?: RetroState }): Stage[] {
  return [
    { id: "runs", label: LABELS.runs, state: saved.runs ? "Saved" : "Empty" },
    { id: "plan", label: LABELS.plan, state: saved.plan ? "Saved" : "Empty" },
    { id: "retrospective", label: LABELS.retrospective, state: saved.retrospective ? retrospectiveState(saved.retrospective) : "Pending" },
  ];
}

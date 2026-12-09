import { expect, test } from "vitest";
import type { Run } from "../preferences/types";
import { currentStage, currentWeekStages, pastWeekStages } from "./stages";

const run = (patch: Partial<Run>): Run => ({
  run_id: "r14", status: "running", started_at: "2026-12-04T12:00:00Z", gameweek: 14, approved: false, plan: null,
  rules: null, explanation: null, notices: [], lessons_applied: [], failure: null, shortlist: [], swipes: [],
  llm_calls: 1, finished_at: null, elapsed_s: null, ...patch,
} as Run);

const states = (value: Run) => currentWeekStages(value, undefined, currentStage(value)).map((stage) => `${stage.label}: ${stage.state}`);

test("a finished stage hands over to the next one while that one is still running", () => {
  // The Run's saved stage can still name Swipes for a moment after the Swipes are done.
  const planning = run({ stage: "swipes", stages: { data: "done", strategy: "done", swipes: "done", plan: "running" } });

  expect(currentStage(planning)).toBe("plan");
  expect(states(planning)).toEqual([
    "Data: Done", "Strategy: Done", "Swipes: Done", "Plan: In progress", "Approval: Upcoming", "Apply: Upcoming", "Retrospective: Upcoming",
  ]);
});

test("a bypassed stage also hands over to the next one", () => {
  const value = run({ stage: "strategy", stages: { data: "done", strategy: "bypassed", swipes: "running", plan: "pending" } });
  expect(currentStage(value)).toBe("swipes");
  expect(states(value).slice(1, 3)).toEqual(["Strategy: Bypassed", "Swipes: In progress"]);
});

test("a stage waiting for the owner says so", () => {
  const value = run({ status: "paused", stage: "swipes", stages: { data: "done", strategy: "done", swipes: "waiting", plan: "pending" } });
  expect(states(value)[2]).toBe("Swipes: Waiting for you");
});

test("a generated Plan waits for the owner's review, and Approval and Apply follow it", () => {
  const done = run({ status: "done", stage: "plan", stages: { data: "done", strategy: "done", swipes: "done", plan: "done" } });
  expect(states(done)[3]).toBe("Plan: Waiting for you");
  const approved = run({ ...done, approved: true, apply_outcome: { plan_id: "p", phase: "approved" } } as Partial<Run>);
  expect(states(approved).slice(3, 6)).toEqual(["Plan: Done", "Approval: Done", "Apply: Waiting for you"]);
});

test("the connectors are filled up to the current stage", () => {
  const value = run({ stage: "plan", stages: { data: "done", strategy: "done", swipes: "done", plan: "running" } });
  expect(currentWeekStages(value, undefined, "plan").map((stage) => stage.reached)).toEqual([true, true, true, true, false, false, false]);
});

test("a past Gameweek's saved stages are reached and the missing ones are not", () => {
  expect(pastWeekStages({ runs: true, plan: true }).map((stage) => [stage.state, stage.reached])).toEqual([["Saved", true], ["Saved", true], ["Pending", false]]);
});

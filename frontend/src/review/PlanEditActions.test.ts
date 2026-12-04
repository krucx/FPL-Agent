import { expect, test } from "vitest";
import { captainDropDecision, lineupSwapDecision } from "./PlanEditActions";
import { review } from "./fixtures";

test("lineup drop checks use the Plan's position limits and explain illegal swaps", () => {
  const [goalkeeper] = review.plan.bench;
  const defender = review.plan.xi.find((player) => player.position === "DEF")!;
  const illegal = lineupSwapDecision(review.plan, defender, goalkeeper!);
  expect(illegal).toEqual({ legal: false, reason: expect.stringContaining("GK players in the XI must be between 1 and 1") });
  expect(lineupSwapDecision(review.plan, defender, review.plan.bench[1]!)).toEqual({ legal: true });
});

test("captain and vice-captain drops cannot select the other role holder", () => {
  const captain = captainDropDecision(review.plan, "vice_captain", review.plan.captain);
  const vice = captainDropDecision(review.plan, "captain", review.plan.vice_captain);
  expect(captain).toEqual({ legal: false, reason: "A player cannot be both captain and vice-captain." });
  expect(vice).toEqual({ legal: false, reason: "A player cannot be both captain and vice-captain." });
});

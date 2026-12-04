import { render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { review } from "./fixtures";
import { getTeamChanges, TeamComparison } from "./TeamComparison";

test("marks a sold player, a new player, and changed captaincy with text labels", () => {
  const changes = getTeamChanges(review.current_team, review.plan);
  expect(changes.get(3)).toContain("Out");
  expect(changes.get(9)).toContain("In");
  expect(changes.get(3)).toContain("Vice-captain changed");
  expect(changes.get(9)).toContain("Vice-captain changed");
});

test("labels incoming starters and players promoted from the bench", () => {
  const changes = getTeamChanges(review.current_team, review.plan);
  expect(changes.get(9)).toContain("In");
  const incomingRender = render(<TeamComparison current={review.current_team} proposed={review.plan} players={[]} />);
  expect(within(screen.getByRole("region", { name: "Proposed team" })).getByText("In")).toBeTruthy();
  incomingRender.unmount();
  const promotedPlan = {
    ...review.plan,
    xi: [...review.plan.xi.filter((player) => player.id !== 2), review.current_team.bench[1]],
  };
  expect(getTeamChanges(review.current_team, promotedPlan).get(6)).toContain("From bench");
  render(<TeamComparison current={review.current_team} proposed={promotedPlan} players={[]} />);
  expect(within(screen.getByRole("region", { name: "Proposed team" })).getByText("From bench")).toBeTruthy();
});

test("marks changed bench slots in the single merged bench strip", () => {
  const proposed = { ...review.plan, bench: [review.plan.bench[1], review.plan.bench[0]] };
  render(<TeamComparison current={review.current_team} proposed={proposed} players={[]} />);
  const bench = screen.getByRole("group", { name: "Bench comparison" });
  expect(within(bench).getByText("Current")).toBeTruthy();
  expect(within(bench).getByText("Proposed")).toBeTruthy();
  expect(within(bench).getAllByText("Changed")).toHaveLength(4);
  expect(screen.getAllByRole("region", { name: /team/ })).toHaveLength(2);
});

test("explains when there are no transfers", () => {
  render(<TeamComparison current={review.current_team} proposed={{ ...review.plan, transfers: [], xi: review.current_team.xi, bench: review.current_team.bench, captain: review.current_team.xi[3], vice_captain: review.current_team.xi[2] }} players={[]} />);
  expect(screen.getByText("No transfers proposed; the teams are identical.")).toBeTruthy();
});

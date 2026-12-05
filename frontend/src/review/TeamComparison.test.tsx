import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { review } from "./fixtures";
import { getTeamChanges, TeamComparison } from "./TeamComparison";

test("marks squad changes and leaves role changes to the moved C and V badges", () => {
  const changes = getTeamChanges(review.current_team, review.plan);
  expect(changes.get(3)).toContain("Out");
  expect(changes.get(9)).toContain("In");
  expect(changes.get(3)).not.toContain("Vice-captain changed");
  expect(changes.get(9)).not.toContain("Vice-captain changed");
});

test("renders distinct semantic colors for In, Out, Captain and Vice-captain labels", () => {
  render(<TeamComparison current={review.current_team} proposed={review.plan} players={[]} />);
  const comparison = screen.getByRole("region", { name: "Team comparison" });
  const legend = within(comparison).getByRole("list", { name: "Team change legend" });
  const inLabel = legend.querySelector(".change-label.label-in")!;
  const outLabel = legend.querySelector(".change-label.label-out")!;
  const current = screen.getByRole("region", { name: "Current team" });
  const proposed = screen.getByRole("region", { name: "Proposed team" });
  const cardOut = within(current).getByTestId("player-3").querySelector(".change-marker")!;
  const cardIn = within(proposed).getByTestId("player-9").querySelector(".change-marker")!;
  const captainBadge = within(proposed).getByTitle("Captain");
  const viceBadge = within(proposed).getByTitle("Vice-captain");
  const colorClasses = [inLabel, outLabel, cardIn, cardOut, captainBadge, viceBadge].map((node) => [...node.classList].find((name) => name.startsWith("label-")));
  expect(colorClasses).toEqual(["label-in", "label-out", "label-in", "label-out", "label-captain", "label-vice"]);
  expect(new Set(colorClasses).size).toBe(4);
  expect(legend.querySelector('[aria-label="In"]')?.textContent).toBe("→");
  expect(legend.querySelector('[aria-label="Out"]')?.textContent).toBe("←");
  expect(legend.querySelector('[aria-label="From bench"]')?.textContent).toBe("↑");
  expect(legend.querySelector(".legend-role-label.label-captain")?.textContent).toBe("C");
  expect(legend.querySelector(".legend-role-label.label-vice")?.textContent).toBe("V");
  expect(within(comparison).queryByText("Captain / Vice")).toBeNull();
  expect(within(comparison).queryByText(/Captain changed|Vice-captain changed/)).toBeNull();
});

test("labels incoming starters and players promoted from the bench", () => {
  const changes = getTeamChanges(review.current_team, review.plan);
  expect(changes.get(9)).toContain("In");
  const incomingRender = render(<TeamComparison current={review.current_team} proposed={review.plan} players={[]} />);
  expect(within(screen.getByRole("region", { name: "Proposed team" })).getByRole("img", { name: "In" })).toBeTruthy();
  incomingRender.unmount();
  const promotedPlan = {
    ...review.plan,
    xi: [...review.plan.xi.filter((player) => player.id !== 2), review.current_team.bench[1]],
    bench: review.plan.bench.filter((player) => player.id !== review.current_team.bench[1]?.id),
  };
  expect(getTeamChanges(review.current_team, promotedPlan).get(6)).toContain("From bench");
  render(<TeamComparison current={review.current_team} proposed={promotedPlan} players={[]} />);
  expect(within(screen.getByRole("region", { name: "Proposed team" })).getByTestId("player-6").querySelector(".change-marker")?.textContent).toBe("↑");
});

test("keeps a warning icon and captain badge in separate corners without extra card text", () => {
  const doubtfulHaaland = { ...review.current_team.xi[3]!, status: "d", chance: 75, news: "Knock" };
  const current = { ...review.current_team, xi: review.current_team.xi.map((p) => p.id === 4 ? doubtfulHaaland : p) };
  const proposed = { ...review.plan, xi: review.plan.xi.map((p) => p.id === 4 ? doubtfulHaaland : p), captain: doubtfulHaaland };
  render(<TeamComparison current={current} proposed={proposed} players={[]} />);
  const proposedCard = within(screen.getByRole("region", { name: "Proposed team" })).getByTestId("player-4");
  expect(within(proposedCard).getByTitle("Captain")).toBeTruthy();
  expect(within(proposedCard).getByRole("img", { name: "Doubtful, 75% chance of playing" })).toBeTruthy();
  expect(proposedCard.querySelector(".flag")).toBeNull();
  expect(proposedCard.querySelector(".role-label")?.textContent).toBe("C");
});

test("shows current and proposed benches beneath each pitch", () => {
  const proposed = { ...review.plan, bench: [review.plan.bench[1], review.plan.bench[0]] };
  render(<TeamComparison current={review.current_team} proposed={proposed} players={[]} />);
  expect(within(screen.getByRole("region", { name: "Current team" })).getAllByText(/Flekken/)[0]).toBeTruthy();
  expect(within(screen.getByRole("region", { name: "Proposed team" })).getAllByText(/Bench Def/)[0]).toBeTruthy();
  expect(screen.getAllByRole("region", { name: /team/ })).toHaveLength(2);
});

test("explains when there are no transfers", () => {
  render(<TeamComparison current={review.current_team} proposed={{ ...review.plan, transfers: [], xi: review.current_team.xi, bench: review.current_team.bench, captain: review.current_team.xi[3], vice_captain: review.current_team.xi[2] }} players={[]} />);
  expect(screen.getByText("No transfers proposed; the teams are identical.")).toBeTruthy();
});


test("phone comparison starts on Proposed and switches to Current on demand", () => {
  window.sessionStorage.clear();
  render(<TeamComparison current={review.current_team} proposed={review.plan} players={[]} />);
  expect(screen.getByRole("group", { name: "Team view" }).querySelector('[aria-pressed="true"]')?.textContent).toBe("Proposed");
  expect(within(screen.getByRole("region", { name: "Proposed team" })).getByRole("img", { name: "In" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Current" }));
  expect(screen.getByRole("group", { name: "Team view" }).querySelector('[aria-pressed="true"]')?.textContent).toBe("Current");
  expect(within(screen.getByRole("region", { name: "Current team" })).getByRole("img", { name: "Out" })).toBeTruthy();
  expect(window.sessionStorage.getItem("fpl-team-view")).toBe("current");
});

test("restores the phone team view for this session", () => {
  window.sessionStorage.setItem("fpl-team-view", "current");
  render(<TeamComparison current={review.current_team} proposed={review.plan} players={[]} />);
  expect(screen.getByRole("group", { name: "Team view" }).querySelector('[aria-pressed="true"]')?.textContent).toBe("Current");
});

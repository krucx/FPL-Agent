import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { BaselineComparison, type BaselineDoc } from "./BaselineComparison";

afterEach(cleanup);

const replay: BaselineDoc = {
  available: true,
  plan: { net_points: 32, source: "replay", hit_cost: 4, chip: "Bench Boost" },
  baseline: { net_points: 28, source: "replay", hit_cost: 0, chip: "Bench Boost" },
  delta: 4,
  result: "win",
  chip_effect: { label: "Bench Boost bench points", points: 8 },
  fallbacks: ["Rice replaces Mbeumo as captain."],
};

test("shows both net totals, the signed difference and that the Plan is a replay", () => {
  render(<BaselineComparison comparison={replay} />);
  const totals = screen.getByRole("group", { name: "Net points against the no-transfer baseline" });
  expect(within(totals).getByText("Plan (replay)")).toBeTruthy();
  expect(within(totals).getByText("32")).toBeTruthy();
  expect(within(totals).getByText("28")).toBeTruthy();
  expect(within(totals).getByText("+4")).toBeTruthy();
  expect(within(totals).getByText(/Gained/)).toBeTruthy();
  expect(screen.getByText(/Scored on final results; not your FPL result/)).toBeTruthy();
  expect(screen.getByText(/4-point hit · Bench Boost/)).toBeTruthy();
});

test("reports the chip effect as part of the difference and lists the fallbacks", () => {
  render(<BaselineComparison comparison={replay} />);
  expect(screen.getByText("Bench Boost bench points: 8, already part of the difference.")).toBeTruthy();
  expect(screen.getByText("Rice replaces Mbeumo as captain.")).toBeTruthy();
});

test("labels a played Plan with the FPL result and a loss with its sign", () => {
  render(<BaselineComparison comparison={{ ...replay, plan: { ...replay.plan, source: "fpl", net_points: 20 }, delta: -8, result: "loss", chip_effect: null, fallbacks: [] }} />);
  expect(screen.getByText("Plan (FPL result)")).toBeTruthy();
  expect(screen.getByText("−8")).toBeTruthy();
  expect(screen.getByText(/Lost/)).toBeTruthy();
  expect(screen.queryByText(/replaces/)).toBeNull();
});

test("says why the comparison is unavailable", () => {
  render(<BaselineComparison comparison={{ available: false, reason: "The pre-Run squad and transfer state were not saved." }} />);
  expect(screen.getByText("Comparison unavailable: The pre-Run squad and transfer state were not saved.")).toBeTruthy();
});

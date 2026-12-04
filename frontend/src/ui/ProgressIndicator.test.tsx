import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { ProgressIndicator } from "./ProgressIndicator";

test("announces the current stage and exposes the weighted percentage", () => {
  render(<ProgressIndicator progress={{ stage: "project", context: "Projecting points.", percent: 40, state: "running" }} />);
  expect(screen.getByText("project")).toBeTruthy();
  expect(screen.getByText("Projecting points.").getAttribute("aria-live")).toBe("polite");
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("40");
});

test("shows a terminal failure and clamps invalid percentages", () => {
  render(<ProgressIndicator progress={{ stage: "fetch data", context: "Retry the fetch.", percent: 120, state: "failed" }} />);
  expect(screen.getByText("100%")).toBeTruthy();
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("100");
  expect(screen.getByRole("region", { name: "Work progress" }).className).toContain("is-failed");
});

test("shows the completed percentage after the job ends", () => {
  render(<ProgressIndicator progress={{ stage: "grounding check", context: "All claims checked.", percent: 100, state: "complete" }} />);
  expect(screen.getByText("100%")).toBeTruthy();
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("100");
});

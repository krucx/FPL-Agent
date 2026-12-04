import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { ProgressIndicator } from "./ProgressIndicator";

test("shows a friendly stage name and description with the weighted percentage", () => {
  render(<ProgressIndicator progress={{ stage: "project", context: "Projecting points.", percent: 40, state: "running" }} />);
  expect(screen.getByText("Projecting points", { selector: "strong" })).toBeTruthy();
  expect(screen.queryByText("project", { exact: true })).toBeNull();
  expect(screen.getByRole("region", { name: "Work progress" }).querySelector("p")?.getAttribute("aria-live")).toBe("polite");
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("40");
});

test.each([
  ["fetch data", "Fetching data"],
  ["project", "Projecting points"],
  ["optimise", "Optimising"],
  ["chips", "Checking chips"],
  ["explain", "Explaining"],
  ["grounding check", "Checking grounding"],
  ["fetch results", "Fetching results"],
  ["compare", "Comparing results"],
  ["save lessons", "Saving lessons"],
  ["image warm-up", "Preparing player images"],
])("never renders the raw stage key %s", (stage, friendlyName) => {
  const { container } = render(<ProgressIndicator progress={{ stage, context: "Stage details stay visible.", percent: 20, state: "running" }} />);
  expect(screen.getByText(friendlyName, { selector: "strong" })).toBeTruthy();
  expect(screen.queryByText(stage, { exact: true })).toBeNull();
  expect(container.querySelector("p")?.textContent).toContain("Stage details stay visible.");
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

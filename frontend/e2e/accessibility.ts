import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

/** Shared WCAG 2.2 AA scan for all UI-overhaul Playwright specs. */
export async function expectNoSeriousA11yIssues(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  const serious = results.violations.filter((violation) => violation.impact === "serious" || violation.impact === "critical");
  if (serious.length) throw new Error(serious.map((item) => `${item.id}: ${item.help}\n${item.nodes.map((node) => `${node.target.join(", ")}\n${node.failureSummary ?? ""}`).join("\n")}`).join("\n\n"));
}

# FPL-Agent UI/UX audit — round 3

- **Date:** 2026-12-05
- **Scope:** report only. No application code changed.
- **Basis:** UI overhaul v0.1, polish v0.1 and v0.2, polish v0.3 decisions, glossary (including **Chip schedule**), AGENTS.md, and owner feedback in issue #85.

## Summary

Two decision-level defects should be addressed first: chip information is detached from the Plan and the Approval summary exposes an internal chip key; Formation controls clip off-screen at a 768 px viewport. Other worthwhile slices cover conflicting theme controls, mobile Plan length, pitch-card screen-reader semantics, and recovery from transient errors.

The fixture-backed app was reviewed in light and dark themes at 1280, 768 and 390 px. The review covered This Gameweek (first-run state, Shortlist, editable Plan, fixture section, chip advice, approval review), all Settings sections, History, Retrospective, the Run page and the component reference. A fixture Run was completed; the Approval screen was opened but not confirmed. No live FPL account or write was used.

## Ranked defects against existing decisions

### F1 — P1 · Medium · Chip decision is detached from the Plan

- **Screen:** This Gameweek — Plan, Chip advice, and Approval.
- **What is wrong:** The Plan summary contains transfers, captaincy and statistics but no chip verdict. Chip advice is a separate, collapsed section; when opened it shows large tiles with status and window text. The Approval summary renders the chip as `bboost` instead of “Bench Boost.” The chip’s own confirmation checkbox is correctly separate, but the owner has to reconcile disconnected labels and sections to understand the decision.
- **Why it matters:** This conflicts with v0.3 C2/C4 and v0.2 B9/B10: the chip belongs to the Plan, its current-week verdict is one line there, and the status strip remains compact with its schedule and reason in a popover. The raw key is not owner-facing language.
- **Proposed fix:** After issue #84 supplies the grounded schedule/verdict, add the current-week verdict to the Plan and summary, keep the existing separate chip confirmation, render the status display as a compact icon strip with words for assistive technology, and show scheduled Gameweek/reason in each icon’s popover. Use the friendly chip name in Approval.
- **Size:** Medium.
- **Priority:** P1.

### F2 — P1 · Small · Formation steppers clip at 768 px

- **Screen:** Settings → Formation.
- **What is wrong:** At a 768 px viewport the document is 820 px wide in both themes. The Maximum controls in the Defender and Forward fieldsets extend beyond the viewport; the rightmost increment buttons and values are clipped. At 1280 and 390 px, the page has no horizontal document overflow.
- **Why it matters:** A common tablet-width layout hides controls needed to edit formation limits, contrary to the responsive and no-clipping expectations.
- **Proposed fix:** At the tablet breakpoint, stack the position fieldsets or let them shrink to the available content width; keep each label and stepper together and verify all controls remain visible at 768 px.
- **Size:** Small.
- **Priority:** P1.

## Ranked new ideas

### I1 — P2 · Small · Make the theme controls share one setting

- **Screen:** Header theme selector and Settings → Appearance and connection.
- **What is wrong:** The header selector stores its choice in local storage. Opening Appearance loads the backend setting and overwrites that choice. For example, selecting Light in the header and navigating to Appearance resets the selector and page to System when the saved setting is System.
- **Why it matters:** The two visible controls appear to change the same preference but produce different persistence behavior, so the theme can change unexpectedly during navigation.
- **Proposed fix:** Use one shared persisted theme value for both controls, or label the header control as a temporary preview and avoid resetting it when Appearance loads.
- **Size:** Small.
- **Priority:** P2.

### I2 — P2 · Medium · Reduce duplicated pitch height on phones

- **Screen:** This Gameweek → Plan at 390 px.
- **What is wrong:** Current and Proposed each render a full pitch and bench in a single vertical column. The complete This Gameweek page is about 3,300 CSS px tall in the fixture run, putting the summary, chips and approval action several screens below the editable pitch.
- **Why it matters:** The stacked comparison adds repeated content and makes the main action harder to reach on a phone, matching the owner’s feedback about clutter and small screens.
- **Proposed fix:** On narrow screens, collapse Current by default or offer a Current/Proposed switch while keeping Proposed directly editable. Keep the comparison available on demand.
- **Size:** Medium.
- **Priority:** P2.

### I3 — P2 · Medium · Expose pitch cards as actionable controls

- **Screen:** This Gameweek → Proposed pitch and bench.
- **What is wrong:** Keyboard use works (focus a player, Space to pick up, an arrow key to choose a target, Space to drop), but the accessibility tree exposes each interactive card as a `listitem` with no explicit control role or action name. Axe does not report this semantic gap.
- **Why it matters:** A screen-reader user may hear the player’s data as a list item without being told that it can be picked up and moved.
- **Proposed fix:** Give player cards an actionable semantic role and an accessible name/description that states the available keyboard action. Preserve the separate captain and vice-captain controls and avoid nesting interactive controls invalidly.
- **Size:** Medium.
- **Priority:** P2.

### I4 — P2 · Small · Add retry actions to transient read errors

- **Screen:** History, Retrospective, and Settings error states.
- **What is wrong:** Synthetic 503 responses produce an alert on each screen, but only the This Gameweek review error offers an inline Retry action. History, Retrospective and Settings require a full page refresh or navigation away and back.
- **Why it matters:** A transient service failure turns a useful screen into a dead end and makes the recovery behavior inconsistent.
- **Proposed fix:** Add a Retry button that calls the existing load function and retains the visible error until the request succeeds.
- **Size:** Small.
- **Priority:** P2.

### I5 — P2 · Small · Clarify first-run status

- **Screen:** This Gameweek before any Run.
- **What is wrong:** The fixture’s initial state says “Plan ready” and presents an editable Plan and Approve action, while the Run panel says “No run yet. Save your preferences, then run.”
- **Why it matters:** The owner cannot tell whether the visible Plan is a preview, a valid recommendation, or something that should wait for a Run.
- **Proposed fix:** State whether the open Plan is provisional or run-produced, and make the status and approval affordance agree with that state.
- **Size:** Small.
- **Priority:** P2.

## Proposed ticket grouping

These are vertical slices for Product Owner review; no new tickets are implied until accepted.

1. **Chip surface in the Plan:** compact status strip, inline current-week verdict, scheduled Gameweek/reason popovers, and friendly Approval label. **Blocked by #84** for the schedule/verdict payload.
2. **Responsive layout:** fix Formation at 768 px, then reduce duplicated pitch height on phones. Independent of the chip engine.
3. **Theme preference:** unify the header and Settings theme source of truth. Independent.
4. **Accessible and recoverable controls:** give pitch cards actionable semantics and add retry actions to History, Retrospective and Settings. Independent.
5. **First-run state:** align Plan readiness, Run messaging and Approval availability. Independent.

## Audit checks and limits

- Axe scanned 13 routes at 1280, 768 and 390 px in both themes (78 states), using WCAG 2.2 AA tags. It reported **zero violations**, including no serious or critical violations.
- Page-level overflow checks found only the Formation issue above (light and dark at 768 px). The other routes had no page-level horizontal overflow at the tested widths.
- Keyboard interaction on the proposed pitch was exercised with Space, ArrowRight and Space. Browser accessibility-tree inspection found the list-item semantics described in I3. This was not a VoiceOver session.
- Empty states reviewed included first-run, no run history, no finished Gameweeks and no Lessons. Synthetic 503 responses were used to inspect read-error recovery.
- The fixture Run completed in 0 seconds, so this pass did not measure representative real-world waiting time. Return-to-Plan timing and progress bars are already covered by parallel issues #81 and #82; photo loading by #83; chip scheduling logic by #84. Those ticketed areas are not repeated as audit suggestions.
- No spec question needed resolution. For chip presentation, the audit treats v0.2 B9/B10 and v0.3 C2/C4 as binding; issue #84 supplies the engine data but does not replace the UI decisions.

## Screenshots

The full screenshot set is in [`docs/screenshots/ui/round3-audit`](../screenshots/ui/round3-audit/). Files use `<screen>-<theme>-<width>.png`; the set includes first-run, Gameweek, Shortlist, History, Retrospective, Settings, Chip advice, Approval, and the 768 px Formation evidence.

![First-run This Gameweek at 390 px, light theme](../screenshots/ui/round3-audit/gameweek-first-run-light-390.png)

![Chip advice at 390 px, light theme](../screenshots/ui/round3-audit/chips-light-390.png)

![Approval at 390 px, light theme](../screenshots/ui/round3-audit/approve-light-390.png)

![Formation controls at 768 px, dark theme](../screenshots/ui/round3-audit/settings-formation-dark-768.png)

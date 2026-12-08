# FPL-Agent: Gameweek workflow consolidation v0.1

- **Date:** 2026-12-07
- **Status:** Owner-approved design, pending implementation through the issues below.
- **Applies after:** round 4 decisions, UI overhaul, and UI polish decisions
- **Authority:** This document wins over earlier descriptions where they conflict on navigation, Gameweek workflow order, app lifecycle, Approval and Apply, Retrospectives, progress, evaluation results, or the no-transfer comparison. Existing Tailwind/shadcn, theme, accessibility, team editing, projection, data-source, and prompt-version decisions continue unless this document changes them.

## Purpose

Replace the separate planning, swipe, history, and retrospective journeys with one understandable Gameweek workflow. Keep Preferences and app configuration in Settings. The workflow must show the owner what is happening, preserve one recoverable Run, and require a deliberate second action before any FPL write.

## Main areas and Gameweek history

The app has two main areas:

1. **Workflow**: the current Gameweek's planning, Approval, Apply, and Retrospective stages.
2. **Settings**: existing Preferences and app settings.

A Gameweek selector inside Workflow exposes earlier Gameweeks and their Plans, Runs, and Retrospectives. A past Plan and its FPL actions are read-only. A Retrospective that is still pending remains runnable.

The Workflow shows one stage at a time with a persistent, clickable linear stage map. The current stage is highlighted; earlier stages are grey; forthcoming stages use the theme's neutral white surface. Conditional stages that do not apply may be implied. Acknowledgement is required before moving past unfinished optional work. Users can revisit completed stages.

## Gameweek sequence

The ordinary path is:

**Data → pending Retrospective, when needed → Strategy → Swipes → Plan → Approval → Apply → Retrospective after final results**

- **Data** fetches the current FPL sources and the owner's team. FPL sign-in is the first required source: a read-only team read confirms it before anything else is fetched. If the token is missing, expired or rejected, the Run **pauses at Data** ("FPL sign-in needed") with the steps to run `make fpl-login` and press **Continue**. Continue checks the sign-in again and Data runs only once it is accepted; the Run never resumes by itself, and no saved team stands in. The screen reports source freshness and status. Retry other unavailable required sources. If they remain unavailable after retries, block Plan generation: when FPL cannot be read or is limiting requests the Run pauses at Data until **Continue**. Data reads FPL once per Run and later stages and revisits reuse it; FPL is read live again just before Approval and Apply, and differences are shown and the Plan rechecked (#178). Optional-source failures produce a warning.
- **Pending Retrospective** appears between Data and Strategy when a prior Gameweek has final results but its Retrospective has not been completed. If already completed, its Lessons are included without another stage. If results are still provisional, leave the Retrospective pending and proceed without its Lessons. If the review stage is shown, the owner can select **Continue without Retrospective** and acknowledge the bypass; it stays pending and can be completed later. A Retrospective is still required after a finished Gameweek when the owner or agent made choices, even if the Plan was never approved.
- **Strategy** reviews the saved defaults and allows a Gameweek-only override. It never silently changes the Settings default.
- **Swipes** lets the owner review transfer-target cards and optional bench-start decisions. Owned players never appear as transfer targets. Preserve the existing gestures for each card type. When Swipes are bypassed, the Plan proceeds with the agent's shortlist.
- **Plan** is generated after Swipes or an acknowledged Continue. It includes the team, transfers, chip choice, hit cost, explanation, and side-by-side editable comparison already supported by the app.
- **Approval** confirms the Plan only. Chip confirmation stays here. Declining a proposed Chip returns to Plan, removes the Chip and recalculates a consistent no-Chip Plan.
- **Apply** is separate and requires a second explicit confirmation after showing the exact FPL changes. Auto-apply is removed.
- **Post-results Retrospective** becomes eligible when FPL finalizes the Gameweek. The app generates it, marks it in Workflow, and notifies the owner while Compose is running. The owner reviews it and explicitly selects Done; opening it alone does not count as review. Generated Lessons are shown but do not need individual approval. The existing Lessons setting controls whether they affect later Plans.

Retrospective, Strategy review, and Swipes are the only bypassable stages, and each bypass requires acknowledgement when there is work to do. Data gathering and Plan generation cannot be bypassed. If an earlier input changes, dependent later stages become stale and must be refreshed. A change after Approval requires new Approval and Apply. A new Plan never silently changes an already-applied FPL team.

Scheduled Runs and **Start now** both begin with Data. They pause for a pending Retrospective and Strategy before Swipes, then generate the Plan after Swipes or Continue.

## Apply safety and recovery

Approval and Apply are separate actions:

- Approval records confirmation of the displayed Plan and the selected Chip.
- Apply shows the exact changes and asks for an explicit second confirmation.
- The automatic-apply setting is removed.
- The manual path keeps a persistent checklist and reads the FPL team back after changes.
- If Compose stops during Apply, reopening first reads the FPL team and compares it with the approved Plan. It never repeats a possibly completed write blindly.
- If read-back differs, Apply remains incomplete, shows the exact difference, and requires a fresh explicit confirmation before a corrective write.

## Runtime lifecycle

Compose being up means the app is running. Compose is the only supported app runtime; the owner starts and stops the Docker stack manually. There is no native LaunchAgent, host notification helper, background worker, schedule wakeup, or notification process while Compose is down. Notifications are in-app only.

When Compose starts, the saved workflow resumes from its checkpoint. A Run missed while Compose was down is presented as **Start now**, not auto-started. A pending Retrospective whose results became final while Compose was down is generated after Compose starts and appears in the in-app notification area.

## Progress and checkpoint

Only one Gameweek workflow is active at a time. Persist one durable global checkpoint as the current source of truth, replacing it at meaningful resume boundaries rather than after every small graph node. Keep the checkpoint after success or failure until the next Run starts; the next Run replaces it. Keep the Run summary/history independently so earlier Plans and outcomes remain viewable.

Long work shows its current stage, completed tasks, and a progress bar. When duration can be estimated, the bar interpolates between checkpoint updates using the estimate; the estimate is approximate and no ETA is shown. Reserve 100% for successful completion. If duration cannot be estimated reliably, show activity and completed tasks without a guessed percentage. Users can navigate to other stages while work continues and see its status and progress there. A retry is labelled and progress may decrease when work must be repeated.

## Retrospective point comparison

The Retrospective compares the Plan's net points against a reproducible no-transfer baseline. An unplayed Plan is labelled as a replay scored from final results and is shown separately from the actual FPL result:

- The baseline keeps the pre-Run squad and makes no transfers.
- It reuses the Plan's captain and bench choices where valid and carries over a Chip that does not replace the squad. Explain any fallback for players outside the baseline squad. Show the comparison as unavailable when the saved inputs cannot support a legal, reproducible baseline.
- A Wildcard or Free Hit Plan is compared to the pre-Run squad with no Chip; the Chip effect is reported separately.
- Actual FPL scoring is used, including transfer-hit costs, substitutions, and chip rules.
- Report absolute net points gained or lost, optionally with a win/tie/loss marker. Do not make a percentage ratio the primary result.
- Show direct Chip effects where separable: Bench Boost bench points, Triple Captain's extra captain points, Wildcard hit savings, and Free Hit points versus the hold-team baseline.

This is an observed comparison, not a claim that a single Gameweek proves causal improvement.

## Evaluation workflow

Phoenix is a maintainer-only, local evaluation UI, outside the two-page FPL app navigation. It runs in an opt-in Docker Compose evaluation profile so the normal four-service app stack stays lean.

- Developers continue to launch evaluations through the existing CLI.
- CI continues to run deterministic evaluations without an LLM judge.
- Local LLM-judged runs send the dataset, selected prompt version, judgments, scores, and comparison results to Phoenix. Phoenix is the local source of truth for evaluation results and replaces saved JSON result files.
- Prompt configurations remain immutable, versioned files in the repository. Phoenix is used to inspect and compare runs, not as the prompt source of truth.
- Keep experiment history until a maintainer manually prunes it; document the cleanup path.
- Operational Tempo traces and Prometheus metrics remain free of prompt/response text and player data. Evaluation records are kept in Phoenix's local evaluation store, separate from operational telemetry.

## Interface and accessibility

Keep the existing Tailwind/shadcn foundation, theme tokens, and light/dark behavior. The Workflow must be tidy and responsive with no overlapping controls or content. It works at 390 px and desktop widths, with keyboard access, WCAG 2.2 AA contrast, and the existing accessibility expectations.

Compact stage icons supplement text on small screens; they do not replace visible stage names. Every icon has an accessible text label. Use an appropriate icon, or a simple custom icon where the existing icon set has no suitable one. Upcoming-stage surfaces remain theme-aware; color is never the only state cue.

## Implementation tickets

GitHub Issues holds the acceptance criteria and direct blocking relationships.

| Issue | Ticket | Blocked by |
|---|---|---|
| [#148](https://github.com/krucx/FPL-Agent/issues/148) | Build the Workflow and Settings experience | None |
| [#149](https://github.com/krucx/FPL-Agent/issues/149) | Keep one active Run and one durable checkpoint | None |
| [#150](https://github.com/krucx/FPL-Agent/issues/150) | Make Compose the only runtime | #149 |
| [#151](https://github.com/krucx/FPL-Agent/issues/151) | Show workflow notifications in the app | #150, #154 |
| [#152](https://github.com/krucx/FPL-Agent/issues/152) | Run Data, Strategy, Swipes, and Plan in the Gameweek Workflow | #148, #149 |
| [#153](https://github.com/krucx/FPL-Agent/issues/153) | Confirm the Plan and safely Apply it to FPL | #152 |
| [#154](https://github.com/krucx/FPL-Agent/issues/154) | Generate and review one Retrospective per finished Gameweek | #152 |
| [#155](https://github.com/krucx/FPL-Agent/issues/155) | Store and compare local evaluations in Phoenix | None |
| [#156](https://github.com/krucx/FPL-Agent/issues/156) | Show progress while navigating the Gameweek Workflow | #148, #149 |
| [#157](https://github.com/krucx/FPL-Agent/issues/157) | Bring a pending Retrospective into next-Gameweek planning | #154 |
| [#158](https://github.com/krucx/FPL-Agent/issues/158) | Compare Gameweek net points with the no-transfer baseline | #154 |

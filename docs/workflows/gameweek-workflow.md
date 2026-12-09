# Gameweek Workflow

This walkthrough describes the approved Gameweek Workflow design. Data, Strategy, Swipes and Plan are implemented (see [Recommendation](recommendation.md)), as are Approval, [Apply](apply.md), the [Retrospective](retrospective-lessons.md) with its pending-Retrospective step before Strategy, the no-transfer comparison, and the in-app notifications. The [consolidation requirements](../requirement-spec/gameweek-workflow-v0.1.md) link to the delivery issues. The [walkthrough index](README.md) links to the existing flow.

## 1. Information sources

A Run starts from current FPL data, the owner's FPL team and prices, saved Preferences, per-Gameweek Strategy overrides, existing Swipes, and enabled Lessons. The Data stage reports source freshness/status and distinguishes required failures from optional-source warnings. A pending Retrospective from an earlier Gameweek is inserted before Strategy so its Lessons can inform this Plan.

A post-results Retrospective uses final FPL points, the saved Plan, owner and agent choices, the pre-Run squad, Swipes, edits, and existing Lessons. It cannot use provisional Gameweek results.

## 2. Strategy and stages

The usual path is Data → pending Retrospective when applicable → Strategy → Swipes → Plan → Approval → Apply. After final FPL results, the same Gameweek receives its Retrospective. The owner can bypass only a pending Retrospective, Strategy review, or Swipes, with acknowledgement when there is work. Data and Plan generation are required. Earlier completed stages remain revisitable; editing an input marks dependent later stages stale.

The stage map is a clickable flow diagram: the stages are nodes joined by arrows in order, running across on wide screens and down on phones, with the arrows filled up to the current stage. Each node says in text whether it is Done, In progress, Waiting for you, Upcoming or Failed (or Stale, Bypassed, To review). A finished stage hands over at once: when the Swipes are done the Plan is current, shown In progress, while it is being generated. The map follows the Run live, and the page shows the current stage unless the owner has opened another one. Past stages are grey and future stages use a neutral surface; icons supplement the visible names. A long-running stage continues while the owner navigates elsewhere as long as Compose remains up.

```mermaid
flowchart TD
  Start["Start now or scheduled Run"] --> Data["Data and source status"]
  Data --> Gate{"Prior Retrospective pending and results final?"}
  Gate -->|Yes| Prior["Review or acknowledge continuing without it"]
  Gate -->|No| Strategy["Strategy"]
  Prior --> Strategy
  Strategy --> Swipes["Swipes or Continue"]
  Swipes --> Plan["Generate and edit Plan"]
  Plan --> Approval["Approve Plan and confirm any Chip"]
  Approval -->|Chip declined| Plan
  Approval -->|Approved| Apply["Confirm Apply and verify FPL read-back"]
  Apply --> Final["Final FPL results"]
  Plan -->|Plan never approved or applied| Final
  Final --> Review["Review Retrospective and select Done"]
```

## 3. Progress and recovery

The progress view names the current stage and completed tasks. It interpolates between meaningful checkpoint updates when an estimate is available, shows no ETA, stays below 100% until success, and switches to indeterminate activity when duration cannot be estimated. If retrying repeats work, progress may decrease and the retry is labelled.

Owner actions that take more than a moment use the same progress card. **Confirm approval**, **Apply to FPL**, **Check FPL** and **Check subscriptions** report each real step from the backend (`GET /api/actions/{kind}`, where `kind` is `approve`, `apply` or `llm-check`). The button is disabled while it works, so it cannot be pressed twice; a second request is refused. The card ends in success or an error that says what to do next. The latest action of each kind is kept in memory, so leaving the page and coming back shows the same progress until it ends. Buttons that start Run work (**Start now**, **Continue**, **Retry**, Strategy and Swipes continues, **Run Retrospective**) show that they are working, and the Run's own progress card above shows its steps.

One active workflow has one durable global checkpoint. Compose starting resumes it; Compose stopping suspends work and schedule checks without discarding the checkpoint. Compose is the only app runtime; there is no LaunchAgent or host notification helper, and notifications are in-app only. Starting a new Run replaces the previous checkpoint, while Run history remains. If an Apply was interrupted, the app reads the FPL team before offering a retry; a mismatch requires review of the exact differences and fresh confirmation.

**Notifications.** The header's **Notifications** area lists the 20 newest: a Run that succeeded, a Run that failed and a Retrospective that is ready (`GET /api/workflow/notifications`). Each names its Gameweek (a Run that failed before reading FPL has none) and opens the Plan, Data or Retrospective stage. Following one only navigates: the current Run and its progress are untouched, and a Run that is no longer the latest opens read-only. A Run has at most one success and one failure notification, saved with the outcome, so a retry, resume or restart does not repeat it. A Retrospective notification is read from the saved report, so there is one per Gameweek however it was generated. The count shows what this browser has not opened yet. Schedule reminders are not listed; they stay in the backend logs.

**Paused Runs.** A Run can wait for FPL sign-in at Data, a prior Retrospective, Strategy, Swipes, or an Apply read-back. If every configured LLM needs setup or renewed sign-in while interpreting the reviewed Strategy, the Run waits at Strategy. Run `make llm-login`, then select **Continue with this Strategy**. The progress card and notification show why the Run paused and link to the stage that can continue it. If the LLM is unavailable when explaining a Plan, the Run uses a plain summary. A restart restores a paused Run and resumes interrupted work from the saved checkpoint.

## 4. Plan, Approval, and Apply

The Plan displays the optimized team, transfers, chip decision, hit cost, and explanation next to the current team. The owner can edit it before Approval. Approval confirms the Plan and Chip choice; it does not write to FPL. Declining a Chip returns to Plan and recalculates without it.

Apply displays the exact FPL changes and requires its own explicit confirmation. Auto-apply is removed. The manual fallback is a persistent checklist with the FPL link. FPL is read back after writes, or after the owner's manual changes, and Apply completes only when it matches the approved Plan. The attempt is recorded before any write; see [Apply](apply.md) for recovery.

## 5. Retrospective and learning

When FPL finalizes results, the Retrospective is generated, marked in Workflow, and an in-app notification appears while Compose is running. The owner reviews it and selects Done; merely opening it is not review. Generated Lessons are visible but do not require individual approval, and the existing Lessons setting controls their use.

The result compares the Plan to a no-transfer baseline that keeps the pre-Run squad and uses the Plan's captain and bench choices. A Wildcard or Free Hit baseline uses no Chip; its Chip effect is shown separately. Use actual FPL scoring, including transfer-hit costs, autosubs, and Chip rules. Show absolute net points gained or lost and optionally win/tie/loss.

## 6. Evaluation tooling for maintainers

Evaluation Runs still start with the existing CLI. The opt-in Phoenix Compose profile stores local dataset, prompt-version, LLM-judge, score, and comparison records for review. Prompt files remain the source of truth. Phoenix is not a third user-facing app area; its history stays until manually pruned.

# FPL-Agent: round 3 decisions (chips in the Plan, speed, progress, prompts, evals, docs)

- **Date:** 2026-12-05
- **Applies to:** the product after UI polish rounds 1 and 2 ([v0.1](decisions-ui-polish-v0.1.md), [v0.2](decisions-ui-polish-v0.2.md)). Where this file differs from them, this file wins. Terms are in [../GLOSSARY.md](../GLOSSARY.md).
- **How this was agreed:** the owner wrote the list and left it to the Product Owner to ticket it. *Assumption* marks a Product Owner default the owner can overrule. The Docker question was answered by the owner on 2026-12-05 (C10).

## Confirmed requirements (from the owner)

| # | Topic | Requirement |
|---|---|---|
| 1 | Chips in the Plan | The recommendation picks the chip to play (or none) and builds the playing team to suit it. No separate chip advice section decides whether to play; the chip decision sits on the same Plan screen. |
| 2 | Chip suitability | The engine says whether this Gameweek suits a chip. |
| 3 | Chip schedule | It also helps schedule the remaining chips before they expire. After the chips renew (around Gameweek 19 to 20) it suggests when to play each chip, spread out to avoid clashes, so that all are used. |
| 4 | Persist edits | The owner's Plan edits are kept. Switching pages and coming back shows the same Plan with no reload while nothing is running. |
| 5 | Fast return | Going back to This Gameweek today takes about 3 seconds; it must be fast. |
| 6 | Progress | Every wait (the recommendation Run first) shows a progress bar with a percentage and live stage text, engaging enough to keep the owner on the page. |
| 7 | Photos | Initial load is too slow while photos are fetched and warmed. Once the roughly 700 photos are cached they are reused from the same data folder. Players outside the XI and bench (Shortlist, search) still miss photos; fix it so none are missing and new players load without delay. |
| 8 | UI/UX review | Review the UI and suggest improvements. The owner left the working method to the Product Owner. |
| 9 | Prompts | Workflow prompts are separate configuration files, versioned independently, and evals run from those files. |
| 10 | Docs | A step-by-step walkthrough of each workflow: information sources, strategy (for example what a Conviction bet is), memory and inputs, the reasoning performed, and where to find example metrics, traces and sample data. |
| 11 | Docker Compose | Run the app as a Docker Compose stack, with telemetry for metrics and traces. Images and containers for the whole stack. |
| 12 | Evals | CI keeps deterministic evals only (no LLM judge). A local setup runs the same evals with an LLM as judge. The evals test whether prompts are right, whether input sources are right, and whether the agent's Plans produce measurable, helpful alpha. Design them, then run them. Tuning prompts comes later. |

## Decisions and assumptions

| # | Topic | Decision |
|---|---|---|
| C1 | Chips: advisory, grounded | Every chip number comes from the Snapshot and deterministic code (ADR 0001). The chip choice stays the owner's: it keeps its own separate confirmation. The schedule is advice, recomputed on every Run; it is never a commitment. |
| C2 | Chip in the Plan | The Plan carries the chosen chip and the team built for it: Wildcard and Free Hit rebuild the squad with no hit for the changes they cover; Bench Boost values the bench and may reorder it; Triple Captain picks the captain by projected points. The chip appears inline on the Plan screen (a "Play X" card with its reason and the team it implies) and in the Plan summary. Whatever the existing chip planner already does is kept; the ticket closes the gap to this behaviour. |
| C3 | Chip schedule | *Assumption.* For each chip still available, the engine proposes one target Gameweek inside its window, scored by projected value over the fixtures FPL has published (doubles and blanks only once FPL lists them). Two chips do not share a Gameweek (the existing priority order breaks ties). A "use it or lose it" flag appears when a window is closing, so a low-value use is still recommended rather than losing the chip. The schedule is labelled provisional beyond the published fixtures. Window dates and counts come from the FPL API, including the renewal; nothing about the season is hard-coded. |
| C4 | Where it shows | The chip icon strip from round 2 stays as the status display; its popover shows each chip's scheduled Gameweek and reason. This Gameweek's verdict ("Play now", "Hold", "Use it or lose it") is one line on the Plan screen. |
| C5 | Persisting edits | *Assumption.* The edited Plan and the owner's Swipes live on the backend; the frontend keeps the last loaded review in memory across navigation and revalidates in the background, so coming back is instant and a refresh only shows when something changed or a Run is active. Edits survive a browser reload and a backend restart until the Plan is approved or superseded by a new Run. |
| C6 | The 3-second return | Diagnose first: measure what the screen waits on (API calls, recomputing the Plan on every open, the players index) and record it in the PR. Target: This Gameweek paints from cache at once and is current within normal API latency. |
| C7 | Progress | *Assumption.* The backend reports real stages and a percentage for each long job (the Run: fetch data, project, optimise, chips, explain, grounding check); the screen shows a bar, the percentage, the stage name and a short line of context per stage. No fake progress: percentages come from stage weights, never from timers. Other waits (re-checks, retrospective, image warm-up) use the same component. |
| C8 | Photos | Root cause first: why some players, mainly outside the XI and bench, are still without a photo, and what the initial load waits on. Warm-up never blocks the first paint, prioritises players on screen, and reuses everything already in the data folder (a cache hit never touches the network). Players added later are fetched on arrival. |
| C9 | UI/UX review | A worker runs the app and audits every screen against the decision docs, accessibility and the owner's feedback, and reports ranked, ticket-sized suggestions (no code). The Product Owner reviews the report with the owner and turns approved items into tickets. |
| C10 | Docker Compose | **Owner decision, 2026-12-05: the whole app runs in containers.** One Compose stack: backend (with the scheduler), frontend, and telemetry (OpenTelemetry Collector, Prometheus, Grafana, Langfuse). *Slimmed to four containers by ADR 0008: the backend serves the page itself; telemetry is Prometheus, Grafana and Tempo.* Containers cannot reach macOS notifications, so (credential storage later superseded by ADR 0007): FPL credentials come from a secret file outside the repo mounted into the backend container (never in the image, repo, logs or traces); notifications go through a small host-side helper that the backend hands a message to; the data folder (database, Snapshots, image cache) is a mounted volume so photos and state survive rebuilds. Bind to localhost only; dry-run stays the default. Traces keep going to Langfuse; metrics are new (Run duration and stages, LLM calls, tokens and cost, grounding failures, cache hit rates) with no player data or prompt text in them. The change to credential storage and notifications gets an ADR. |
| C11 | Prompts | Each prompt becomes a file with a version and its model parameters, kept apart from code, with a loader that records the prompt version on every trace and eval result. A new version is a new file; an old one is never edited. The eval runner selects prompts by name and version. |
| C12 | Evals | CI stays deterministic: schema, grounding, preference adherence, chip and plan maths, source checks. A local-only mode adds an LLM judge, using a different model from the generator where one is configured. Three questions are tested: are the prompts right (rubric scores per prompt version), are the inputs right (the Snapshot fields a claim cites exist and are fresh), and is the alpha real (the agent's Plan against the owner's actual choice and against simple baselines such as keep the team and follow the template, in points, with captain, hit and chip effects separated). |
| C13 | Running evals | *Assumption.* First run: every completed Gameweek of the current season, current prompts, with the per-session call cap and the total cost printed before and after. The result is a written report with the numbers, committed under `docs/`. No prompt is changed in this round. |
| C14 | Docs | One page per workflow under `docs/workflows/` plus an index, each answering the owner's four questions, with real example data (a sample Snapshot excerpt, a sample trace, the metric names). Written after the prompt files and the telemetry stack exist so it points at real places. |
| C15 | Branching | Tickets target `integration/polish-3`, created from `main` by the Tech Lead; the owner merges one PR to `main`. UI tickets keep the earlier definition of done (screenshots light and dark at 1280 px and 390 px, axe, AA contrast, keyboard use, tests). Backend tickets add tests and keep `make check` green. |

## Ticket plan

| # | Ticket | Blocked by |
|---|---|---|
| S1 | Persist Plan edits and make This Gameweek return instantly | none |
| S2 | Progress bar with percentage and stage text for every long wait | none |
| S3 | Photos: fix the missing ones; cache reuse and non-blocking warm-up | none |
| S4 | Chip engine: this-Gameweek verdict and a schedule that survives the renewal | none |
| S5 | Chips inside the Plan: team built for the chip, inline decision, schedule in the icon popover | S4 |
| S6 | UI/UX audit report (no code) | none |
| S7 | Prompts as versioned files | none |
| S8 | Eval suite: deterministic in CI, LLM judge locally | none |
| S9 | Run the evals and write the report | S8 |
| S10 | Whole app in Docker Compose with metrics and traces | none |
| S11 | Workflow walkthrough docs | S7, S10 |

S1, S2, S3, S4, S6, S7 and S8 run in parallel. S5 follows S4; S1, S2 and S5 all touch the Plan screen, so they merge one at a time.

## Addendum 2026-12-05: chips and expired Gameweeks (tickets #115 to #118)

Owner request after using the app on Gameweek 14. Added to this round on `integration/polish-3`.

### Confirmed requirements (from the owner)
- The chip icons were wrong: Free Hit, Bench Boost and Triple Captain are already used, so only the Wildcard is available in Gameweek 14 (#115).
- Clicking anywhere but the selected chip opened overlapping modals or helper text, and closing meant clicking the chip again. This is not acceptable (#116).
- The owner must be able to play a chip as part of the Plan, with more flexibility than accepting the agent's pick (#117).
- A passed Deadline must not make the app fail. It looks forward and targets the next Gameweek. The current team is locked until then; Gameweek 14 results do not exist yet (it is still being played), so the Plan uses the statistics available and the upcoming schedule; the Plan is proposed again once the Gameweek in play finishes (#118).
- Add these to integration branch 3 and combine with the Deadline work the Tech Lead already has (#114).

### Decisions and assumptions (defaults, owner may change)
- Used chips come from one real source, cross-checked with the other; if unreadable, the screen says so rather than showing every chip available (#115).
- Chip helpers open on click, tap, Enter or Space only, one at a time, and close on outside click or Escape (#116).
- The owner picks any available chip or none on the Plan screen; Wildcard and Free Hit replace manual edits after a confirmation (undo restores them); Bench Boost and Triple Captain keep them; Approve keeps the separate chip confirmation (#117).
- Not built: pinning a chip to a future Gameweek by hand. Open question for the owner.
- Propose the Plan now for the next Gameweek, and again when the Gameweek in play finishes; whether Approve is possible during the live Gameweek depends on what FPL allows, checked read-only (#118). Open question: whether to wait until the Gameweek finishes before showing a Plan at all.

| # | Ticket | Blocked by |
|---|---|---|
| V1 (#115) | Chip icons show the chips really used | none |
| V2 (#116) | Chip helper opens one at a time and closes cleanly | none |
| V3 (#117) | Choose the chip to play in the Plan | V1 |
| V4 (#118) | Past Deadline: plan the next Gameweek instead of failing | none |

V1, V2 and V4 run in parallel; V3 follows V1. V2 and V3 share the chip UI, and V4 touches the review and Run flow, so these merge one at a time.

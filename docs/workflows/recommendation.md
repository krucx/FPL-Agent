# Recommendation

> This page describes the recommendation Run behind the Data, Strategy, Swipes and Plan stages of the [Gameweek workflow](gameweek-workflow.md#2-strategy-and-stages).

## 1. Information sources

The Run takes a [Snapshot](../GLOSSARY.md#snapshot) from FPL's `/bootstrap-static/` and `/fixtures/` endpoints. It reads the signed-in `my-team` data for the squad, selling prices, bank, and free transfers. FPL sign-in is required: Data confirms it with a read-only team read before fetching anything else. With a missing, expired or rejected token the Run pauses at Data ("FPL sign-in needed") until the owner runs `make fpl-login` and presses **Continue** (`POST /api/runs/{run_id}/continue`), which checks the sign-in again; a Run never uses a saved `data/team.json` in its place. It reads [Preferences](../GLOSSARY.md#preferences), saved [Swipes](../GLOSSARY.md#swipe), and enabled [Lessons](../GLOSSARY.md#lesson) from the backend data directory. Start now (`POST /api/runs`) and a scheduled start both begin with the Data stage, which validates the Snapshot freshness and stores it before planning. FPL data and the owner's team are required sources: each is tried three times, waiting as long as FPL asks when it limits requests (up to a minute). If FPL still cannot be read, the Run pauses at Data ("FPL is unavailable" or "FPL is limiting requests") until the owner presses **Continue**. Data that FPL returns but the app cannot use (malformed or inconsistent) fails the Run instead, until **Retry data** (`POST /api/runs/{run_id}/retry`) succeeds. No Plan is generated either way.

Data is the only stage that reads FPL: the Snapshot, the squad, captains and used Chips, and last season's history are read once and kept with the Run. Later stages and revisits, including a changed Strategy or Swipe, use them until the Deadline. Concurrent requests for the same FPL resource share one request. Last season's history and betting odds are optional: a failure is a visible warning and planning continues. The Run summary lists every source with its status and fetch time (`sources`). Run reads (`GET /api/runs`, `/api/runs/latest`, `/api/runs/{run_id}` and the Run actions) leave out every player's Projection: the saved Run keeps them for the [Retrospective](retrospective-lessons.md), and no screen shows them (#182).

## 2. Strategy

Preferences contain the owner's [Strategy](../GLOSSARY.md#strategy), preset, [Conviction bets](../GLOSSARY.md#conviction-bet), formation, [Hit](../GLOSSARY.md#hit) policy, and [Horizon](../GLOSSARY.md#horizon). The preset provides default rules; Strategy text and other preferences are interpreted into bounded planning rules. The live refetch before Approval or Apply drops an accepted player who has become unavailable or unaffordable, with a notice naming him and the reason, and rechecks the Plan (A5). A [Lock](../GLOSSARY.md#lock) requires a player in the squad (or prevents selling an owned player); a [Ban](../GLOSSARY.md#ban) requires the player out. The optimiser applies those rules when choosing the [Plan](../GLOSSARY.md#plan). For example, a two-player outgoing transfer is considered against its hit and projected gain over the Horizon, subject to squad legality from the Snapshot.

After Data, the Run checks the previous Gameweek's [Retrospective](retrospective-lessons.md). When that Gameweek has final results and its report is not reviewed, the Run waits at `prior_retrospective` before Strategy, and generates the report if there is none yet. `POST /api/runs/{run_id}/prior-retrospective` with `{"action": "reviewed"}` continues after Done; `{"action": "bypass", "acknowledged": true}` continues without it. Gameweek 1, provisional results, a Gameweek with no recorded choices and an already reviewed report go straight to Strategy. This Run uses that Gameweek's Lessons only when its report was reviewed before the Run continued; a Bypass, provisional results or a later Done do not change that.

Then the Run waits at Strategy. `POST /api/runs/{run_id}/strategy` with no body continues with the saved default; `{"override": {"strategy", "presets", "horizon"}}` applies a Gameweek-only override that never changes Settings; `{"bypass": true}` records an acknowledged Bypass of the Strategy review. Revisiting Strategy after Swipes or the Plan reruns the Run from Strategy on the same Snapshot and marks Swipes and the Plan stale until they are recomputed. An approved Plan locks its Strategy. A recheck Run, which reuses earlier rules, waits at neither the prior Retrospective nor Strategy.

The Run summary carries `stage` (the stage that needs attention) and `stages` (`data`, `prior_retrospective` when the Run waited there, `strategy`, `swipes` and `plan`, each `pending`, `running`, `waiting`, `done`, `bypassed`, `stale` or `failed`). The stage map and progress display read these.

## 3. Memory and reasoning

The checkpointed graph runs these stages in order. **Deterministic code:** `fetch` validates and stores the Snapshot and team, then adds the [early-season prior](../GLOSSARY.md#early-season-prior) (FPL's `history_past` for the squad and the top 25 candidates per position, cached for good under `data/prior-cache/`; the first run of a season shows progress while it fills the cache, and a failed fetch leaves the Projection as it was); `project` computes player points, blending form, points per game, expected stats and minutes share toward the prior with weight `5 / (5 + matches played)` (setting `early_season_prior`); `lessons` applies enabled adjustments; `shortlist` selects candidate targets; `optimise` builds the Plan from rules and projections. Outside a Wildcard or Free Hit it may buy only players the owner [Accepted](../GLOSSARY.md#accept) or super-liked: it considers no other target, so with none accepted the Plan makes no transfers and the free transfer rolls (card curation spec R6, A3); a Wildcard or Free Hit lifts that and buys from the whole Candidate pool with a small preference for accepted cards (A4). Code still decides whom to sell and how many transfers to make under the Hit policy. **LLM:** `interpret` uses prompt: `interpret@v1` to translate Strategy text to rules, then `shortlist` may use prompt: `shortlist-reasons@v1` for grounded card reasons; `explain` uses prompt: `explain@v1` for the Plan explanation. Grounding checks reject unsupported names and numbers. If the model is unavailable, deterministic planning still produces a Plan with a notice. A Run checkpoint lives in `agent.db`; Snapshots live under `data/snapshots/`.

The Lessons step scales each player's Projection for their club and FPL position. Enabled, unexpired [Lessons](retrospective-lessons.md#2-strategy) are applied once to the already computed numbers. The combined adjustment for a player is capped at ±15%. Later stages use the adjusted Projection as it stands, including when building the Shortlist and optimising the Plan. The Lessons switch in Settings controls whether this step applies any adjustments.

In the Data stage, the optional odds adapter requests EPL 1X2 and, where listed, team goals under 0.5 for the Run's Gameweek fixtures. It caches the result for that Gameweek for the lifetime of the service and records The Odds API's credit headers. To enable it, create a free key at [theoddsapi.com](https://the-odds-api.com/) and run `make odds-key`; this stores the key at `~/.config/fpl-agent/odds-api-key` with mode 0600. Compose reads the same file through the existing credential-directory mount. With no key, the Run records one clear notice and carries on. See the README for setup.

**Stored LLM answers** (#180). A Run asks each LLM question once. An accepted reply (the interpreted rules, the Shortlist reasons, the Plan explanation) is kept in the Run's checkpoint with its node, prompt version and a hash of what the model was sent. Reloading, revisiting a stage and resuming after a restart return it without a call, even past the call cap or the time budget; it is grounding checked again before use. Only the piece whose inputs or prompt version changed is asked again: new Strategy words that lead to the same rules re-ask the interpretation alone. A failed or rejected reply is not kept, so the next recompute asks again. A Swipe change on a finished Plan never calls the LLM: it shows the stored explanation when the Run has one for that exact Plan, else the plain summary. A new Run starts with no stored answers.

**Preparing the next stage** (#181). While a Run waits for the owner, or has just finished, the backend does the next stage's deterministic work in the background: at the prior-Retrospective and Strategy waits the Projections and Shortlist cards for the saved Strategy; at the Swipe wait the optimiser's Plan for the Swipes so far and the Chip advice; after the Run the Plan screen (`GET /api/review`). It starts a moment after the inputs settle, never on the request path, and again when a Swipe, Preferences, settings or a Lesson change. A result is used only for exactly the inputs it was made from, and a new Data stage discards them all, so a stale one is never shown; otherwise the stage does the work itself. Nothing is read from FPL and no LLM is called ahead. The progress card says what is ready (`ready_ahead`), traces carry `workflow.prepare` spans and `prepared.reused` on the step that used a result, and the metrics are `fpl_prepared_work_total` and `fpl_prepare_duration_seconds`. Prepared results live in memory, apart from the saved review.

Manual and scheduled starts share one active Run. `agent.db` keeps the current checkpoint at
task boundaries and Swipe waits, including after the Run finishes or fails. On startup the
app resumes interrupted work and restores prior Retrospective, Strategy and Swipe waits. If the Swipe wait is still open at the Swipe cutoff before the Deadline, the Run continues with Swipes bypassed and the agent's Shortlist. A prior Retrospective or Strategy wait never continues on its own. `POST /api/runs/{run_id}/retry` retries
the current failed Run from its checkpoint. Starting another Run replaces the checkpoint and
preserves Run history. On upgrade, the latest Run's checkpoint is kept and earlier interrupted
Runs are marked as superseded in history.

```mermaid
flowchart LR
  A[POST /api/runs] --> B[fetch: FPL Snapshot, team and optional sources]
  B --> C[data/snapshots plus agent.db checkpoint]
  C --> R[prior Retrospective pause when final and unreviewed]
  R --> S[Strategy pause; default, override or acknowledged bypass]
  S --> D[interpret Preferences with LLM]
  D --> E[project points and apply Lessons]
  E --> F[shortlist candidates and optional grounded reasons]
  F --> G[swipe pause; save reactions in graph checkpoint]
  G --> H[optimise Plan and calculate chip advice]
  H --> I[explain Plan with grounding checks]
  I --> J[agent.db Run record and GET /api/review]
```

## 4. Examples

Use [the trimmed Snapshot excerpt](snapshot-excerpt.json); it is copied from the checked-in fixture, not a live team. For a real run, open its History Trace link (Grafana, Tempo) and inspect `recommendation.run` and child stage spans; setup is in [`infra/README.md`](../../infra/README.md). Grafana's **FPL Runs** dashboard plots `fpl_run_duration_seconds`, `fpl_workflow_stage_duration_seconds`, `fpl_grounding_failures_total`, and `fpl_run_total`; the per-run call count is `fpl_run_llm_calls_total`. Sample workflow payloads are in [`backend/tests/workflow`](../../backend/tests/workflow).


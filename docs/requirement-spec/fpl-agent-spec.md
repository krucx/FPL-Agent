# FPL-Agent — Requirements Specification (Draft v0.1)

> This is the original baseline specification. The approved [Gameweek workflow consolidation](gameweek-workflow-v0.1.md) takes precedence for the planned navigation, stage order, runtime, Approval and Apply, Retrospectives, progress, evaluation storage, and scoring changes.

- **Status:** Draft for Product Owner grilling session
- **Date:** 2026-12-04
- **Owner:** Kritarth (sole user)
- **Next steps:** grilling with Product Owner → tickets → Tech Lead implementation
- **Update 2026-12-04:** the grilling session settled section 14 and more. See [decisions-v0.2.md](decisions-v0.2.md), which wins where it differs from this draft.

---

## 1. Purpose

A personal, autonomous Fantasy Premier League (FPL) agent that runs on my Mac and handles all my FPL tasks. Before every game-week (GW) deadline it prepares a recommendation, reminds me, and lets me approve it with one click. It then applies the changes to my FPL team. After each GW it runs a retrospective that feeds into the next recommendation.

## 2. Baseline principle: grounded in current FPL data

This principle overrides everything else in this spec.

- Every recommendation must come from the **current FPL data snapshot** for that GW, never from what the LLM learned in training (that knowledge is stale: transfers, injuries, prices and fixtures all change).
- The **numbers come from deterministic code**: projections, prices, budget, fixture difficulty and the team selection itself. The LLM interprets, ranks qualitative factors and explains. It never invents a stat, price, fixture or player.
- Every player, number or fixture the LLM mentions must trace to a field in that GW's stored snapshot. A **grounding validator** rejects output that names a player or value missing from the snapshot, or one that doesn't match it. The workflow then retries, or falls back to the deterministic result with no LLM narrative.
- Season rules (chips, chip windows, squad rules, deadlines) are read from the FPL API each season, never hard-coded from memory.

## 3. Scope

### 3.1 In scope (v1)
1. GW recommendation: transfers, starting XI, bench order, captain and vice-captain, and chip usage.
2. Shortlist review UI with swipe to accept/reject (Tinder-style).
3. Optimal team generation from the accepted shortlist.
4. Reminder before each GW deadline and one-click approval.
5. Automatic application of the approved changes to my FPL team, with a manual fallback.
6. Post-GW retrospective that feeds lessons into the next recommendation.
7. Chip timing strategy and the other FPL features (free transfers, banking, hits, price changes, bench boost, triple captain, free hit, wildcard, plus any chip the season's API lists).
8. Full observability (traces, spans, metrics, logs) and evals for comparing prompts and models.

### 3.2 Out of scope (v1)
- Phone access and remote use (later; see §12).
- Multiple users or teams.
- Telegram, Slack, email or any other third-party notification service.
- Paid data sources or paid hosting.

## 4. Inputs the agent uses

| Input | Source | Notes |
|---|---|---|
| Budget (bank + selling prices) | FPL API (my team) | Selling price, not current price, for owned players |
| Player form | FPL API | form, points per game, minutes, recent GW history |
| Underlying stats | FPL API | xG, xA, xGI, xGC, ICT index, set-piece order |
| Availability | FPL API | status, news, chance of playing next round |
| Future outlook | FPL API fixtures | Multi-GW horizon, blank and double GWs |
| Game difficulty | FPL API fixtures (FDR) | Optionally refined by our own strength model built from FPL data |
| Conviction bets | Me (UI) | Players to lock in or ban, optionally with a "until GW n" expiry |
| Strategy | Me (UI, free text + presets) | e.g. "template safety", "differentials", "save FT", "aggressive hits". The LLM turns it into solver rules |
| Formation preferences | Me (UI) | e.g. min/max attackers, preferred formations, premium allocation |
| Past lessons | Retrospective store | Structured notes from earlier GWs |

## 5. Data sources

- **Primary and default: the official FPL API** (`fantasy.premierleague.com/api`), covering `bootstrap-static`, `fixtures`, `element-summary/{id}`, `event/{gw}/live`, `entry/{id}` and its history and picks, plus the logged-in `my-team/{id}` and the transfer endpoints.
- **Secondary sources:** none in v1. One secondary source may be added later only if evals show it measurably improves results (the most likely gap is predicted line-ups and minutes). There will be no third or fourth source.
- **Snapshots:** each run stores the raw FPL responses it used, with timestamps and the GW number (local SQLite + JSON files). Snapshots make every recommendation auditable and let evals replay past GWs.
- **Politeness:** cache responses and rate-limit requests; no scraping beyond the API.

## 6. Features

### 6.1 Recommendation workflow (LangGraph)

Multi-step graph that runs automatically on a schedule before each GW deadline (default: deadline − 24 h, configurable), and on demand.

1. **Fetch snapshot:** pull the current FPL data and my team; validate it is current (GW number, deadline, data timestamps).
2. **Project points** (deterministic): expected points per player over a horizon of N GWs (default proposed: 5), from form, xG/xA, minutes, fixture difficulty, home/away, availability, and blank and double GWs.
3. **Interpret preferences** (LLM): turn my strategy text, conviction bets and formation preferences into explicit solver rules (locks, bans, formation bounds, risk appetite, hit policy). The output is schema-validated.
4. **Load lessons:** read relevant retrospective lessons and apply them as rules or adjustments (structured; no RAG).
5. **Build shortlist** (deterministic + LLM): candidate transfer targets per position with a short, grounded reason for each (key stats and next fixtures, all from the snapshot).
6. **Shortlist review** (human in the loop, optional): I swipe right/left in the UI. Accepted players become allowed or preferred, rejected ones are banned for this GW. If I don't review before the cutoff, the agent goes ahead with its own shortlist.
7. **Optimise** (deterministic): a MILP solver (free: PuLP/CBC or OR-Tools) picks transfers, XI, bench order, captain and vice-captain within budget, squad rules (15 players, 2/5/5/3, max 3 per club), formation rules, free transfers and the hit policy.
8. **Chip planner:** evaluates every chip available this season against the horizon (see §6.4) and recommends play / hold.
9. **Explain** (LLM): a short summary of what changes and why, plus the risks. It goes through the grounding validator (§2).
10. **Notify and approve:** a reminder with Approve / Review (§6.3).
11. **Apply:** apply on approval (§6.5).

### 6.2 Recommendation UI (React)

- **My current GW team:** pitch view with XI, bench, captain, prices, availability flags and projected points.
- **Upcoming difficulty:** fixture difficulty grid for my players and the shortlisted players over the horizon, with blank and double GWs highlighted.
- **Shortlist:** swipeable cards (right = accept, left = reject; buttons too, for keyboard and mouse). Each card shows price, form, xGI, next fixtures with difficulty, availability and a grounded one-line reason.
- **Proposed team:** the optimised result with a diff against the current team (transfers in/out, hit cost, captain, chip).
- **One-click Approve** plus an edit path (swap a player, change captain, toggle a chip, then re-optimise).
- **Preferences:** strategy, conviction bets, formation preferences, hit policy and notification timing.
- **Retrospective view:** see §6.6.
- **Run history:** past recommendations and their outcomes, with links to traces.

### 6.3 Reminders and one-click approval (Mac only)

- **Primary: native macOS notifications** from the local service, sent when the recommendation is ready and again at deadline − 2 h if it isn't approved. Clicking the notification opens the local review page, where a single Approve click applies the plan.
- **Optional: a Google Calendar event** for each GW deadline (created through Google Calendar's free API), carrying the deadline and a link to the local review page. This is a backup reminder for when I'm not at my Mac. It can be turned off.
- No Telegram, Slack, email or other new services.
- **Unapproved plan at deadline:** the default is to do nothing (FPL keeps last week's team). An "auto-apply if not approved" setting exists but is **off by default**.

### 6.4 Chips and other FPL features

- Read the chips available this season and their windows (e.g. per-half chip sets) from the API. Track which chips I have used or still hold.
- Recommend chip timing from the horizon projections:
  - **Wildcard / Free Hit:** blank and double GWs, squad health (injuries, poor fixtures), and the value lost compared with rolling transfers.
  - **Bench Boost:** double GWs and expected points from the bench.
  - **Triple Captain:** a premium's double GW or an exceptional fixture.
  - Any new chip the API exposes is shown and the planner flags it as unsupported until rules for it are implemented.
- Warn when a chip is about to expire unused (end of its window).
- Free transfer banking: whether to roll or use it. Hits only when the projected gain clears a threshold I set.
- Price-change awareness (rises and falls) when timing transfers.
- Optional mini-league awareness (rival effective ownership for differential choices): **open question**.

### 6.5 Applying changes to FPL

- FPL has no official write API. Applying changes uses the same private endpoints the FPL website uses, logged in as me (transfers, picks/captain, chips).
- The FPL refresh token is stored only in the private credential file (ADR 0007), never in the repo, logs or traces.
- All FPL writes live in **one isolated "FPL applier" module** behind a small interface, so a change on FPL's side only touches that module.
- **Fallback:** if login or apply fails (bot protection, endpoint change), the agent notifies me with a step-by-step checklist and a direct link to the FPL page, so I can do it by hand in about 30 seconds.
- After applying, the agent reads my team back from FPL and confirms it matches the approved plan. Any mismatch is reported.
- Dry-run mode for development and evals.

### 6.6 Retrospective workflow (LangGraph)

Runs automatically once a GW's points are final (after bonus is confirmed), and on demand.

1. Fetch final GW data and my actual points.
2. Compare actual vs. projected per player; recommended vs. what I actually did (accepted or rejected swipes, edits); captain choice vs. the best possible captain; bench points left on the bench; hit cost vs. gain; chip outcome.
3. Attribute results to causes: projection error, availability surprise, my overrides, or variance.
4. LLM writes **what went well, what went wrong and how to improve**, grounded in the comparison data.
5. Store structured **lessons** (e.g. "rotation risk under-weighted for club X", "my overrides on captain: −n pts over m GWs"). The recommendation workflow reads them (§6.1 step 4).
6. Show it in the UI's retrospective view, with a season-to-date trend.

## 7. Architecture

### 7.1 Monorepo layout (proposed)

```
FPL-Agent/
  backend/          Python: FastAPI, LangGraph workflows, FPL client, optimiser, applier, scheduler
  frontend/         React (Vite + TypeScript): review UI with swipe
  evals/            Datasets (historical GW snapshots), eval runners, scorers
  infra/            Docker Compose (backend, Prometheus, Grafana, Tempo), launchd service files
  docs/
    requirement-spec/   this spec
```

### 7.2 Components

- **FPL client:** read-only API access, caching, snapshotting.
- **Projection engine:** deterministic expected-points model.
- **Optimiser:** MILP squad, XI and transfer selection.
- **LLM router:** one adapter that every LangGraph node uses for LLM calls (§8).
- **Workflows:** LangGraph graphs for Recommendation and Retrospective, with checkpointing (SQLite) so human-in-the-loop pauses survive restarts.
- **Grounding validator:** checks LLM output against the snapshot.
- **FPL applier:** the isolated write module (§6.5).
- **Scheduler:** runs workflows relative to each GW deadline (APScheduler inside the service, deadlines taken from the API).
- **Notifier:** macOS notifications plus the optional Google Calendar events.
- **API + UI:** FastAPI backend serving the React app on localhost.
- **Storage:** SQLite for state, lessons and history; JSON files for raw snapshots.

### 7.3 Runtime

- Runs only on my Mac, as a background service that starts at login (launchd). The UI is on `localhost`.
- Because the recommendation is prepared well before the deadline (default 24 h), a short sleep doesn't matter. If the Mac was asleep at a scheduled time, the run starts as soon as it wakes. If the deadline is close, the notifications become more urgent.
- Phone access is deferred (§12).

## 8. LLM access (router)

- **One router adapter** used by every LangGraph node, exposed as a LangChain-compatible chat model.
- **Backends, all through my existing subscriptions (no API keys and no per-token billing):**
  - **Claude:** Claude Code in headless mode (Claude Agent SDK / `claude -p`), signed in with my subscription (`claude setup-token`).
  - **Codex:** Codex CLI (`codex exec`), signed in with my ChatGPT subscription.
- The router selects the provider and model per node from config, supports a fallback when one provider fails or hits its limit, and enforces structured (JSON schema) output.
- Each call records provider, model, prompt version, latency, tokens (when reported) and outcome in traces.
- **Usage budget:** a cap on LLM calls per run, so a GW run doesn't exhaust my subscription limits.

## 9. Observability

- **OpenTelemetry** instrumentation across the backend, with every workflow run, graph node, LLM call, FPL request, solver run and apply step as spans in one trace.
- **Grafana Tempo and Prometheus, self-hosted** (Docker, free) as the trace and metrics stores, viewed in Grafana: spans for LLM calls (model, prompt name and version, tokens, cost, latency), metrics and dashboards. Langfuse was removed (ADR 0008).
- **Metrics:** run duration, node failures, LLM latency and calls per run, grounding-validator rejections, apply success rate, projected vs. actual points, and points gained from the agent vs. my overrides.
- Structured logs linked to their traces. No credentials or session cookies are ever logged.
- "Scans": scheduled health checks (FPL API reachable, auth valid, chips state, upcoming deadline, run status), recorded as traces.

## 10. Evals

- **Datasets:** stored snapshots of past GWs (this season onwards), with known outcomes.
- **Replays:** run the recommendation workflow on a historical snapshot with a chosen prompt version and model, in dry-run mode.
- **Scores:**
  - Outcome: realised points of the recommended team, captain hit rate, chip value, hit efficiency.
  - Grounding: rate of ungrounded claims (must be 0), schema validity.
  - Preference adherence: does the team respect my strategy, locks and formation rules.
  - Explanation quality: LLM-as-judge with a rubric (secondary score only).
- **Compare** prompts and models side by side in the eval reports. Eval runs use the same router and subscriptions, with a configurable call cap.

## 11. Cost

- Everything is free and open-source or self-hosted: LangGraph, FastAPI, React, PuLP/OR-Tools, SQLite, Grafana, Tempo, Prometheus, OpenTelemetry, the FPL API and the Google Calendar API.
- The only cost is LLM usage, which draws from my existing Claude (and optionally ChatGPT/Codex) subscriptions.

## 12. Deferred (post-v1)

- Phone access (e.g. Tailscale + installable web app) and swiping on mobile.
- One secondary data source, if evals justify it.
- Mini-league rival analysis, if it isn't in v1.

## 13. Non-functional requirements

- **Reliability:** a GW must never be missed silently. Any failure (data, LLM, apply) produces a notification, with the manual fallback.
- **Safety:** no FPL write without my approval (unless I enable auto-apply). Show the hit cost explicitly before approval. Dry-run mode.
- **Security:** credentials in the private credential file (ADR 0007); localhost only; no secrets in the repo or in traces.
- **Testability:** the projection engine, optimiser, grounding validator and applier get unit tests with recorded FPL fixtures; workflows get integration tests with a stubbed LLM.
- **Performance:** a full recommendation run finishes within 5 minutes (target).

## 14. Open questions for the grilling session

1. Planning horizon: 1 GW vs. about 5 GWs (default proposed: 5)?
2. Mini-league awareness (rivals, differentials): v1 or later?
3. Hit policy: may the agent recommend hits on its own, and above what projected gain threshold?
4. Unapproved plan at deadline: do nothing (default) or auto-apply?
5. Shortlist size per position, and how swipes weigh in (strict ban/allow vs. preference)?
6. Projection model: simple and transparent heuristic first, or a trained model from historical FPL data?
7. Do I want the Google Calendar backup reminder in v1?
8. Recommendation timing: deadline − 24 h, or after the last pre-deadline press conferences / injury news?
9. Which nodes need an LLM at all, and which provider and model is the default for each?

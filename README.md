# FPL-Agent

[![CI](https://github.com/krucx/FPL-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/krucx/FPL-Agent/actions/workflows/ci.yml)

An agent for FPL (Premier League) that autonomously offers suggestions, analyses budgets and current situations, provides a future outlook for players, and sets the team before each game week’s deadline.

## Develop

Needs `uv` (Python 3.11+) and Node 20+.

| Command | What it does |
|---|---|
| `make install` | install backend, evals and frontend dependencies |
| `make check` | lint and test everything (backend, evals, frontend, infra) |
| `make lint` / `make test` | one half of `check` |
| `make snapshot` | fetch the next Gameweek's FPL data, check it is current, store a Snapshot, print the next Deadline and when it was taken |
| `make health` | scan: API reachable, next Deadline, chips open; recorded as an OpenTelemetry trace |

Everything is read-only against FPL: no sign-in, no writes. Snapshots and traces go to `data/` (git-ignored); the number of Gameweeks of Snapshots kept is `fpl-agent snapshot --retain N` (default 5). A stale or inconsistent Snapshot is refused with the reasons and nothing is stored.

Layout: `backend/` (Python), `frontend/` (React, Vite, TypeScript), `evals/`, `infra/`, `docs/`.

## Review page (localhost)

`make snapshot`, put your team in `data/team.json` (`bank`, `free_transfers`, optional `captain` and
`vice_captain`, `players: [{id, selling_price}]` x15), then run `cd backend && uv run fpl-agent
--data-dir ../data serve` and, for development, `cd frontend && npm run dev` (proxies `/api`).
`npm run build` lets `serve` host the page itself. It binds to 127.0.0.1 only. Approve records the
approval and shows the manual checklist; it does not write to FPL.

`make check` includes a headless-Chromium end-to-end test of the approval flow
(`frontend/e2e`); `make install` fetches the browser. On Ubuntu CI run
`npx playwright install --with-deps chromium` first (CI does).

## Preferences and the Recommendation workflow

The Preferences page (`/preferences`) holds your strategy (free text and presets), Conviction
bets (Lock or Ban, optionally until a Gameweek), formation limits, Hit policy and Horizon, saved
in `data/agent.db`. **Run now** (or `cd backend && uv run fpl-agent --data-dir ../data run`)
fetches the Snapshot, has the LLM turn the strategy text into solver rules (schema-checked and
grounded), applies Lessons, optimises and explains the Plan through the grounding validator.
If the LLM fails, the run still finishes: the last good rules plus presets, or a plain summary,
with a notice. Any other failure shows the step and the manual fallback. LLM calls go to Claude
Code, then Codex; put a router config in `data/llm.json` to change that. Runs are checkpointed in
SQLite, so one cut off by a restart carries on when the app starts. The review page uses the
latest Run's rules. Nothing is written to FPL.

# FPL-Agent

[![CI](https://github.com/krucx/FPL-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/krucx/FPL-Agent/actions/workflows/ci.yml)

An agent for FPL (Premier League) that autonomously offers suggestions, analyses budgets and current situations, provides a future outlook for players, and sets the team before each game week’s deadline.

For an end-to-end guide to the app's workflows, see the [workflow walkthroughs](docs/workflows/README.md).

## Develop

Needs `uv` (Python 3.11+) and Node 20+.

| Command | What it does |
|---|---|
| `make install` | install backend, evals and frontend dependencies |
| `make check` | lint and test everything (backend, evals, frontend, infra) |
| `make lint` / `make test` | one half of `check` |
| `make snapshot` | fetch and check the next Gameweek's FPL data, then print the next Deadline and when it was taken |
| `make health` | scan: API reachable, next Deadline, chips open; recorded as an OpenTelemetry trace |

Public Snapshot and health requests are read-only. Signed-in private team reads and approved
applies use the isolated applier; apply is dry-run by default and no write occurs without owner
Approval and a separate Apply confirmation. Run Snapshots and traces go to `data/`
(git-ignored); Snapshots are retained with their Runs for grounding and checkpoint resume. App
loads fetch current FPL data before building the review Plan and player views. A stale or
inconsistent Snapshot is refused with the reasons.

Layout: `backend/` (Python), `frontend/` (React, Vite, TypeScript), `evals/`, `infra/`, `docs/`.

## Review page (localhost)

To start, either sign in with `make fpl-login` or put your team in `data/team.json` (`bank`,
`free_transfers`, optional `captain` and `vice_captain`, `players: [{id, selling_price}]` x15), then run `cd backend && uv run fpl-agent
--data-dir ../data serve` and, for development, `cd frontend && npm run dev` (proxies `/api`).
`npm run build` lets `serve` host the page itself. It binds to 127.0.0.1 only. Approve checks the
Plan again, applies it when live apply is enabled, reads the team back and shows the manual
checklist if sign-in, apply or read-back fails. In the default dry-run mode, no FPL write is sent.

For signed-in team reads and approved applies, run `make fpl-login` on macOS. It prints the
FPL DevTools console command, imports the copied `oidc.user` JSON from the clipboard, verifies
the refresh token and stores only the rotated token in the private credential file
`~/.config/fpl-agent/refresh-token` (or `FPL_CREDENTIAL_FILE`), which it creates with a 0700
directory and a 0600 file. It also deletes the retired Keychain item once. The native app and the
Docker containers share that one file and its lock file (ADR 0007). The signed-in account supplies the team id
from `/api/me/`; `FPL_TEAM_ID` is only an optional override.

The optional post-Gameweek odds shadow signal uses [The Odds API](https://the-odds-api.com/).
Create a free account and API key, then run `make odds-key` to save it securely at
`~/.config/fpl-agent/odds-api-key` (0600). The key is never stored in this repository or `.env`.
Docker reads that file from the shared `FPL_CREDENTIAL_DIR`; restart the app after adding the key.
Without the file, Runs continue normally and log that odds are disabled. The shadow report
compares implied clean-sheet probability with finished fixture results and the projection's
clean-sheet points term.

Apply is dry-run by default. To enable an approved apply locally, create the ignored
`data/apply-settings.json` with `{"dry_run": false}`. Transfers remain on the manual checklist
while `transfers_write_verified` is false (the default). Keep it false until an owner-approved
real transfer has been read back exactly. On that real transfer, verify the request in browser
DevTools Network → `transfers` → Copy as fetch, remove the authorization header, and compare its
body with the builder in `backend/src/fpl_agent/applier.py`; only then update the verification
setting. There is no Auto-apply: every write needs Approval and a separate Apply confirmation, and
Apply completes only when FPL is read back and matches the approved Plan (see
[Apply](docs/workflows/apply.md)).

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
latest Run's rules.

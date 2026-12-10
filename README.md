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

Follow the [Docker Compose setup](infra/README.md), then run `make up` and open
http://127.0.0.1:8080. Sign in with `make fpl-login`: a Run pauses at Data until the sign-in
works. Without a sign-in, the review page alone can read your team from `FPL_DATA_DIR/team.json`
(`bank`, `free_transfers`, optional `captain` and `vice_captain`, and 15 `players` with `id` and
`selling_price`). For frontend development, `cd frontend && npm run dev` proxies `/api` to
the running Compose backend. Run `make down` when you want work and schedule checks to stop.

For signed-in team reads and approved applies, run `make fpl-login` on macOS. It prints the
FPL DevTools console command, imports the copied `oidc.user` JSON from the clipboard, verifies
the refresh token and stores only the rotated token in the private credential file
`~/.config/fpl-agent/refresh-token` (or `FPL_CREDENTIAL_FILE`), which it creates with a 0700
directory and a 0600 file. It also deletes the retired Keychain item once. The login command and Compose backend share that one file and its lock file (ADR 0007). The signed-in account supplies the team id
from `/api/me/`; `FPL_TEAM_ID` is only an optional override.

## Claude Code and Codex subscriptions

The backend image includes both CLIs. On the host, install Claude Code and Codex, then sign in
to Codex with ChatGPT and file-based credential storage:

```sh
codex -c 'cli_auth_credentials_store="file"' login
make llm-login
```

Run `make llm-login` in a private terminal. It starts `claude setup-token` and asks you to
authorize it in your browser, then paste the resulting token at a hidden prompt. It saves the
Claude token and seeds a separate Codex home from `~/.codex/auth.json`. The files live under
the external `FPL_CREDENTIAL_DIR` from your Compose configuration (usually
`~/.config/fpl-agent`), with mode 0600. The final check passes when at least one provider answers and the other is
only at its usage limit (its sign-in is saved and works again after the reset); it fails when
no provider answers or a sign-in is missing or rejected. Codex refreshes its app copy in place. If a copied Codex
session fails to refresh because its token was already rotated, sign in directly to the app
home on the host using your actual credential directory:

```sh
CODEX_HOME="/absolute/path/to/credential-dir/codex" codex -c 'cli_auth_credentials_store="file"' login
```

The setup command verifies both subscriptions with a short prompt from inside Compose. To repeat
that live check, run `make llm-smoke` or use **Settings → AI and Lessons → Check subscriptions**.
Each check spends a small amount of subscription usage. CI uses fake CLIs. See
[ADR 0002](docs/adr/0002-llm-access-through-provider-neutral-router.md).

## Optional odds signal

The optional post-Gameweek odds shadow signal uses [The Odds API](https://the-odds-api.com/).
Create a free account and API key, then run `make odds-key` to save it securely at
`~/.config/fpl-agent/odds-api-key` (0600). The key is never stored in this repository or `.env`.
Docker reads that file from the shared `FPL_CREDENTIAL_DIR`; restart the app after adding the key.
Without the file, Runs continue normally and log that odds are disabled. The shadow report
compares implied clean-sheet probability with finished fixture results and the projection's
clean-sheet points term.

## Apply and end-to-end checks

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
in `data/agent.db`. **Start now** in Data fetches the Snapshot and your squad. After Strategy and
Swipes, the Run turns the strategy text into validated solver rules, applies Lessons, optimises
the Plan and checks the explanation against the Snapshot.
When every configured provider needs setup or renewed sign-in to interpret Strategy, the Run
pauses there. Run `make llm-login` in the project folder, then select **Continue with this
Strategy**. If the LLM is unavailable for the Plan explanation, the Plan uses a plain summary.
LLM calls go to Claude Code, then Codex. Change the order in **Settings → AI and Lessons**.
Runs interrupted by a restart resume from their saved checkpoint.

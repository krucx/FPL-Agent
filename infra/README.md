# Docker Compose runtime

> These commands describe the existing stack. [ADR 0009](../docs/adr/0009-single-active-gameweek-workflow.md) defines the Compose-only lifecycle planned in [#150](https://github.com/krucx/FPL-Agent/issues/150).

Four containers: `backend` (API, scheduler and the built page), `prometheus`, `grafana` and
`tempo`. Everything binds to loopback. See [ADR 0008](../docs/adr/0008-slim-compose-stack.md).

| What | URL |
| --- | --- |
| The app and `/api/health` | http://127.0.0.1:8080 |
| Grafana (dashboards, traces) | http://localhost:3001 |
| Prometheus | http://localhost:9092 |
| Tempo (API only) | http://localhost:3200 |

Port 8000 stays free for a native run (`fpl-agent serve`).

Maintainers can start Phoenix separately at http://127.0.0.1:6006 with
`docker compose --profile evaluation up -d phoenix`. Its experiment store is the
`phoenix_data` named volume. See the [evaluation guide](../evals/README.md#compare-prompt-versions)
for launch, comparison, and cleanup.

## First run

1. Install Docker Desktop and `terminal-notifier` (`brew install terminal-notifier`).
2. Create the data directory: `mkdir -p "$HOME/Library/Application Support/FPL-Agent/data"`.
3. `cp .env.example .env`, set `FPL_DATA_DIR` and `FPL_CREDENTIAL_DIR` to absolute paths (the
   credential directory is `~/.config/fpl-agent`) and `FPL_UID` and `FPL_GID` to `id -u` and
   `id -g`. Never commit `.env`.
4. `make fpl-login` imports the FPL refresh token from the FPL website DevTools clipboard into
   `~/.config/fpl-agent/refresh-token` (0600). Compose bind-mounts the directory, so the host and
   the container share the file and its lock. Never keep a second copy: FPL rotates the token on
   every use. Without it the app still starts and reports that sign-in is needed.
5. `make up`, then open http://127.0.0.1:8080. `make down` stops everything.
6. Optional, for macOS notifications, in a terminal:
   `FPL_DATA_DIR="$HOME/Library/Application Support/FPL-Agent/data" python3 infra/notify-host.py`.
   For automatic startup copy `infra/launchd/com.krucx.fpl-agent-notifications.plist` to
   `~/Library/LaunchAgents/`, replace its two path placeholders and run
   `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.krucx.fpl-agent-notifications.plist`
   (remove with `launchctl bootout gui/$(id -u)/com.krucx.fpl-agent-notifications`).

The app defaults to dry-run; real FPL writes need the Settings confirmation.

## Operations

- **Metrics:** Prometheus scrapes `backend:8000/metrics`. Grafana provisions **FPL Runs**,
  **FPL LLM Cost** and **FPL Agent Health** from `infra/grafana/dashboards/`. Cost is estimated only
  when `FPL_LLM_INPUT_COST_PER_MILLION` and `FPL_LLM_OUTPUT_COST_PER_MILLION` are set; zero is the
  default. Labels are finite (stage, provider, status, kind, result).
- **Traces:** the backend sends OTLP/HTTP to `tempo:4318`. LLM calls are `llm.call` spans with
  `llm.model`, `llm.prompt_name`, `llm.prompt_version`, token counts, `llm.cost` and
  `llm.latency_s`. In Grafana open Explore, pick Tempo and search for service `fpl-agent`, or use a
  Run's Trace link in the Workflow's saved Runs. Prompts, responses, credentials and player data are never attached.
- **Upgrade:** `git pull`, then `make up` rebuilds the image. `/data` survives.
- **Backup:** `make down`, then archive `FPL_DATA_DIR`. Prometheus, Tempo and Grafana data live in
  named volumes and can be dropped safely; they only hold telemetry.
- **Troubleshooting:** `docker compose ps`, `docker compose logs backend`, `docker compose config`.
  Check that the credential directory is readable and writable by `FPL_UID`.
- **Langfuse:** removed (ADR 0008). Old Langfuse volumes can be deleted with
  `docker volume ls | grep langfuse`.

## Local launchd mode

`infra/launchd/com.krucx.fpl-agent.plist` runs the app natively with the same credential file and
direct `terminal-notifier` notifications. Copy it to `~/Library/LaunchAgents/`, update its checkout
and data paths, then `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.krucx.fpl-agent.plist`.
Remove with `launchctl bootout gui/$(id -u)/com.krucx.fpl-agent`. It is an alternative; Compose does
not replace or stop it.

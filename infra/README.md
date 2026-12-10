# Docker Compose runtime

Docker Compose runs the app, scheduler and workers. Start and stop the stack manually.
Work continues if you close or minimize the browser. See [ADR 0009](../docs/adr/0009-single-active-gameweek-workflow.md).

Four containers: `backend` (API, scheduler and the built page), `prometheus`, `grafana` and
`tempo`. Everything binds to loopback. See [ADR 0008](../docs/adr/0008-slim-compose-stack.md).

| What | URL |
| --- | --- |
| The app and `/api/health` | http://127.0.0.1:8080 |
| Grafana (dashboards, traces) | http://localhost:3001 |
| Prometheus | http://localhost:9092 |
| Tempo (API only) | http://localhost:3200 |

Maintainers can start Phoenix separately at http://127.0.0.1:6006 with
`docker compose --profile evaluation up -d phoenix`. Its experiment store is the
`phoenix_data` named volume. See the [evaluation guide](../evals/README.md#compare-prompt-versions)
for launch, comparison, and cleanup.

## First run

1. Install Docker Desktop.
2. Create the data directory: `mkdir -p "$HOME/Library/Application Support/FPL-Agent/data"`.
3. `cp .env.example .env`, set `FPL_DATA_DIR` and `FPL_CREDENTIAL_DIR` to absolute paths (the
   credential directory is `~/.config/fpl-agent`) and `FPL_UID` and `FPL_GID` to `id -u` and
   `id -g`. Never commit `.env`.
4. `make fpl-login` imports the FPL refresh token from the FPL website DevTools clipboard into
   `~/.config/fpl-agent/refresh-token` (0600). Compose bind-mounts the directory, so the host and
   the container share the file and its lock. Never keep a second copy: FPL rotates the token on
   every use. Without it the app still starts and reports that sign-in is needed.
5. `make up`, then open http://127.0.0.1:8080. `make down` stops everything.

The app defaults to dry-run; real FPL writes need the Settings confirmation.

## Start and stop

- Run `make up` to build and start the four services. Open http://127.0.0.1:8080.
- Run `make down` to stop the app, scheduler, workers and optional evaluation profile. The
  backend has a 15-second Compose stop deadline and saves Run state at checkpoint boundaries
  throughout execution. The data directory and named volumes survive.
- On the next `make up`, eligible work resumes from its saved checkpoint. If the scheduled
  recommendation time passed while Compose was stopped and the Gameweek is still open, the
  app offers **Start now**.

## Operations

- **Metrics:** Prometheus scrapes `backend:8000/metrics`. Grafana provisions **FPL Runs**,
  **FPL LLM Cost**, **FPL Agent Health**, and **FPL Agent Performance** from
  `infra/grafana/dashboards/`. The [performance baseline](../docs/performance.md) explains the
  API and frontend timing panels. Cost is estimated when `FPL_LLM_INPUT_COST_PER_MILLION` and
  `FPL_LLM_OUTPUT_COST_PER_MILLION` are set and defaults to zero. Metric labels are bounded.
- **Traces:** the backend sends OTLP/HTTP to `tempo:4318`. LLM calls are `llm.call` spans with
  `llm.model`, `llm.prompt_name`, `llm.prompt_version`, token counts, `llm.cost` and
  `llm.latency_s`. In Grafana open Explore, pick Tempo and search for service `fpl-agent`, or use a
  Run's Trace link in the Workflow's saved Runs. A reply refused by the data checks has the rules it
  broke on its `grounding.validate` span (`grounding.rules`); the full messages quote the reply, so
  they are saved only in the app's data (`curation.rejected` at `GET /api/runs/{run_id}/player-dataset`
  and `narrative.retry.rejected` in the Retrospective). Prompts, responses, credentials and player
  data are never attached.
- **Upgrade:** `git pull`, then `make up` rebuilds the image. `/data` survives.
  Run `make down` first and follow the one-time migration below if you used LaunchAgents. Keep
  the same `FPL_DATA_DIR` and `FPL_CREDENTIAL_DIR` in `.env` to retain Runs, settings and credentials.
- **Backup:** `make down`, then archive `FPL_DATA_DIR`. Prometheus, Tempo and Grafana data live in
  named volumes and can be dropped safely; they only hold telemetry.
- **Troubleshooting:** `docker compose ps`, `docker compose logs backend`, `docker compose config`.
  Check that the credential directory is readable and writable by `FPL_UID`.
- **Langfuse:** removed (ADR 0008). Old Langfuse volumes can be deleted with
  `docker volume ls | grep langfuse`.

## Migrate a previously installed Mac

Before starting the upgraded stack, unload and remove any FPL-Agent LaunchAgents you previously
installed. Run these commands from the account that installed them:

```sh
for label in com.krucx.fpl-agent com.krucx.fpl-agent-notifications com.krucx.fpl-preview; do
  launchctl bootout "gui/$(id -u)/$label"  # An absent agent may report an error.
  rm -f "$HOME/Library/LaunchAgents/$label.plist"
done
```

If you used another label for a custom app or preview LaunchAgent, unload it and remove its
plist as well. Stop any foreground `notify-host.py` or native `fpl-agent serve` process from its
original terminal with Control-C. Previous macOS notifications are retired. Keep the credential
directory and the entire data directory for the upgraded stack.

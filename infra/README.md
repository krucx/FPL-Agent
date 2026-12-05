# Docker Compose runtime

Docker Compose runs the backend with its scheduler, the static frontend, OpenTelemetry Collector,
Prometheus, Grafana and the existing local Langfuse stack. The frontend is at
`http://localhost:8080`, the backend health endpoint at `http://localhost:8002/api/health`,
Prometheus at `http://localhost:9092`, Grafana at `http://localhost:3001`, and Langfuse at
`http://localhost:3000`. Ports bind to loopback. These defaults leave the owner's existing
local app on port 8000 alone.

## First run

1. Install Docker Desktop and `terminal-notifier` (`brew install terminal-notifier`).
2. Create an external data directory:

   ```sh
   mkdir -p "$HOME/Library/Application Support/FPL-Agent/data"
   chmod 700 "$HOME/Library/Application Support/FPL-Agent"
   ```

3. Copy `.env.example` to `.env`, set `FPL_DATA_DIR` and `FPL_CREDENTIAL_DIR` to absolute
   paths (the credential directory is `~/.config/fpl-agent`, created by the login command), and set `FPL_UID` and `FPL_GID` to the output of `id -u` and `id -g`. Keep `.env` out of
   version control. Create Langfuse's local service credentials with `./infra/langfuse/init.sh`.
4. Import the FPL refresh token from the FPL website DevTools clipboard:

   ```sh
   make fpl-login
   ```

   The login command validates and rotates the token. It creates `~/.config/fpl-agent` (0700)
   and `refresh-token` (0600) if missing, stores only the refresh token there and deletes the
   retired Keychain item. Compose bind-mounts the directory, not the single file, so the host
   app and the container share the file, its `refresh-token.lock` and atomic replaces. Never
   keep a second copy: FPL rotates the token on every use.
5. Run `make up` once. The first startup uses the clearly marked example Langfuse keys so the
   whole stack can start; open `http://localhost:3000`, create a Langfuse project and API keys,
   then update `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_AUTH_B64` in `.env`.
   The latter is the base64 encoding of `public-key:secret-key` (`printf '%s' "$LANGFUSE_PUBLIC_KEY:$LANGFUSE_SECRET_KEY" | base64`).
   Restart the backend and collector with `docker compose -f compose.yaml restart backend
   otel-collector` to apply the real keys. `make up` then runs the complete stack in one command.
6. Start the host notification consumer in a terminal:

   ```sh
   FPL_DATA_DIR="$HOME/Library/Application Support/FPL-Agent/data" python3 infra/notify-host.py
   ```

   Install `terminal-notifier` first. For automatic startup, copy
   `infra/launchd/com.krucx.fpl-agent-notifications.plist` to
   `~/Library/LaunchAgents/com.krucx.fpl-agent-notifications.plist`, replace its two path
   placeholders, then run `launchctl bootstrap gui/$(id -u)
   ~/Library/LaunchAgents/com.krucx.fpl-agent-notifications.plist`. Remove it with
   `launchctl bootout gui/$(id -u)/com.krucx.fpl-agent-notifications` and delete the copied plist.
   The helper polls the shared data directory and invokes macOS notifications; clicking one opens
   the review URL. Foreground mode stops with Control-C.
7. Stop the stack with `make down`. The app defaults to dry-run. The Settings confirmation
   is required to enable real FPL writes. Do not run the old app and Compose backend on port
   8000 at the same time; Compose publishes its backend at 8002 and frontend at 8080.

## Operations

- **Scheduler:** the backend container runs the existing scheduler. Its main Run and re-check
  use the same FPL deadline timing as local mode.
- **Metrics:** OTLP metrics go to the local collector, then Prometheus. Grafana provisions the
  FPL Runs, FPL LLM Cost and FPL Agent Health dashboards from `infra/grafana/dashboards/`.
  Cost is estimated only when per-million input/output rates are configured; zero is the default.
  Metrics use only finite stage/provider/status/kind/result dimensions and numeric values.
- **Traces:** the collector forwards traces to the Langfuse project. Prompts, model responses,
  credentials and player data must not be attached to telemetry.
- **Upgrade:** `git pull` the intended release/branch, then `make up` to rebuild the local images.
  The `/data` bind mount survives container replacement.
- **Backup:** stop the app with `make down`, then archive the `FPL_DATA_DIR` directory. It
  contains SQLite state, snapshots, approvals and the image cache. Langfuse has its own named
  database/object-store volumes; back them up with Docker volume backup procedures separately.
- **Troubleshooting:** `docker compose -f compose.yaml ps`, `docker compose -f compose.yaml logs
  backend`, and `docker compose -f compose.yaml config` are useful checks. Confirm that the
  external token file is readable/writable by the container UID, `LANGFUSE_AUTH_B64` matches
  the two project keys, and the host helper is polling the same `FPL_DATA_DIR`.

## Local launchd mode

The existing `infra/launchd/com.krucx.fpl-agent.plist` remains available for native local mode.
It uses the same credential file as Compose and direct `terminal-notifier` notifications. Install it by copying
`infra/launchd/com.krucx.fpl-agent.plist` to `~/Library/LaunchAgents/`, updating its checkout and
data paths, then running `launchctl bootstrap gui/$(id -u)
~/Library/LaunchAgents/com.krucx.fpl-agent.plist`. Remove it with
`launchctl bootout gui/$(id -u)/com.krucx.fpl-agent` and delete the copied plist. The native mode
is an alternative; Compose does not replace or stop a running local service.

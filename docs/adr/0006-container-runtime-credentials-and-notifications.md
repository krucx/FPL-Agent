# ADR 0006: Container runtime credentials and notifications

> The original decision is preserved below. [ADR 0009](0009-single-active-gameweek-workflow.md) supersedes the runtime and notification decisions for the planned consolidated workflow.

- **Status:** accepted; the credential decisions are superseded by ADR 0007 and the telemetry decision by ADR 0008
- **Date:** 2026-12-05
- **Context:** the full application runs in Docker Compose, whose containers cannot access the
  macOS Keychain or post native macOS notifications. FPL refresh tokens and notification content
  must stay outside images and source control. Application data and the photo cache must survive
  container replacement.

## Decision

- In native local mode, keep direct `terminal-notifier` delivery.
- In Compose, select `SecretFileTokenStore` through `FPL_CREDENTIAL_FILE`. The token file is
  created outside the repository, mounted into the backend, mode `0600`, and updated when FPL
  rotates the refresh token. It is a runtime bind mount, never a build argument or image layer.
- In Compose, the backend writes notification messages to `/data/notifications`. A small
  host-side consumer reads the shared data directory and calls `terminal-notifier`; clicking a
  notification opens the review URL. The consumer is a manually started foreground helper,
  stopped with Control-C. The old launchd app agent remains an alternative for fully native mode.
- `FPL_DATA_DIR` is an external host directory bind-mounted at `/data`. It holds the database,
  Snapshots, approvals, settings, image cache and queued notifications. Prometheus and Grafana
  retain their own named volumes.
- Compose binds published ports to `127.0.0.1`; live writes remain disabled by default. Enabling
  them continues to require the existing Settings confirmation.
- (Superseded by ADR 0008: traces go to Tempo, Prometheus scrapes the backend.) Operational metrics contain
  only numeric measurements and bounded labels such as stage, provider, outcome, kind and cache
  result. Prompts, responses, credentials and player data are excluded.

## Consequences

The user must protect the external credential file, `.env`, and data directory with filesystem
permissions and back them up deliberately. Compose mode requires the host notification helper to
be running if macOS notifications are wanted; missing helper delivery cannot affect Plan creation
or approval. Local launchd mode remains supported and unchanged.

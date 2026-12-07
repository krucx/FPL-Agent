# Repository guidance for coding agents

This is the one authoritative steering file. `CLAUDE.md` only points here. Skills live in
`.claude/skills/` (`.agents/skills` is a symlink to it).

## What this is

A personal FPL (Fantasy Premier League) agent that runs on the owner's Mac: it prepares a
recommendation before each GW deadline, reminds the owner, applies the approved changes, and
learns from a retrospective. The baseline requirements are in
[docs/requirement-spec/fpl-agent-spec.md](docs/requirement-spec/fpl-agent-spec.md). Approved requirements for the planned Gameweek
workflow are in
[docs/requirement-spec/gameweek-workflow-v0.1.md](docs/requirement-spec/gameweek-workflow-v0.1.md);
that decision document wins for navigation, workflow order, lifecycle, progress, Apply, evaluation
results, and outcome comparison. ADRs and the glossary record the related hard-to-reverse choices
and domain terms.

## Engineering principles

- **Grounding comes first.** Every number, price, fixture and player in a recommendation comes
  from the current FPL data for that GW, computed by deterministic code. The LLM only
  interprets preferences and explains; it never supplies a fact from its own memory. A
  grounding validator enforces this. Never hard-code season rules (chips, windows, squad
  limits); read them from the FPL API.
- Follow YAGNI, but do not compromise on good UI/UX, performance and maintainability. Prefer
  simple, reusable code over fewer lines.
- No secrets in the repo, logs or traces. The FPL refresh token lives only in
  one private credential file (`~/.config/fpl-agent/refresh-token`, or `FPL_CREDENTIAL_FILE`),
  shared by the native app and the containers under one lock file; never in the Keychain
  (ADR 0007). Notifications use native
  `terminal-notifier` locally or the host-side queue consumer in Compose. See
  [ADR 0006](docs/adr/0006-container-runtime-credentials-and-notifications.md) and
  [ADR 0007](docs/adr/0007-credential-file-is-the-only-token-store.md). All FPL writes
  go through the one isolated applier module.
- Require Plan Approval and a separate explicit Apply confirmation for each FPL write; there is
  no Auto-apply. Record the attempt before writing and resolve it only by FPL read-back
  ([Apply](docs/workflows/apply.md)). Show the hit cost before Approval. Development and evals
  run in dry-run mode.

## Contribution workflow

- Work on a branch and open a pull request. **Never push to `main`, never approve a PR, and
  never merge or enable auto-merge on one**: the owner presses merge. You open the pull
  request, answer review comments and stop.
- Tickets that belong to an `integration/*` branch target that branch; others target `main`.

## Pointers

- Issues are tracked in GitHub Issues on krucx/FPL-Agent, using the `gh` CLI.
  See [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md).
- Triage labels: the five defaults. See [docs/agents/triage-labels.md](docs/agents/triage-labels.md).
- Domain docs are single-context: read [docs/GLOSSARY.md](docs/GLOSSARY.md) and the relevant
  decisions in [docs/adr](docs/adr) when changing domain behaviour. See
  [docs/agents/domain.md](docs/agents/domain.md).
- UI/UX: read [the original UI decisions](docs/requirement-spec/decisions-ui-v0.1.md) and the current [Gameweek workflow decisions](docs/requirement-spec/gameweek-workflow-v0.1.md) before changing screens.
- See [infra/README.md](infra/README.md) for running the current four-service stack. The
  approved design makes Compose the only app runtime and delivers notifications in the app
  ([ADR 0009](docs/adr/0009-single-active-gameweek-workflow.md)). Phoenix is planned as an opt-in
  evaluation profile ([ADR 0010](docs/adr/0010-phoenix-local-evaluation-profile.md)). Operational
  traces go to Tempo and metrics go to Prometheus. Keep prompt text, response text, and player
  data out of operational telemetry.
- Planned layout: `backend/` (Python, FastAPI, LangGraph), `frontend/` (React, Vite,
  TypeScript), `evals/`, `infra/`. See the spec, section 7.

## CI

`.github/workflows/ci.yml` runs the same checks as `make check` on every PR to `main` and every
push to `main` (ubuntu for backend, evals and frontend; macOS only for `infra/`, which needs
`plutil`). No secrets, no live LLM or FPL calls. The one check to require in branch protection
is **`ci`** (it aggregates all jobs; the owner applies the setting). A `v*` tag runs
`.github/workflows/release.yml`: checks, backend wheel, frontend bundle, GitHub Release.

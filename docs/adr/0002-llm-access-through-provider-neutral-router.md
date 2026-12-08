# LLM access through one provider-neutral router, on subscriptions first

All LLM calls go through one router. Backends: Claude Code headless and Codex CLI, both on the owner's existing subscriptions (no per-token billing), plus a generic OpenAI-compatible backend for a hosted free tier, added later and not a priority. We chose this over API keys because the only budget is the owner's subscriptions; the risk is that Anthropic changed how headless subscription use is counted and may change it again, so the router must work with any one backend alone. A per-run call cap (default 12) keeps a run inside subscription limits, and hitting it falls back to a plan with no narrative.

Compose installs pinned releases of both CLIs in the backend image and runs them as the
backend's non-root user. The existing external credential directory acts as a Compose
file-secret mount. The backend reads `claude-oauth-token` on each Claude invocation and sets
`CLAUDE_CODE_OAUTH_TOKEN` only for that child process. The directory bind lets the owner replace
a credential while Compose is running. CLI credentials stay outside Docker build inputs and
Compose environment values. See [ADR 0009](0009-single-active-gameweek-workflow.md) for the
Compose-only runtime.

Codex uses ChatGPT login and a dedicated, writable `codex/` directory under the same bind mount.
The owner can seed its `auth.json` from their host login. Refreshes are written to that app file
and require no host Keychain. The backend invokes both CLIs with tool access disabled for its
text and JSON calls. Settings runs a live check on demand using the same adapters with a
data-free prompt. Only fixed provider status codes leave the check. CI uses fake CLIs.

If every configured provider reports missing setup or expired sign-in while interpreting a
reviewed Strategy, the Run pauses at Strategy. Continuing retries interpretation from its
saved checkpoint. The Plan explanation can still fall back to a deterministic summary.

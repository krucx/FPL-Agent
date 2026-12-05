# ADR 0007: The credential file is the only FPL token store

- **Status:** accepted (supersedes the credential decisions in ADR 0006)
- **Date:** 2026-12-05
- **Context:** FPL rotates the refresh token on every use: each token works once, and replaying a
  spent one is `invalid_grant` and may revoke the whole session. The native app kept its token in
  the macOS Keychain while Compose containers used a mounted file. Two stores meant two copies
  that diverge as soon as either side rotates, and the Keychain cannot be shared with containers
  or locked together with them. Sign-in expired again within hours of each login.

## Decision

- The refresh token lives in exactly one place: `~/.config/fpl-agent/refresh-token`, or
  `FPL_CREDENTIAL_FILE`. The directory is `0700`, the file `0600`.
- The native app and the containers both read and write that file. All refreshes run under a
  cross-process lock on `refresh-token.lock` in the same directory, which re-reads the file inside
  the lock and publishes the new access token and expiry beside it so other processes reuse it.
- Compose bind-mounts the directory (`FPL_CREDENTIAL_DIR`), not the single file, so atomic
  replaces and the lock file are shared with the host.
- `KeychainTokenStore` is removed. `make fpl-login` creates the directory and file when missing,
  stores the rotated token there, and deletes the old Keychain item once so no stale copy remains.
  A missing file reports "run `make fpl-login`".

## Consequences

The token is protected by filesystem permissions, not the Keychain. Existing Keychain users run
`make fpl-login` once. Never copy the file: a second copy goes stale on the next rotation.

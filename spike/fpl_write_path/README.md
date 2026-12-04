# T1 spike: FPL sign-in and write path

Self-contained; no secrets. Run tests: `python3 -m unittest spike.fpl_write_path.tests.test_session`.
Read-only check: `python3 -m spike.fpl_write_path.read_team` (team ID from `FPL_TEAM_ID`, env or `.env`).

## Verdict: NOT PASSED YET (sign-in unproven; blocked on the stored token)

The Keychain item `fpl-agent` / `fpl-oidc-refresh-token` exists (128 chars, two dot-separated parts), but PingOne answers `400 invalid_grant: Failed to decode refresh token`, the same reply a made-up token gets. The stored value is most likely not the `refresh_token` field or was truncated; it is not shown to be expired or revoked. Result: no authenticated read, and no write test, was possible. No FPL write was made.

Recommendation for T10 (#12): do not build it yet. Re-copy the token (see below) and rerun `read_team`; if that read succeeds, propose the no-op write test. If a freshly copied token also fails, the verdict is FAIL and v1 uses the manual checklist.

Re-copy: log in at fantasy.premierleague.com, DevTools console:
`copy(JSON.parse(localStorage.getItem(Object.keys(localStorage).find(k=>k.startsWith('oidc.user:')))).refresh_token)`
then `security add-generic-password -U -s fpl-agent -a fpl-oidc-refresh-token -w` and paste.

## Evidence so far (no credentials used)
- Scripted email/password login is not the method any more: FPL signs in through PingOne OIDC at `account.premierleague.com/as`.
- Usable method: refresh-token grant with the web app's public client id, token copied once from the owner's logged-in browser (`oidc.user:*` in localStorage), kept in the Keychain. It rotates on every exchange, so the code stores the new one before using the access token.
- `GET /api/my-team/{id}/` without a token returns 403, so the endpoint is live and needs the bearer (`X-API-Authorization`).
- The token endpoint answers a bogus refresh token with `400 invalid_grant` (decode failure), so the client id and endpoint are accepted as valid.

## Still to do (needs the owner)
1. Owner re-copies the token (above); run `read_team` (picks, bank, selling prices, chips, free transfers).
2. Writes: FPL's `POST /api/transfers/` and `POST /api/my-team/{id}/` have no known validate-only flag. Proposed safest test, only after the owner's explicit OK: re-post the current picks unchanged (a no-op save) well before a deadline. No write has been made.
3. Fragility: refresh tokens can be rotated or revoked and the browser copy is retired on first use; bot protection on the write endpoints is untested.

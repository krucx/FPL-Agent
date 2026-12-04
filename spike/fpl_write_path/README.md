# T1 spike: FPL sign-in and write path

Self-contained; no secrets. Run tests: `python3 -m unittest spike.fpl_write_path.tests.test_session`.
Read-only check: `python3 -m spike.fpl_write_path.read_team` (team ID from `FPL_TEAM_ID`, env or `.env`).

## Verdict: FAIL for sign-in (no write test possible)

After the owner re-copied the token into Keychain item `fpl-agent` / `fpl-oidc-refresh-token`, the refresh-token exchange still returns `400 invalid_grant: Failed to decode refresh token`, the same reply a made-up token gets. The stored value has the same shape as before (128 chars, parts of 42 and 85), so it is either the same value or the wrong field; it is not shown to be expired or revoked. Result: no authenticated read of the team and no write test; no FPL write was made.

Recommendation for T10 (#12): do not build it on this evidence. v1 ships the manual checklist as its apply (ADR 0003). Reopen only if someone finds a working token source (for example capturing the token request the FPL web app itself sends, to see what the real refresh token and client look like), then rerun `read_team` and, with the owner's OK, the single no-op picks re-post.

## Evidence so far (no credentials used)
- Scripted email/password login is not the method any more: FPL signs in through PingOne OIDC at `account.premierleague.com/as`.
- Usable method: refresh-token grant with the web app's public client id, token copied once from the owner's logged-in browser (`oidc.user:*` in localStorage), kept in the Keychain. It rotates on every exchange, so the code stores the new one before using the access token.
- `GET /api/my-team/{id}/` without a token returns 403, so the endpoint is live and needs the bearer (`X-API-Authorization`).
- The token endpoint answers a bogus refresh token with `400 invalid_grant` (decode failure), so the client id and endpoint are accepted as valid.

## Fragility (from what was observed)
- The only sign-in route found is an OIDC refresh token from the owner's browser, which rotates on use and can be revoked; this is a manual, brittle step that cannot be scripted from email and password.
- Bot protection on the write endpoints was never reached, so it is untested.

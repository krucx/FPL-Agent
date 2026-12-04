# T1 spike: FPL sign-in and write path

Self-contained; no secrets. Run tests: `python3 -m unittest spike.fpl_write_path.tests.test_session`.
Read-only check: `python3 -m spike.fpl_write_path.read_team` (team ID from `FPL_TEAM_ID`, env or `.env`).

## Verdict: FAIL for sign-in (no write test possible)

After the owner re-copied the token into Keychain item `fpl-agent` / `fpl-oidc-refresh-token`, the refresh-token exchange still returns `400 invalid_grant: Failed to decode refresh token`, the same reply a made-up token gets. The stored value has the same shape as before (128 chars, parts of 42 and 85), so it is either the same value or the wrong field; it is not shown to be expired or revoked. Result: no authenticated read of the team and no write test; no FPL write was made.

Recommendation for T10 (#12): do not build it on this evidence. v1 ships the manual checklist as its apply (ADR 0003). Reopen only if someone finds a working token source (for example capturing the token request the FPL web app itself sends, to see what the real refresh token and client look like), then rerun `read_team` and, with the owner's OK, the single no-op picks re-post.

## Retry with token from .env (also FAIL)

The owner pasted a different, longer token (945 chars, 3 dot-separated parts) as `FPL_OIDC_REFRESH_TOKEN` in `.env`; `DotenvFallbackStore` reads it once, then moves the rotated token to the Keychain and removes the line. PingOne again returned `400 invalid_grant: Failed to decode refresh token`. Still unexplained: a possible cause is that the token was issued to a different OIDC client than the id hard-coded here (the web app's localStorage key is `oidc.user:<authority>:<client_id>`, so its key name shows the real client id and is not secret). Nothing was written to FPL.

## Retry with the owner's real OIDC client id (also FAIL)

The owner's localStorage key `oidc.user:https://account.premierleague.com/as:bfcbaf69-aade-4c1b-8f00-c1cb8a193030` shows the real client id is `bfcbaf69-...`, not the `1f243d70-...` copied from a third-party project. It is now configurable (`FPL_OIDC_CLIENT_ID`, `FPL_OIDC_AUTHORITY`, with these defaults) and the token endpoint is discovered from `<authority>/.well-known/openid-configuration` (it is `https://account.premierleague.com/as/token`, same as before). Retrying with the `.env` token still gave `400 invalid_grant: Failed to decode refresh token`. Observation: that token has 3 dot-separated parts of 42, 632 and 269 chars, which is the shape of a signed JWT (an id or access token), so the value pasted may not be the `refresh_token` field. Nothing was written to FPL. The `.env` token line was removed afterwards.

## Evidence so far (no credentials used)
- Scripted email/password login is not the method any more: FPL signs in through PingOne OIDC at `account.premierleague.com/as`.
- Usable method: refresh-token grant with the web app's public client id, token copied once from the owner's logged-in browser (`oidc.user:*` in localStorage), kept in the Keychain. It rotates on every exchange, so the code stores the new one before using the access token.
- `GET /api/my-team/{id}/` without a token returns 403, so the endpoint is live and needs the bearer (`X-API-Authorization`).
- The token endpoint answers a bogus refresh token with `400 invalid_grant` (decode failure), so the client id and endpoint are accepted as valid.

## Fragility (from what was observed)
- The only sign-in route found is an OIDC refresh token from the owner's browser, which rotates on use and can be revoked; this is a manual, brittle step that cannot be scripted from email and password.
- Bot protection on the write endpoints was never reached, so it is untested.

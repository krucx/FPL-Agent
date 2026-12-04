# T1 spike: FPL sign-in and write path

Self-contained; no secrets. Run tests: `python3 -m unittest spike.fpl_write_path.tests.test_session`.
Read-only check: `python3 -m spike.fpl_write_path.read_team` (team ID from `FPL_TEAM_ID`, env or `.env`).

## Verdict: PASS for sign-in and read; write path NOT tested (no OK given)

The earlier FAILs were a wrong input, not a closed door: the token must be the `refresh_token` field of the browser's `oidc.user:<authority>:<client_id>` localStorage JSON (about 1000 chars, JWT-like, not the short value tried first), with the web app's own client id `bfcbaf69-aade-4c1b-8f00-c1cb8a193030`. With that, the exchange works, the rotated token is stored in the Keychain, and `GET /api/my-team/{id}/` returned the real team: 15 picks, bank, value, free transfers, chips and selling prices. A later run signed in from the Keychain alone, so the session survives between runs.

Write path: the single proposed test was a no-op POST of the unchanged 15 picks to `/api/my-team/{id}/` (body built by `picks.picks_payload`, unit-tested). Tech Lead never replied OK, so under the no-write-without-OK rule it was not sent. Transfers (`POST /api/transfers/`) have no validate-only mode and were not touched. No FPL write was made.

Fragility: the only way in is a refresh token copied by hand from a logged-in browser once; it rotates on every use, so losing the Keychain copy, or the owner logging in elsewhere and superseding it, means pasting a new one. Tokens can be revoked. Bot protection on the write endpoints is unknown.

Recommendation for T10 (#12): build it, but behind its own gate: its first step is the owner-approved no-op picks re-post; if that is rejected (403, bot protection), fall back to the manual checklist. It also needs a "re-paste token" path in the UI.

## Evidence so far (no credentials used)
- Scripted email/password login is not the method any more: FPL signs in through PingOne OIDC at `account.premierleague.com/as`.
- Usable method: refresh-token grant with the web app's public client id, token copied once from the owner's logged-in browser (`oidc.user:*` in localStorage), kept in the Keychain. It rotates on every exchange, so the code stores the new one before using the access token.
- `GET /api/my-team/{id}/` without a token returns 403, so the endpoint is live and needs the bearer (`X-API-Authorization`).
- The token endpoint answers a bogus refresh token with `400 invalid_grant` (decode failure), so the client id and endpoint are accepted as valid.

## Fragility (from what was observed)
- The only sign-in route found is an OIDC refresh token from the owner's browser, which rotates on use and can be revoked; this is a manual, brittle step that cannot be scripted from email and password.
- Bot protection on the write endpoints was never reached, so it is untested.

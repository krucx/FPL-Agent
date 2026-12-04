# T1 spike: FPL sign-in and write path

Self-contained; no secrets. Run tests: `python3 -m unittest spike.fpl_write_path.tests.test_session`.
Read-only check: `python3 -m spike.fpl_write_path.read_team` (team ID from `FPL_TEAM_ID`, env or `.env`).

## Verdict: PASS (sign-in, read and write path)

Earlier attempts failed on a wrong input, not a closed door: the token must be the `refresh_token` field of the browser's `oidc.user:<authority>:<client_id>` localStorage JSON (about 1000 chars, JWT-like), used with the web app's own client id `bfcbaf69-aade-4c1b-8f00-c1cb8a193030` (configurable). With that, the exchange works, the rotated token is stored in the Keychain, and `GET /api/my-team/{id}/` returned the real team (15 picks, bank, value, free transfers, chips, selling prices). Later runs signed in from the Keychain alone. The Keychain (service `fpl-agent`, account `fpl-oidc-refresh-token`) is the only token source; re-importing a token is left to a future `make fpl-login` (ticket #12).

Write path (owner-approved, run 2026-12-04 ~07:58Z, `noop_write.py`): `POST /api/my-team/6309720/` with `{"chip": null, "picks": [15 current picks, each element/position/is_captain/is_vice_captain]}` and header `X-API-Authorization: Bearer <access token>`. FPL answered **202 Accepted**. Reading `my-team` before and after and diffing picks (XI, bench order, captain, vice) and transfers (bank, value, free transfers): **identical**. The script refuses to write if the GW14 deadline (2026-12-05 11:00Z) has passed or the picks differ from the approved ones. No bot protection or extra header was needed beyond the bearer token and a browser User-Agent. `POST /api/transfers/` has no validate-only mode and was not touched; no other write was made.

Fragility: the only way in is a refresh token copied by hand once from a logged-in browser; it rotates on every use, so losing the Keychain copy, or the owner signing in elsewhere and superseding it, means pasting a new one. Tokens can be revoked.

Recommendation for T10 (#12): build it. Sign-in, read and the picks write all work through the website's endpoints. Still unproven: transfers (no safe dry step) and chip plays, so T10 must read back after every Apply, fall back to the manual checklist on any failure, and provide a "re-paste token" path in the UI.

## Early evidence
- Scripted email/password login is not the method any more: FPL signs in through PingOne OIDC at `account.premierleague.com/as`.
- Usable method: refresh-token grant with the web app's public client id, token copied once from the owner's logged-in browser (`oidc.user:*` in localStorage), kept in the Keychain. It rotates on every exchange, so the code stores the new one before using the access token.
- `GET /api/my-team/{id}/` without a token returns 403, so the endpoint is live and needs the bearer (`X-API-Authorization`).
- The token endpoint answers a bogus refresh token with `400 invalid_grant` (decode failure), so the client id and endpoint are accepted as valid.

## Fragility (from what was observed)
- The only sign-in route found is an OIDC refresh token from the owner's browser, which rotates on use and can be revoked; this is a manual, brittle step that cannot be scripted from email and password.
- Bot protection on the write endpoints was never reached, so it is untested.

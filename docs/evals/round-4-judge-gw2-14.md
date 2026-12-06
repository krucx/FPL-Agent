# Round 4 judge results (GW2–14)

Local-only judge run. Scores range from 0 to 1; each dimension includes the judge's reason.
Generator and judge model identities are recorded for every Gameweek.

| GW | Generator | Judge | Prompt | Mean | Faithfulness (reason) | Clarity (reason) | Tone (reason) | Strategy (reason) |
|---:|---|---|---|---:|---|---|---|---|
| 2 | sonnet | sonnet | explain | 0.75 | 0.80: Players and the arithmetic hold up: 277.6-177.3-4=96.3. Names match the snapshot, but the projections, the 1.0m bank and the free-transfer count aren't verifiable from it. | 0.75: The moves, gains, captaincy and net are laid out cleanly. It never says which move the 4-point hit pays for, or why a '+0.0 projected' move is included. | 0.85: Direct, plain and appropriate for a manager, with no hype or jargon. | 0.60: It buys the locked N.Jackson (id 166) and stays within max_hits 1 and the 6.0 margin. But it spends a hit on a +0.0 move and uses the free transfers despite the bank_transfers preset, without justifying either. |
| 2 | sonnet | sonnet | interpret | 0.93 | 0.93: Locks 15 and 166, DEF formation 3-4, hit margin 6, max 1 hit and horizon 4 all match the strategy. No extra bans or players were added. free_transfer_value 2.0 is presumably from the bank_transfers preset. | 0.92: Fields are consistent and well-typed. Empty lists are explicit and the formation is keyed by position. Only the free_transfer_value 2.0 origin is not self-evident. | 1.00: The settings contain no user-facing language, so there is nothing disrespectful. | 0.88: Both locks, the formation limits, the hit policy and the bank-transfers intent are preserved. The until_gw 18 on player 166 is dropped, but it extends past the horizon, so the lock still holds throughout. |
| 2 | sonnet | sonnet | shortlist-reasons | 0.28 | 0.30: Form values mostly match the snapshot (e.g. 572 form 10, 82 form 7), but some IDs are absent, and 'a status.' is a meaningless fragment. 'Consider starting him' for 113/136/497/357 conflicts with form 0, 0 minutes or illness news. | 0.10: Reasons like 'form 10; a status.' are truncated templates with no useful content. They are repetitive and uninformative. | 0.60: Nothing is rude or pressuring. 'Consider starting him' is soft, though odd given form 0 and 357's illness news. | 0.10: Nothing addresses bank_transfers, the locks on 15 and 166, the 3-4 defender formation, the horizon, or the hit policy. Recommending form-0 players is unjustified. |
| 2 | sonnet | sonnet | retrospective | 0.25 | 0.50: No claims are made, so nothing contradicts the data, but it ignores the available comparison data entirely. | 0.00: All sections (went_well, went_wrong, improve) are empty, so it explains nothing about what happened. | 0.50: Nothing disrespectful, but there is no constructive content to judge. | 0.00: No evaluation of the Plan against the owner's locks, hit policy, horizon, or bank_transfers preset. |
| 3 | sonnet | sonnet | explain | 0.62 | 0.60: Players exist in the snapshot, but the 258.8 vs 210.8 projections and the free-transfer count can't be checked. 48.0 minus the 4-point hit is 44.0, not the stated 44.1. | 0.70: The three swaps, the hit, the captain and the bank are listed plainly. It never says why a bench player (N.Jackson) justifies a transfer, or why Cherki is captain. | 0.80: Concise, neutral and professional, with no hype or jargon. | 0.40: Spending all free transfers plus a hit conflicts with the 'bank_transfers' preset. It stays within max_hits 1 and the hit margin, and it brings in locked N.Jackson, but it doesn't mention the 4-week horizon or the preset. |
| 3 | sonnet | sonnet | interpret | 0.92 | 0.90: Locks 15 and 166, DEF 3-4, margin 6, max_hits 1 and horizon 4 all match the strategy. free_transfer_value 2.0 is not stated, but it plausibly comes from the bank_transfers preset. | 0.90: The fields are consistent and unambiguous, with empty lists for unused options. The reason for free_transfer_value 2.0 isn't visible. | 1.00: The settings contain no user-facing language, so there is nothing disrespectful. | 0.88: Both locks, the formation limits, the hit policy and the bank_transfers intent are preserved. The until_gw 18 limit on player 166 is dropped, but it covers the whole 4-GW horizon (GW15-18), so the effect is minimal. |

## Three most common faults

- Owner strategy is not reflected (3 low score(s)); example: ‘Nothing addresses bank_transfers, the locks on 15 and 166, the 3-4 defender formation, the horizon, or the hit policy. Recommending form-0 players is unjustified.’
- Unsupported or inconsistent facts (2 low score(s)); example: ‘Form values mostly match the snapshot (e.g. 572 form 10, 82 form 7), but some IDs are absent, and 'a status.' is a meaningless fragment. 'Consider starting him' for 113/136/497/357 conflicts with form 0, 0 minutes or illness news.’
- Unclear or uninformative output (2 low score(s)); example: ‘Reasons like 'form 10; a status.' are truncated templates with no useful content. They are repetitive and uninformative.’

## Coverage

- GW3: no judged output for retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW4: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW5: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW6: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW7: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW8: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW9: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW10: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW11: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW12: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.
- GW13: no judged output for explain, interpret, retrospective, shortlist-reasons; judge status: unavailable; error: no provider could answer; continue with no narrative.

## Run limitations

The local Claude Code backend reached its 5-hour usage limit during GW3 and reported a reset at 07:20 Asia/Kolkata. The configured Codex fallback also returned errors with the selected model `sonnet`; a direct backend probe confirmed the Claude usage-limit response. GW14 was not final in FPL history when the batch ran. Re-run the batch after the Claude limit resets and GW14 is final to complete the requested coverage.

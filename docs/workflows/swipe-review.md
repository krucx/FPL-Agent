# Swipe review

## 1. Information sources

The Shortlist is derived from the Run's [Snapshot](../GLOSSARY.md#snapshot), projections, current squad, Preferences, and saved Swipe reactions. It is part of the recommendation Run, not an independent FPL data fetch.

First, code builds the **Player dataset**: one row per player, owned players included, with identity, availability, projected points for each Horizon Gameweek and the projected gain over the owned player he would replace, the last five finished Gameweeks' points, minutes, starts, xG, xA and goals conceded, Horizon fixtures, club goals and clean-sheet rate, the Lesson factor already applied, expert backing (empty until the research step exists), and owned and starting-XI flags. Each column has a plain description for the curation step, which is given the columns, never the rows. The dataset is saved with the Run and can be audited at `GET /api/runs/{run_id}/player-dataset`. The rules are in the card curation spec, `docs/requirement-spec/card-curation-and-retrospective-v0.1.md` (Q1, H1, R2, R4, C1), and ADR 0011, `docs/adr/0011-llm-curates-cards-from-python-query-results.md`.

Then code applies the hard rules and marks each row in or out of the **Candidate pool**, with the reason. A player is out when he is owned, locked, banned (Conviction bet or interpreted Strategy), rejected in an earlier Run this Gameweek, unavailable (FPL status `i`, `s`, `u` or `n`), doubtful with a chance of playing under 75%, unaffordable (price above the bank plus the selling price of the owned player he would replace in his position), or would take his club over FPL's per-club squad limit after that sale. Locked owned players are never sold, so a target whose position holds only locked owned players is out too (`no_sale`).

Until the curation step exists, and whenever it fails later, code picks the cards and labels each **Picked by code**: the top 8 pool players by projected gain (only positive gains), then owned bench players worth starting (fit to play and projected to score next Gameweek), at most 10 cards in total. No position is guaranteed a card, and fewer than 5 cards are shown rather than padding the list. Locked players never appear as cards. Code also provides the read-only query runner the curation step will use: a single `SELECT` (or `WITH ... SELECT`) over an in-memory copy of the dataset in table `players`, refused before it runs if it writes, attaches, uses `PRAGMA` or holds more than one statement, stopped at a 2-second time limit, and capped at 30 rows.

The owner reviews the Shortlist on the Shortlist screen; the workflow accepts reactions through `PUT /api/runs/{run_id}/swipes` and continues with `POST /api/runs/{run_id}/swipes` or `POST /api/runs/{run_id}/continue`. Continuing while cards are unreviewed is a bypass: it needs `{"acknowledged": true}`, and the Plan buys nobody from those cards, because only Accepted or super-liked players can be bought. Changing a Swipe after the Plan exists recomputes the Plan, and owner edits to the earlier Plan are discarded. Owned players never appear as transfer targets; bench-start cards are the only owned-player cards.

## 2. Strategy

Swipe right is [Accept](../GLOSSARY.md#accept): the player may be bought for this Gameweek. Swipe left is [Reject](../GLOSSARY.md#reject): the target is [Banned](../GLOSSARY.md#ban) for this Gameweek. Swipe down is [Skip](../GLOSSARY.md#skip): the player is not bought this Gameweek. [Lock](../GLOSSARY.md#lock) is the Super like action and requires the target in the squad.

**Only Accepted or super-liked players can be bought** (card curation spec R6, A3). Outside a Wildcard or Free Hit the optimiser may buy nobody else, so a Skipped, Rejected or unreviewed player is never bought. Accepting is permission, not an order: code still decides whom to sell and whether to move at all under the [Hit](../GLOSSARY.md#hit) policy, so an accepted defender does not override budget, squad limits or a stronger option. With nobody Accepted or super-liked the Plan makes no transfers and the free transfer rolls. With a Wildcard or Free Hit in the Plan the restriction is lifted (A4): the optimiser may buy from the whole Candidate pool, and accepted cards keep a small preference.

The live refetch before Approval or Apply can rule an accepted player out (A5): if FPL now shows him injured, suspended or doubtful under 75%, or too expensive for the bank plus the sale of an owned player in his position, he is dropped from the Plan with a notice naming him and the reason ("P99 was dropped from your accepted players: ..."), and the Plan is rechecked without him exactly as for any other change. The Plan screen lists the notice under the Plan's changes.

## 3. Memory and reasoning

**Deterministic code** builds the Player dataset, applies the hard rules, picks the cards by projected gain and applies the reactions to the rules before optimisation. **LLM** optionally provides each card's reason using prompt: `shortlist-reasons@v1`; grounding checks validate its player and fact references. Reactions are checkpointed with the Run and persisted to the agent database, so undo or edits send the complete current reaction set. The Run resumes at the Swipe stage without refetching its already checkpointed inputs.

```mermaid
flowchart LR
  A[Recommendation graph shortlist node] --> P[Player dataset saved with the Run]
  P --> Q[Hard rules mark the Candidate pool]
  Q --> R[Code picks at most 10 cards by projected gain]
  R --> B[Grounded candidate reasons; optional LLM]
  B --> C[Interrupt before swipe node]
  C --> D[GET Shortlist; owner sends reactions]
  D --> E[PUT /api/runs/id/swipes]
  E --> F[POST /api/runs/id/swipes or continue]
  F --> G[Resume graph; reactions stored in agent.db checkpoint]
  G --> H[optimise Plan]
```

## 4. Examples

The card payload and test response examples live in [`backend/tests/workflow/test_workflow_api.py`](../../backend/tests/workflow/test_workflow_api.py); the browser's example review data is [`frontend/src/review/fixtures.ts`](../../frontend/src/review/fixtures.ts). Find its trace in Grafana (Tempo) from the Run's History Trace link. Metrics to compare are `fpl_workflow_stage_duration_seconds`, `fpl_llm_calls_total`, and `fpl_grounding_failures_total`, on **FPL Runs**, **FPL LLM Cost**, and **FPL Agent Health** respectively.


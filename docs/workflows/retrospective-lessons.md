# Retrospective and Lessons

A [Retrospective](../GLOSSARY.md#retrospective) is the review of one finished Gameweek. Planning the next Gameweek waits for a pending one ([Recommendation](recommendation.md#2-strategy)). A generated report appears in the [in-app notifications](gameweek-workflow.md#3-progress-and-recovery).

## 1. Information sources

It reads FPL's `/bootstrap-static/`, `/entry/{entry}/event/{gw}/picks/`, `/entry/{entry}/history/`, `/entry/{entry}/transfers/`, `/event/{gw}/live/` and `/fixtures/`, and what the app saved for that Gameweek: the Run's [Plan](../GLOSSARY.md#plan), projections and [Shortlist](../GLOSSARY.md#shortlist) cards, [Swipes](../GLOSSARY.md#swipe), the Run's expert views with their dropped picks (saved with its Player dataset), the Run's rows in the shadow log (`shadow-signals.jsonl`), Approvals (`approvals.jsonl`), verified Apply events (`apply-events.jsonl`), [Lessons](../GLOSSARY.md#lesson) and earlier saved reports (for each expert's season record).

## 2. Strategy

**Eligibility** needs both final results (FPL's `finished` and `data_checked`) and a choice by the owner or the agent that the app recorded, such as a Run's Plan or Strategy override, a Swipe or an Approval. A Plan that was never approved or applied still counts. The season trend and Gameweek points summary also show final FPL scores for Gameweeks with no recorded choices. Those Gameweeks have no review to complete.

**One per Gameweek.** The backend checks on startup and every 15 minutes for final results. A past Gameweek with a pending Retrospective can also be run from its Retrospective stage (`POST /api/retrospectives/{gameweek}`). On upgrade, the backend recalculates older reports from saved Runs and final FPL data. It keeps the original report date and the owner's Done timestamp. If a recalculation fails, the saved report remains available and the next check retries. Recalculation leaves the current Run and its checkpoint alone.

**Generation and review are separate.** A generated report is *to review*; reading it changes nothing. Only **Done** (`POST /api/retrospectives/{gameweek}/done`) records the review. `GET /api/retrospectives/{gameweek}` reports `not_final`, `not_eligible`, `ready`, `generating`, `review` or `done`.

**Choices** compare what the agent recommended, what the owner approved and what the FPL team did (with automatic substitutions undone). The report records the Plan's approval and Apply status. The headline and season trend use the recommended team's projected points for that Gameweek. The starting XI counts once, the captain counts twice (three times with Triple Captain), and the bench counts with Bench Boost. Gameweeks without a Plan have actual points only.

**Net points against the [No-transfer baseline](../GLOSSARY.md#no-transfer-baseline).** Each Run saves its pre-Run squad and transfer state (free transfers, transfers already made, hit per extra transfer, all from FPL). The Plan compared is the approved one, else the recommendation. The baseline keeps the pre-Run squad with the Plan's captain, vice-captain, starting XI and bench order; a player the Plan bought is replaced in that role by the player sold for them, and the report states each such fallback. Bench Boost and Triple Captain carry over; a Wildcard or Free Hit baseline has no Chip. Both are scored on final results with FPL's rules: transfer hits, automatic substitutions in bench order within FPL's formation limits, captaincy passing to the vice-captain, and Chip rules. The report shows both net totals and the signed [Net points delta](../GLOSSARY.md#net-points-delta). The Plan's points are the actual FPL result only when Apply was verified and FPL still matches the Plan; otherwise they are labelled a replay. Bench Boost bench points, Triple Captain's extra captain points, Wildcard hit savings and Free Hit points against the hold team are shown beside the delta, already part of it. When the saved inputs cannot give a legal baseline (an older Run without its pre-Run squad, missing final data, a Plan that does not start from the saved squad), the comparison shows as unavailable with the reason.

**Your team.** Each player in the final FPL team shows projected points (from the saved Run's Projection for that Gameweek alone) and actual points, whether he started or sat on the bench, and the captain and vice-captain. Transfers made that Gameweek are listed as the player in against the player out, with the points difference. Each player also shows the **best affordable alternative**: the top scorer in his position who was not in the squad, was available at the Deadline (FPL status, with a doubtful player needing at least 75% chance of playing) and cost no more than the bank plus the player's selling price, without breaking the club limit once he is sold. Prices, status and club come from the Snapshot saved for that Gameweek; selling prices and bank come from the Run's saved pre-Run squad. A Gameweek without them shows no alternatives and says why.

**Club and position trends.** For the last five final Gameweeks up to the reviewed one, actual against projected points per club and position (from the saved Lesson evidence), with goals, clean sheets (counted once per Gameweek for the group) and xG from FPL's final stats. A group the owner holds is flagged **cold** when it fell short of its projection in at least three of those Gameweeks and over the window; a group the owner does not hold is flagged **hot** in the mirror case.

**Cards and experts.** The Run that showed the Shortlist (the one with the Plan, else the newest with cards) is scored on final points:

- **Cards by Swipe.** Each card shows its projected points for that Gameweek alone and its actual points, grouped by the owner's Swipe on that Run: super liked, accepted, rejected, skipped, start or no preference for bench cards, and not swiped. Each group shows its card count and its actual against projected total.
- **Curated cards against code's top 8.** From the Run's shadow log rows (spec A9): the curated transfer cards in rank order against code's top 8 by projected gain, each side's points per card, and how many players are in both. Bench cards are left out because code's top 8 are transfer targets only. When the LLM did not curate (the cards say "Picked by code") or the Run has no shadow log rows, the comparison says so.
- **Expert picks.** Every pick the research step returned for the Gameweek, kept or dropped, with the expert, the publisher, why a dropped pick failed its check, and the player's actual points. A pick that named no single FPL player is listed unscored. When research failed, the part shows "No expert input" with the reason.
- **Expert season records.** Per expert (matched by name, as research does), the Gameweeks with picks and, for kept and dropped picks separately, the number of picks and their points per pick, from this report and every earlier saved one. The records are shown only. They never weight experts: research and curation count independent experts the same whatever their record (spec T4). Revisit after about 10 Gameweeks of data.

**Notes are never empty.** Every row of the headline, captain, team, alternatives, transfers, flagged trends, card groups, the curation comparison and kept against dropped expert picks has an id. The LLM (prompt `retrospective-v3`) writes went well, went wrong and to improve, and each note must cite one of those ids; a note without a valid citation fails grounding, like an ungrounded name or number. If the LLM is unavailable or its notes fail, code writes the three largest findings (by points) from the same rows. The report's `narrative.source` is `llm` or `code`. Reports older than version 3 are recalculated on upgrade.

**Lessons** compare final points and the Projection for every player grouped by club and FPL position. The comparison uses the latest saved Run's values for that Gameweek where available. For other players and Gameweeks, the deterministic history replay builds Projections with the information available before each Deadline. On startup the backend fills missing final Gameweeks, including GW1 to GW14 in the rollout and Gameweeks that had no owner choices or Plan. It records the league evidence independently of which reports the owner can review.

A club and position needs three Gameweeks within the last five where the points move in the same direction against the Projection and the underlying numbers agree. For midfielders and forwards, xG plus xA is compared with their pre-Deadline rates over the minutes played. For keepers and defenders, both goals conceded and expected goals conceded must move in the same direction against the group's pre-Deadline expected rate. The adjustment is the combined points difference relative to the Projection for the qualifying Gameweeks, capped at ±15%. It expires six Gameweeks after the latest supporting one, unless fresh evidence renews it.

The Retrospective lists Lessons earned or renewed in the Gameweek with their evidence. Settings lists the saved Lessons and controls their use as a group. Each Lesson has its own switch in the Retrospective, and renewal keeps that choice. Lessons apply without individual approval. The upgrade removes legacy position-only Lessons.

## 3. Memory and reasoning

**Deterministic code** decides eligibility and computes points, projection differences, choices, captain outcome, bench points, Chip outcome, the no-transfer baseline and attribution signals. **The LLM** adds grounded review notes during generation or recalculation. The report saves the prompt version and a hash of the input. Reading a saved report never calls the LLM. Reports and review status live in `retrospectives.json`. Lessons, their evidence and their setting live in `agent.db`.

```mermaid
flowchart LR
  A[Final results and recorded choices] --> B[Deterministic comparison and choices]
  B --> C[Optional grounded narrative]
  C --> D[Save one report, to review]
  J[Final FPL results for all players] --> E[Save club and position Lessons]
  D --> F[Owner selects Done]
  E --> G[Next Recommendation lessons node]
```

## 4. Examples

The comparison, eligibility, restart and review tests are in [`backend/tests/retro`](../../backend/tests/retro), and the browser flow is [`frontend/e2e/retrospective.spec.ts`](../../frontend/e2e/retrospective.spec.ts). Metrics include `fpl_llm_calls_total`, `fpl_llm_input_tokens_total`, `fpl_llm_output_tokens_total`, and `fpl_llm_cost_units_total`; the latter is an estimate and stays zero unless rates are configured. View them on **FPL LLM Cost**. A narrative trace is available through its Run Trace link in Grafana (Tempo); deterministic-only retrospectives may have no LLM call.


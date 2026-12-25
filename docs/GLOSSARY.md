# FPL-Agent

A personal agent that prepares, explains and applies the owner's Fantasy Premier League (FPL) changes before each gameweek deadline, and learns from how each gameweek went.

## Language

### Time

**Gameweek (GW)**:
One round of Premier League fixtures that FPL scores as a unit. Numbered within a season.
_Avoid_: Round, matchday, event

**Deadline**:
The moment FPL locks the owner's team for a Gameweek. Taken from FPL's data, never assumed.

**Gameweek in play**:
The Gameweek whose Deadline has passed and whose final data FPL has not confirmed yet. The owner's team is locked for it, its results do not exist yet, and the Plan is for the Gameweek after it.
_Avoid_: Live round, current week

**Horizon**:
The number of upcoming Gameweeks the agent looks at when judging a change. Default 5.
_Avoid_: Lookahead, window

### Data and numbers

**Run**:
One execution of the recommendation or retrospective process for a Gameweek.
_Avoid_: Job, session

**Snapshot**:
The FPL responses fetched for a Run, with their timestamps and Gameweek number, kept with the owner's team read at the same time. They are read once, at the Data stage, and every later stage and revisit uses them; app views use the current Run's until its Deadline, and fetch live data when there is no such Run. FPL is read again only to compare before Approval and Apply. It is the only source the agent may cite for that Run.
_Avoid_: Cache, dump

**Projection**:
The expected points of a player over the Horizon, computed from Snapshot data by fixed rules.
_Avoid_: Prediction, forecast

**Pull to average**:
How a Projection treats form and points per game, which rest on few matches. Ten average matches are added to the ones behind the figure, so the fewer it has, the closer it goes to the average. The average is what players of the same position and price score this season, in the minutes the player is expected to get. It applies all season, before the early-season prior.
_Avoid_: Shrinkage, regression

**Early-season prior**:
What a player did last season (points per 90 and share of minutes, plus xG and xA per 90 when FPL has them), taken from `history_past` in FPL's own player summary and blended into the Projection while this season's sample is small. Last season's minutes are the size of its sample: the player's rates have 900 minutes of this season's average for his position and price band added to them. A band with fewer than three players takes in the nearest prices. A player with no history gets that average alone. The weight on the prior's rates is `5 / (5 + matches played)`, where matches are the player's own minutes divided by 90. Its share of minutes weighs `1 - matches played by the club / 5`, so from the fifth match only this season says who plays. Its points count in proportion to the minutes now expected, so a player who is not playing gets none. Used only for this; previous seasons are never replayed.
_Avoid_: Baseline, history boost

**Grounding**:
The rule that every player, number and fixture stated to the owner traces to the Snapshot, never to model memory.
_Avoid_: Fact-checking, hallucination check

### Recommendation

**Plan**:
The agent's proposed changes for one Gameweek: transfers, starting XI, bench order, captain, vice-captain and any Chip.
_Avoid_: Recommendation, suggestion, team (for the proposal)

**Bank**:
The money in the owner's FPL team that is not spent on players, as FPL reports it.
_Avoid_: Budget, ITB

**Selling price**:
What FPL pays the owner for a player they sell: the purchase price plus half of any rise, rounded down to £0.1m. It can be lower than the player's current price.
_Avoid_: Value, sell value

**Bank after**:
The Bank once a Plan's transfers are made: Bank plus Selling prices of players sold, minus current prices of players bought. It may go below £0.0m while the owner edits, but a Plan can be approved only at £0.0m or more.
_Avoid_: Remaining budget, ITB after

**Shortlist**:
The 5 to 10 cards shown to the owner for one Gameweek: transfer targets chosen from the Candidate pool, plus owned bench players worth starting. No position is guaranteed a card.
_Avoid_: Watchlist, candidates

**Candidate pool**:
The players who could be bought this Gameweek: available, affordable after a sale, within the club limit, not owned and not banned. Shortlist transfer targets come only from it.
_Avoid_: Shortlist (that is what is shown)

**Player dataset**:
One row of derived facts per player for a Run (projection, recent output, fixtures, club context, Lessons and expert backing), from which the Shortlist is chosen by queries rather than by reading raw FPL data.
_Avoid_: Evidence pack, player table

**Expert view**:
A recent, sourced pick of a player for the coming Gameweek by a named outside expert, with the expert's stated reasons. It counts only when the reasons agree with the Player dataset and at least two independent experts back the player. It informs the Shortlist only and is never a source of FPL facts.
_Avoid_: Tip, rumour

**Swipe**:
The owner's reaction to one Shortlist card. Right is Accept, left is Reject, down is Skip.
_Avoid_: Vote, rating

**Accept**:
A right Swipe: the player may be bought for this Gameweek. Outside a Wildcard or Free Hit, only Accepted or super-liked players can be bought; whether and when is still decided by the Plan and the Hit policy.

**Reject**:
A left Swipe: the player is banned from the Plan for this Gameweek only.

**Skip**:
A down Swipe: no opinion now. The player is not bought this Gameweek (except under a Wildcard or Free Hit) and may appear again in a later one.

**Super like**:
The Swipe gesture that creates a Lock on a transfer target for this Gameweek.

**Lock**:
A requirement that a player is in the squad for the Gameweek (not necessarily in the starting XI). For an owned player it means never sell.
_Avoid_: Force, pin

**Ban**:
A requirement that a player is not in the squad.
_Avoid_: Blacklist, exclude

**Conviction bet**:
A Lock or Ban the owner sets in Preferences, optionally until a given Gameweek. A Reject Swipe is not a Conviction bet.

**Strategy**:
The owner's plain-language description of how they want the agent to approach a Plan. The agent interprets it into bounded planning rules; it is not itself a source of FPL facts.

**Gameweek workflow**:
The ordered path for planning, approving, applying, and reviewing one Gameweek, including a Retrospective after final results.
_Avoid_: Cycle, funnel

**Bypass**:
Moving past Strategy review, Swipes, or a pending Retrospective without finishing it, after the owner acknowledges it. Data and Plan generation cannot be bypassed.
_Avoid_: Skip (a Swipe), override

**Stale stage**:
A later Gameweek workflow stage whose output predates a change to an earlier input, such as a revisited Strategy. It is shown as stale until recomputed.
_Avoid_: Outdated, dirty

**Hit**:
Points deducted for transfers beyond the free ones. The Plan always states its cost. A Hit must clear its cost plus the Hit margin (the owner's, a preset's or the default) plus the **evidence margin**: extra points that fade as Gameweeks are played, because early projections rest on few matches or a prior. The Plan's Hit line states both. The owner's explicit margin stays a floor, `max_hits` is never changed, and a preset or strategy that sets its own margin (Aggressive Hits) replaces the evidence margin.
_Avoid_: Penalty, cost

**Chip**:
A once-per-window special play FPL offers (Wildcard, Free Hit, Bench Boost, Triple Captain, or any the season adds).
_Avoid_: Booster, power-up

**Chip schedule**:
The advisory target Gameweeks for unused Chips, recomputed from the current Snapshot on every Run. A target is provisional when FPL has not published fixtures that far ahead.
_Avoid_: Chip commitment, chip calendar, Chip plan, chip roadmap

### Interface

**Settings**:
One of the app's two main areas. It contains Preferences and app settings.
_Avoid_: Options, config

**Preferences**:
The group within Settings that shapes the Plan: strategy and presets, Conviction bets, formation, hit policy and Horizon.
_Avoid_: Rules (those are what Preferences become after interpretation)

**Players index**:
The searchable list of every player, built from the current Run's Snapshot (or live FPL data without one) and labelled with its Gameweek and time.
_Avoid_: Player cache, player database

### Decisions and learning

**Approval**:
The owner's confirmation of a Plan. A Chip needs its own separate confirmation; Approval does not write to FPL.

**Apply**:
Writing an approved Plan to the owner's FPL team after a separate explicit confirmation, then checking FPL shows exactly that Plan.
_Avoid_: Submit, push

**Retrospective**:
The review of a finished Gameweek comparing what was projected, what the agent recommended and what the owner did with what actually happened. Each finished Gameweek with a recorded choice gets one; it is to review until the owner selects Done.
_Avoid_: Post-mortem, report

**No-transfer baseline**:
A comparison that keeps the pre-Run squad and makes no transfers, while reusing the Plan's captain and bench choices. For a Wildcard or Free Hit Plan, the baseline uses no Chip.
_Avoid_: Hold-team forecast

**Net points delta**:
The Plan's realized Gameweek points minus the no-transfer baseline, using actual FPL scoring and transfer-hit costs.
_Avoid_: Hit-point ratio

**Lesson**:
One of at most eight bounded adjustments to the Projections of a club's players in one position, or in its whole defence or attack (for example Bournemouth midfielders), learnt from how all such players scored against their Projections over recent Gameweeks, and kept only when their underlying numbers agree. Each final Gameweek replaces the set. A Lesson says whom to favour or avoid, and the owner can ignore it.
_Avoid_: Insight, note

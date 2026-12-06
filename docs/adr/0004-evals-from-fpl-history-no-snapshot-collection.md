# Evals use FPL's own history; no snapshot collection for evals

The FPL API only serves the current state, so point-in-time inputs of past Gameweeks can't be recreated. We chose not to build an eval dataset by collecting our own snapshots, and to replay evals from what FPL's history provides (per-gameweek stats, price, ownership, fixtures and final points); no earlier seasons. Availability and news as of the deadline can't be reconstructed, so replays approximate it from who actually played, and eval results are labelled that way. Each Run keeps its own Snapshot for grounding, audit (ADR 0001), and resuming checkpointed work. App views fetch current FPL data directly; a shared latest Snapshot is not a source for UI data.

## Amendment: thin shadow signal log (round 4)

We still do not collect Snapshots to reconstruct past eval inputs. Separately, each live Run may append a compact shadow row for the owner's squad and the Run's shortlisted candidates: `ep_next`, FPL set-piece and penalty order, and the deterministic projection for each Gameweek in the Run's Horizon. This log lives at `data/shadow-signals.jsonl`, is capped at 20,000 player rows (oldest rows are removed), contains no credentials, and is never read by planning. After a Gameweek is final, `fpl-agent shadow-report --gameweek N` joins its rows to FPL's real points and writes a descriptive report under `docs/evals/`; this is measurement, not a reconstructed historical Snapshot or a causal estimate. An injectable fixture-odds provider seam is disabled by default; rows can retain normalized numeric fixture market values (`home_win`, goals over/under, and clean-sheet fields) if a provider is explicitly injected after owner approval; provider metadata and unknown fields are discarded. Odds are excluded from reports until the owner confirms a free source.

## Amendment: previous-season history as a prior (round 4, decision D2)

"No earlier seasons" still holds for replays. One exception: FPL's own `history_past` (previous-season points, minutes and expected stats per player) is fetched for the squad and top candidates, cached, and used only as the early-season prior in projections (see the glossary). It is stored with the Run's Snapshot, so a Run stays auditable. Old seasons are never replayed, and no new source is added.

## Amendment: The Odds API shadow signal

The approved provider is The Odds API, on its free plan. It is enabled only when `~/.config/fpl-agent/odds-api-key` exists; otherwise Runs log that odds are disabled. It captures normalized 1X2 and team-goals-under-0.5 probabilities for the Run Gameweek where available, plus response credit counts, without storing provider metadata or credentials. The post-Gameweek shadow report compares implied clean-sheet probabilities with actual finished fixtures and the projection's clean-sheet points term.

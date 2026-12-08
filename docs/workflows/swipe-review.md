# Swipe review

## 1. Information sources

The Shortlist is derived from the Run's [Snapshot](../GLOSSARY.md#snapshot), projections, current squad, Preferences, and saved Swipe reactions. It is part of the recommendation Run, not an independent FPL data fetch. The owner reviews it on the Shortlist screen; the workflow accepts reactions through `PUT /api/runs/{run_id}/swipes` and continues with `POST /api/runs/{run_id}/swipes` or `POST /api/runs/{run_id}/continue`. Continuing while cards are unreviewed is a bypass: it needs `{"acknowledged": true}`, and the Plan then uses the agent's Shortlist for those cards. Changing a Swipe after the Plan exists recomputes the Plan, and owner edits to the earlier Plan are discarded. Owned players never appear as transfer targets; bench-start cards are the only owned-player cards.

## 2. Strategy

Swipe right is [Accept](../GLOSSARY.md#accept): the target gets a small preference but is not guaranteed a transfer. Swipe left is [Reject](../GLOSSARY.md#reject): the target is [Banned](../GLOSSARY.md#ban) for this Gameweek. Swipe down is [Skip](../GLOSSARY.md#skip): it stays in the normal candidate pool without preference. [Lock](../GLOSSARY.md#lock) is the Super like action and requires the target in the squad. Example: accepting a defender makes it more likely to be considered; it does not override budget, squad limits, or a stronger score.

## 3. Memory and reasoning

**Deterministic code** builds candidate cards from Snapshot projections and applies the reactions to the rules before optimisation. **LLM** optionally provides each card's reason using prompt: `shortlist-reasons@v1`; grounding checks validate its player and fact references. Reactions are checkpointed with the Run and persisted to the agent database, so undo or edits send the complete current reaction set. The Run resumes at the Swipe stage without refetching its already checkpointed inputs.

```mermaid
flowchart LR
  A[Recommendation graph shortlist node] --> B[Grounded candidate reasons; optional LLM]
  B --> C[Interrupt before swipe node]
  C --> D[GET Shortlist; owner sends reactions]
  D --> E[PUT /api/runs/id/swipes]
  E --> F[POST /api/runs/id/swipes or continue]
  F --> G[Resume graph; reactions stored in agent.db checkpoint]
  G --> H[optimise Plan]
```

## 4. Examples

The card payload and test response examples live in [`backend/tests/workflow/test_workflow_api.py`](../../backend/tests/workflow/test_workflow_api.py); the browser's example review data is [`frontend/src/review/fixtures.ts`](../../frontend/src/review/fixtures.ts). Find its trace in Grafana (Tempo) from the Run's History Trace link. Metrics to compare are `fpl_workflow_stage_duration_seconds`, `fpl_llm_calls_total`, and `fpl_grounding_failures_total`, on **FPL Runs**, **FPL LLM Cost**, and **FPL Agent Health** respectively.


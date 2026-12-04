# Recommendation replays

The eval package loads a completed Gameweek from FPL's current-season API history and passes it
to a replay engine. The source keeps `history` from each `element-summary` through the Gameweek
before the replay, reads final points and minutes from `event/{gw}/live`, and deliberately ignores
`history_past`. Availability is labelled approximate and comes from whether the player actually
played in the evaluated Gameweek. It does not load or create audit Snapshots.

```python
from fpl_agent.fpl_client import FplClient
from fpl_evals import load_gameweek_history, run_evaluation

history = load_gameweek_history(FplClient(), gameweek=12, entry_id=6309720)
result = run_evaluation(
    history,
    prompt_version="explain-v1",
    model="claude-sonnet",
    replay=my_dry_run_replay_engine,
    router_factory=my_router_factory,
    call_cap=40,
)
```

The replay engine receives the history bundle and the production `Router`, along with the selected
prompt version and `dry_run=True`. Its LLM calls must go through that Router; the provided router
factory receives the chosen model and call cap. If the Router has an `eval_judge` node, the runner
uses it as a secondary explanation score. The scorer reports realised points, captain result,
chip value, Hit efficiency, grounding and schema results, preference adherence, judge score and
points against the owner's historical outcome. A replay passes only when the output schema is
valid and there are zero ungrounded claims.

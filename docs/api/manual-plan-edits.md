# Manual Plan edits

`POST /api/plans/{plan_id}/edit` accepts one exact edit per request. These payloads apply to the
current proposed Plan and do not invoke the optimiser:

```json
{"lineup": {"out": 123, "in": 456}}
{"bench": [456, 789, 234, 567]}
{"transfer": {"out": 123, "in": 456}}
{"captain": 123}
{"vice_captain": 456}
{"undo": true}
{"reset": true}
```

The endpoint returns the updated Plan using the existing review representation. It includes
`edited_by_owner`, `explanation_scope`, `lineup_limits`, and `squad_role` (`xi`, `bench`, or
`outside`) on review players, plus `grounding_valid` after a manual edit. `explanation_scope` is
`describes_agent_plan` for owner-edited Plans; the agent explanation is not regenerated. An edit
that overrides a saved Conviction bet or Run Swipe includes a warning naming its source and
player; the saved bet/Swipe remains unchanged. Invalid edits return HTTP 422 with a plain `detail`
reason and leave the stored Plan unchanged. The older `{"swap": {"out": ..., "in": ...}}`
payload remains available for compatibility and retains its previous optimiser-backed behavior.

A manual `transfer` can save a Plan with `bank_after < 0`. Squad limits still apply. Approval
returns HTTP 422 with the amount over budget for such a Plan. A `bank_after` of zero satisfies
the budget requirement for Approval.

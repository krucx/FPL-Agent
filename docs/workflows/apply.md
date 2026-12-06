# Apply

> This page describes the existing Apply flow. [Issue #153](https://github.com/krucx/FPL-Agent/issues/153) tracks the [approved separate Approval and Apply flow](gameweek-workflow.md#4-plan-approval-and-apply).

## 1. Information sources

Apply consumes the owner's [Plan](../GLOSSARY.md#plan) at Approval time, the separate chip confirmation if selected, signed-in team identity, and current FPL account data. `POST /api/plans/{plan_id}/approve` records Approval and invokes the configured applier. Compose credentials are supplied through the external secret file described in [ADR 0006](../adr/0006-container-runtime-credentials-and-notifications.md).

## 2. Strategy

Apply is the final execution step: when the configured applier is enabled, it writes only the approved changes and checks FPL's returned team against the approved Plan. The app defaults to dry-run. A chip still requires its own confirmation. Transfer writes remain on the manual checklist until an owner-approved live transfer has been verified by read-back; picks writes are followed by a `my-team` read-back. The app reports the hit cost before the owner approves.

## 3. Memory and reasoning

**Deterministic code only:** the isolated `fpl_agent.applier` module is invoked during Approval, checks dry-run and transfer verification gates, submits supported writes, reads `my-team` back, and compares the result to the approved Plan. The `play_chip` confirmation is stored with Approval. No LLM prompt is used during Apply. Approval and Apply outcomes are recorded for the Review history. If Apply cannot complete safely, use the provided manual checklist; no workflow explanation can substitute for a confirmed write.

```mermaid
flowchart LR
  A[POST /api/plans/id/approve] --> B[Review service records Approval]
  B --> C{Applier configured?}
  C -->|no| D[Return approved Plan]
  C -->|yes| E[Isolated applier checks dry-run and gates]
  E --> F{Write permitted?}
  F -->|no| G[Report no FPL write or manual checklist]
  F -->|yes| H[Submit approved picks and confirmed chip]
  H --> I[Read my-team back from FPL]
  I --> J[Compare actual team with approved Plan]
  J --> K[Store Apply outcome in agent.db]
```

## 4. Examples

The read-back contract and write guards are tested in [`backend/tests/test_applier.py`](../../backend/tests/test_applier.py); the documented request behavior and current verification boundary are in [ADR 0003](../adr/0003-fpl-writes-through-private-endpoints-gated-by-spike.md). Apply outcomes are visible in `GET /api/metrics` as `apply_success_rate`; Grafana dashboards currently show operational Run and LLM metrics, including `fpl_run_total` and `fpl_grounding_failures_total`. The recommendation trace is linked from History when tracing is configured; an Apply span is not currently recorded. Never place account identifiers, credentials, or player data in a trace.


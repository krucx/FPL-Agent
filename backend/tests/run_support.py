"""Finish one Recommendation Run in a data directory, so its Plan can be approved.

Approval and Apply belong to the current completed Run (its durable checkpoint), as in the app.
The Run uses the given Snapshot and `team.json`, a scripted LLM and no network.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "workflow"))

from wf_support import NO_OPINION, reply, router_factory  # noqa: E402

from fpl_agent.shadow import DisabledOddsSource  # noqa: E402
from fpl_agent.snapshot import Snapshot  # noqa: E402
from fpl_agent.workflow.service import WorkflowService, team_file  # noqa: E402
from fpl_agent.workflow.store import AgentStore  # noqa: E402

EXPLANATION = {"summary": "Follow the Plan for this Gameweek.", "risks": []}


def finish_run(data_dir: Path, snapshot: Snapshot, now: Callable[[], datetime]) -> str:
    """The completed Run for the Snapshot's Gameweek; an existing one is kept (a restart)."""
    existing = AgentStore(data_dir / "agent.db").latest_run()
    if existing and existing.status == "done" and existing.gameweek == snapshot.gameweek:
        return existing.run_id
    service = WorkflowService(
        data_dir,
        fetch_snapshot=lambda: snapshot,
        fetch_team=team_file(data_dir / "team.json"),
        fetch_used_chips=lambda: [],
        odds_source=DisabledOddsSource(),
        router_factory=router_factory([reply(NO_OPINION), reply(EXPLANATION)]),
        background=False,
        review_swipes=False,
        review_strategy=False,
        now=now,
    )
    try:
        run_id = service.start_run()
        run = service.store.get_run(run_id)
        assert run is not None and run.status == "done", run and run.failure
        return run_id
    finally:
        service.workflow.close()

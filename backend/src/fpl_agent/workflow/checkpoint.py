"""The durable checkpoint for the current Recommendation Run."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any, Literal, NotRequired, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import ChannelVersions, Checkpoint, CheckpointMetadata
from langgraph.checkpoint.sqlite import SqliteSaver

from fpl_agent.workflow.store import AgentStore, Run, RunInProgress

_MIGRATION = "workflow:single_checkpoint"


UNVERIFIED_APPLY = "Apply is unverified: read the FPL team back first"
ApplyPhase = Literal["approved", "before_write", "incomplete", "verified"]


class ApplyCheckpoint(TypedDict):
    """Approval and Apply for the current Run's Plan (fpl_agent.review.apply).

    approved: the Plan revision and Chip are confirmed; nothing is sent to FPL.
    before_write: a write was confirmed and may have reached FPL; only a read-back resolves it.
    incomplete: FPL was read back and still differs from the approved Plan.
    verified: FPL was read back and matches the approved Plan.
    """

    plan_id: str
    phase: ApplyPhase
    approval: NotRequired[dict[str, Any]]
    checklist_done: NotRequired[list[int]]
    outcome: NotRequired[dict[str, Any]]
    # The Bank after for the last confirmed attempt, also used by restart read-back.
    live_bank_after: NotRequired[int]
    # FPL differences found since an unstarted Approval; it needs a new one.
    stale_reasons: NotRequired[list[str]]


class CurrentCheckpoint(SqliteSaver):
    """Keep LangGraph's SQLite format so existing Runs can resume in place."""

    def migrate(self, superseded_failure: dict[str, Any]) -> None:
        with self.lock, self.conn:
            self.setup()
            self.conn.execute("BEGIN IMMEDIATE")
            if self.conn.execute("SELECT 1 FROM kv WHERE key = ?", (_MIGRATION,)).fetchone():
                return
            latest = self.conn.execute(
                "SELECT run_id FROM runs ORDER BY started_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
            if latest is None:
                return
            # History already identifies the current Run. A legacy scheduler could leave
            # an older Swipe wait behind, even advancing it after a more recent Run began.
            run_id = latest[0]
            self.conn.execute(
                "DELETE FROM checkpoints WHERE rowid NOT IN ("
                "SELECT rowid FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = '' "
                "ORDER BY checkpoint_id DESC LIMIT 1)",
                (run_id,),
            )
            self.conn.execute("UPDATE checkpoints SET parent_checkpoint_id = NULL")
            self.conn.execute(
                "DELETE FROM writes WHERE NOT EXISTS (SELECT 1 FROM checkpoints AS c "
                "WHERE (c.thread_id, c.checkpoint_ns, c.checkpoint_id) = "
                "(writes.thread_id, writes.checkpoint_ns, writes.checkpoint_id))"
            )
            superseded = self.conn.execute(
                "SELECT doc FROM runs WHERE run_id <> ? AND status IN ('running', 'paused')",
                (run_id,),
            ).fetchall()
            for (doc,) in superseded:
                run = Run(**json.loads(doc))
                run.status = "failed"
                run.failure = superseded_failure
                AgentStore.write_run(self.conn, run)
            self.conn.execute("INSERT INTO kv VALUES (?, 'true')", (_MIGRATION,))

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        options = config["configurable"]
        run_id, namespace = options["thread_id"], options["checkpoint_ns"]
        kind, payload = self.serde.dumps_typed(checkpoint)
        with self.lock, self.conn:
            self.setup()
            self.conn.execute("BEGIN IMMEDIATE")
            if initial := options.get("start_run"):
                active = self.conn.execute(
                    "SELECT run_id FROM runs WHERE status IN ('running', 'paused') LIMIT 1"
                ).fetchone()
                if active is not None:
                    raise RunInProgress(active[0])
                if self.conn.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone():
                    raise ValueError("this Run ID is already in history")
                AgentStore.write_run(self.conn, Run(**initial))
                self.conn.execute("INSERT OR IGNORE INTO kv VALUES (?, 'true')", (_MIGRATION,))
            else:
                current = self.conn.execute("SELECT thread_id FROM checkpoints").fetchone()
                if current is None or current[0] != run_id:
                    raise ValueError("this Run no longer has the current checkpoint")
                if updated := options.get("update_run"):
                    AgentStore.write_run(self.conn, Run(**updated))
            self.conn.execute("DELETE FROM writes")
            self.conn.execute("DELETE FROM checkpoints")
            self.conn.execute(
                "INSERT INTO checkpoints VALUES (?, ?, ?, NULL, ?, ?, ?)",
                (run_id, namespace, checkpoint["id"], kind, payload, json.dumps(metadata).encode()),
            )
        return {
            "configurable": {
                "thread_id": run_id,
                "checkpoint_ns": namespace,
                "checkpoint_id": checkpoint["id"],
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        # The graph is serial and uses static pauses. There are no sibling task results
        # or dynamic interrupt values to restore between durable boundaries.
        pass


def start_config(run: Run) -> RunnableConfig:
    return {"configurable": {"thread_id": run.run_id, "start_run": asdict(run)}}

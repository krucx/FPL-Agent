"""Owner actions that take more than a moment report their real steps while they work."""

import pytest

from fpl_agent.actions import ActionBusy, ActionTracker


def test_a_tracked_action_reports_its_current_step_and_completed_steps():
    tracker = ActionTracker()

    with tracker.track("approve", title="Approving the Plan", total=3) as progress:
        progress.step("Checking your team against FPL…")
        progress.step("Saving the approved Plan…")
        running = tracker.get("approve")

    assert running is not None
    assert running["status"] == "running"
    assert running["step"] == "Saving the approved Plan…"
    assert running["completed"] == ["Checking your team against FPL…"]
    assert running["percent"] == 33
    done = tracker.get("approve")
    assert done is not None and done["status"] == "succeeded" and done["percent"] == 100
    assert done["completed"] == ["Checking your team against FPL…", "Saving the approved Plan…"]


def test_a_failed_action_keeps_its_steps_and_says_what_stopped_it():
    tracker = ActionTracker()

    with pytest.raises(RuntimeError):
        with tracker.track("apply", title="Applying", total=2) as progress:
            progress.step("Writing to FPL…")
            raise RuntimeError("FPL did not answer")

    failed = tracker.get("apply")
    assert failed is not None and failed["status"] == "failed"
    assert failed["message"] == "FPL did not answer"
    assert failed["step"] == "Writing to FPL…" and failed["percent"] == 0


def test_the_same_action_cannot_start_twice_while_it_runs():
    tracker = ActionTracker()

    with tracker.track("approve", title="Approving the Plan", total=1):
        with pytest.raises(ActionBusy):
            with tracker.track("approve", title="Approving the Plan", total=1):
                pass
        assert tracker.get("other") is None

    with tracker.track("approve", title="Approving the Plan", total=1):
        pass  # free again once the first one ended


def test_independent_parts_complete_in_any_order_and_the_bar_never_shows_100_early():
    tracker = ActionTracker()

    with tracker.track("llm-check", title="Checking", total=2) as progress:
        progress.step("Waiting for both subscriptions to reply…")
        progress.complete("Codex replied")
        partial = tracker.get("llm-check")
        progress.complete("Claude Code replied")
        both = tracker.get("llm-check")

    assert partial is not None and partial["completed"] == ["Codex replied"]
    assert partial["percent"] == 50
    assert both is not None and both["percent"] == 99

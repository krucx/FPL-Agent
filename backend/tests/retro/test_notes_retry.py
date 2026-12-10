"""Notes written by code because no model answered are retried later, within bounds."""

import json
from datetime import UTC, datetime, timedelta

from retro_support import ENTRY, GW, RECORDED_BOOTSTRAP, final_gameweek, save_run

from fpl_agent.llm.backends import BackendResult, NotLoggedInError, UsageLimitError
from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
from fpl_agent.retro import (
    MAX_NOTE_ATTEMPTS,
    NOTES_RETRY_INTERVAL,
    RETRO_NODE,
    RetrospectiveService,
)

GOOD = {
    "went_well": [{"text": "The headline held up.", "cite": "headline"}],
    "went_wrong": [],
    "improve": [],
}
UNGROUNDED = {
    "went_well": [{"text": "Great week.", "cite": "player:999"}],
    "went_wrong": [],
    "improve": [],
}


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2026, 12, 1, 12, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.at

    def wait(self, delta: timedelta = NOTES_RETRY_INTERVAL) -> None:
        self.at += delta


class Model:
    """Answers with `mode`: a reply dict, or an exception it raises. Counts every call."""

    def __init__(self) -> None:
        self.mode: object = NotLoggedInError()
        self.calls = 0

    def complete(self, prompt, *, system, schema, model):
        self.calls += 1
        if isinstance(self.mode, Exception):
            raise self.mode
        return BackendResult(json.dumps(self.mode))


def setup(tmp_path, make_client, routes, *, configured=True):
    model, clock = Model(), Clock()
    config = RouterConfig({RETRO_NODE: NodeConfig((ProviderChoice("fake"),))})
    service = RetrospectiveService(
        tmp_path,
        client=make_client(cache_ttl_s=0),
        entry_id=ENTRY,
        router_factory=(lambda: Router({"fake": model}, config)) if configured else None,
        now=clock,
    )
    final_gameweek(routes)
    recorded = json.loads(RECORDED_BOOTSTRAP.read_text())
    routes["/api/bootstrap-static/"] = {**recorded, **routes["/api/bootstrap-static/"]}
    routes["/api/fixtures/"] = []
    save_run(tmp_path)
    return service, model, clock


def saved(tmp_path):
    return json.loads((tmp_path / "retrospectives.json").read_text())


def clone_older_reports(tmp_path, *gameweeks, retry=None):
    docs = saved(tmp_path)
    base = docs[0]
    for gw in gameweeks:
        copy = json.loads(json.dumps(base))
        copy["gameweek"] = gw
        copy["narrative"] = {**base["narrative"], "source": "code"}
        if retry is not None:
            copy["narrative"]["retry"] = dict(retry)
        docs.append(copy)
    (tmp_path / "retrospectives.json").write_text(
        json.dumps(sorted(docs, key=lambda d: d["gameweek"]))
    )


def test_providers_down_saves_code_notes_at_once_and_records_why(tmp_path, make_client, routes):
    service, model, clock = setup(tmp_path, make_client, routes)

    report = service.run(GW)

    assert report["narrative"]["source"] == "code"
    assert report["narrative"]["retry"] == {
        "reason": "providers",
        "attempts": 0,
        "last_at": clock().isoformat(),
    }


def test_nothing_is_called_while_providers_stay_unavailable(tmp_path, make_client, routes):
    service, model, clock = setup(tmp_path, make_client, routes)
    service.run(GW)
    calls = model.calls

    for _ in range(5):
        assert service.retry_notes() == []
        clock.wait(timedelta(minutes=10))
    assert model.calls == calls  # still inside the interval of the one failed attempt

    clock.wait()
    assert service.retry_notes() == []
    assert model.calls == calls + 1  # one probe, then quiet again
    assert service.retry_notes() == []
    assert model.calls == calls + 1


def test_a_usage_limit_is_also_waited_out(tmp_path, make_client, routes):
    service, model, clock = setup(tmp_path, make_client, routes)
    model.mode = UsageLimitError()

    report = service.run(GW)

    assert report["narrative"]["retry"]["reason"] == "providers"


def test_when_a_provider_answers_only_the_notes_change(tmp_path, make_client, routes):
    service, model, clock = setup(tmp_path, make_client, routes)
    before = service.run(GW)
    done = service.mark_done(GW)
    clock.wait()
    model.mode = GOOD

    assert service.retry_notes() == [GW]

    after = saved(tmp_path)[0]
    assert after["narrative"]["source"] == "llm"
    assert "retry" not in after["narrative"]
    assert after["reviewed_at"] == done["reviewed_at"]
    assert {k: v for k, v in after.items() if k != "narrative"} == {
        k: v for k, v in {**before, "reviewed_at": done["reviewed_at"]}.items() if k != "narrative"
    }
    assert service.retry_notes() == []


def test_the_latest_gameweek_goes_first_and_a_down_provider_stops_the_pass(
    tmp_path, make_client, routes
):
    service, model, clock = setup(tmp_path, make_client, routes)
    model.mode = GOOD
    service.run(GW)  # an LLM report at GW13
    clone_older_reports(tmp_path, 3, 11, 12, retry={"reason": "providers", "attempts": 0})
    model.mode = NotLoggedInError()
    model.calls = 0

    assert service.retry_notes() == []
    assert model.calls == 1  # 12 was tried, found providers down, and the pass stopped
    docs = {d["gameweek"]: d for d in saved(tmp_path)}
    assert docs[12]["narrative"]["retry"]["last_at"] == clock().isoformat()
    assert docs[11]["narrative"]["retry"].get("last_at") is None

    clock.wait()
    model.mode = GOOD
    assert service.retry_notes() == [12, 11, 3]


def test_reports_saved_before_the_reason_was_recorded_get_a_retry(tmp_path, make_client, routes):
    service, model, clock = setup(tmp_path, make_client, routes, configured=False)
    service.run(GW)
    service.router_factory = lambda: Router(
        {"fake": model}, RouterConfig({RETRO_NODE: NodeConfig((ProviderChoice("fake"),))})
    )
    assert "retry" not in saved(tmp_path)[0]["narrative"]
    model.mode = GOOD

    assert service.retry_notes() == [GW]
    assert saved(tmp_path)[0]["narrative"]["source"] == "llm"


def test_invalid_notes_are_retried_a_bounded_number_of_times(tmp_path, make_client, routes):
    service, model, clock = setup(tmp_path, make_client, routes)
    model.mode = UNGROUNDED
    report = service.run(GW)
    assert report["narrative"]["retry"]["reason"] == "invalid"
    assert report["narrative"]["retry"]["attempts"] == 1

    for _ in range(10):
        clock.wait()
        service.retry_notes()

    assert saved(tmp_path)[0]["narrative"]["retry"]["attempts"] == MAX_NOTE_ATTEMPTS
    calls = model.calls
    clock.wait()
    service.retry_notes()
    assert model.calls == calls
    assert saved(tmp_path)[0]["narrative"]["source"] == "code"


def test_invalid_notes_are_not_retried_in_a_tight_loop(tmp_path, make_client, routes):
    service, model, clock = setup(tmp_path, make_client, routes)
    model.mode = UNGROUNDED
    service.run(GW)
    calls = model.calls

    service.retry_notes()

    assert model.calls == calls


def test_without_a_configured_model_nothing_is_retried(tmp_path, make_client, routes):
    service, model, clock = setup(tmp_path, make_client, routes, configured=False)
    report = service.run(GW)

    assert "retry" not in report["narrative"]
    assert service.retry_notes() == []
    assert model.calls == 0


def test_run_finalized_retries_after_its_own_work(tmp_path, make_client, routes):
    service, model, clock = setup(tmp_path, make_client, routes)
    service.run_finalized()
    clock.wait()
    model.mode = GOOD

    service.run_finalized()

    assert saved(tmp_path)[0]["narrative"]["source"] == "llm"


def notes(text, cite):
    return {"went_well": [], "went_wrong": [{"text": text, "cite": cite}], "improve": []}


CARDS = [{"player_id": 16, "name": "PlayerQ", "category": "transfer"}]


def test_notes_may_repeat_the_capitalised_words_of_the_reviews_own_rows(
    tmp_path, make_client, routes
):
    service, model, _ = setup(tmp_path, make_client, routes)
    save_run(tmp_path, shortlist=CARDS)
    routes[f"/api/event/{GW}/live/"]["elements"][3]["stats"]["total_points"] = 9
    model.mode = {
        "went_well": [{"text": "The 1 'Not swiped' card scored 2.", "cite": "cards:none"}],
        "went_wrong": [{"text": "The best of your starting XI was missed.", "cite": "captain"}],
        "improve": [],
    }

    report = service.run(GW)

    assert report["narrative"]["source"] == "llm"


def test_a_name_or_number_missing_from_the_rows_is_still_rejected_and_the_reason_saved(
    tmp_path, make_client, routes
):
    service, model, clock = setup(tmp_path, make_client, routes)
    save_run(tmp_path, shortlist=CARDS)
    model.mode = notes("The 1 'Not swiped' card was Zidane with 987 points.", "cards:none")

    report = service.run(GW)

    assert report["narrative"]["source"] == "code"
    rejected = report["narrative"]["retry"]["rejected"]
    assert len(rejected) == 2  # both replies of this try
    assert any("Zidane" in p for p in rejected[0]) and any("987" in p for p in rejected[0])
    assert not any("Not" in p.split() or "'Not'" in p for p in rejected[0])


def test_saved_rejection_reasons_are_bounded_and_hold_no_secrets(tmp_path, make_client, routes):
    service, model, _ = setup(tmp_path, make_client, routes)
    secret = "sk-abcdefghijklmnop"
    model.mode = {
        kind: [{"text": f"The key {secret} " + "Zidane " * 80, "cite": "nowhere"}] * 3
        for kind in ("went_well", "went_wrong", "improve")
    }

    service.run(GW)

    rejected = saved(tmp_path)[0]["narrative"]["retry"]["rejected"]
    assert all(len(reply) <= 10 and all(len(p) <= 200 for p in reply) for reply in rejected)
    assert secret not in json.dumps(rejected)

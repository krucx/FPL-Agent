import json

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from fpl_agent import cli
from fpl_agent.health import scan


@pytest.fixture
def spans():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, exporter


def test_scan_reports_reachable_deadline_and_chips(make_client, now, spans):
    provider, exporter = spans
    report = scan(make_client(), now=now, tracer=provider.get_tracer("t"))
    assert report.reachable and report.next_gameweek == 14
    assert report.next_deadline.isoformat() == "2026-12-05T11:00:00+00:00"
    assert {"wildcard", "freehit", "bboost", "3xc"} <= set(report.chips_open)
    assert report.ok
    root = [s for s in exporter.get_finished_spans() if s.name == "health.scan"]
    assert len(root) == 1
    assert root[0].attributes["fpl.reachable"] is True
    assert root[0].attributes["fpl.next_gameweek"] == 14
    assert any(s.name == "fpl.request" for s in exporter.get_finished_spans())


def test_scan_unreachable_is_recorded_not_raised(make_client, routes, now, spans):
    provider, exporter = spans
    routes.clear()
    report = scan(make_client(), now=now, tracer=provider.get_tracer("t"))
    assert not report.reachable and not report.ok
    root = [s for s in exporter.get_finished_spans() if s.name == "health.scan"][0]
    assert root.attributes["fpl.reachable"] is False


def test_scan_flags_past_deadline(make_client, now, spans):
    from datetime import timedelta

    provider, _ = spans
    report = scan(make_client(), now=now + timedelta(days=2), tracer=provider.get_tracer("t"))
    assert not report.ok


def test_cli_snapshot_prints_deadline_and_snapshot_time(make_client, tmp_path, now, capsys):
    code = cli.main(["snapshot", "--data-dir", str(tmp_path)], client=make_client(), now=now)
    out = capsys.readouterr().out
    assert code == 0
    assert "2026-12-05T11:00:00+00:00" in out and "2026-12-04T12:00:00+00:00" in out
    assert list((tmp_path / "snapshots").rglob("*.json"))


def test_cli_snapshot_refuses_stale_and_stores_nothing(make_client, tmp_path, now, capsys):
    from datetime import timedelta

    code = cli.main(
        ["snapshot", "--data-dir", str(tmp_path)],
        client=make_client(),
        now=now + timedelta(days=2),
    )
    err = capsys.readouterr().err
    assert code == 1 and "passed" in err
    assert not list(tmp_path.rglob("*.json"))


def test_cli_snapshot_retention_option(make_client, tmp_path, now):
    cli.main(
        ["snapshot", "--data-dir", str(tmp_path), "--retain", "3"], client=make_client(), now=now
    )


def test_cli_health_exit_code_and_trace_file(make_client, tmp_path, now, capsys):
    code = cli.main(["health", "--data-dir", str(tmp_path)], client=make_client(), now=now)
    assert code == 0
    assert "reachable" in capsys.readouterr().out
    lines = (tmp_path / "traces.jsonl").read_text().splitlines()
    assert any(json.loads(line)["name"] == "health.scan" for line in lines)


def test_traces_contain_no_credentials(make_client, tmp_path, now):
    cli.main(["snapshot", "--data-dir", str(tmp_path)], client=make_client(), now=now)
    text = (tmp_path / "traces.jsonl").read_text().lower()
    for needle in ("cookie", "authorization", "password", "token"):
        assert needle not in text


def test_scan_malformed_payload_is_reachable_but_unhealthy(make_client, routes, now, spans):
    provider, _ = spans
    del routes["/api/bootstrap-static/"]["game_settings"]
    report = scan(make_client(), now=now, tracer=provider.get_tracer("t"))
    assert report.reachable and not report.ok


def test_cli_reports_malformed_snapshot_instead_of_crashing(
    make_client, routes, tmp_path, now, capsys
):
    del routes["/api/bootstrap-static/"]["chips"]
    code = cli.main(["snapshot", "--data-dir", str(tmp_path)], client=make_client(), now=now)
    assert code == 1 and "malformed" in capsys.readouterr().err

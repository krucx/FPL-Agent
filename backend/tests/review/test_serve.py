from fpl_agent import cli
from fpl_agent.api import serve


def test_serve_binds_to_localhost_only(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(serve, "_run", lambda app, host, port: seen.update(host=host, port=port))
    assert cli.main(["--data-dir", str(tmp_path), "serve", "--port", "8123"]) == 0
    assert seen == {"host": "127.0.0.1", "port": 8123}

"""Launcher safety without starting a server or passing real credentials."""

import socket

import pytest

from eval import run_irt_demo_gateway as launcher


def test_launcher_reads_catalog_before_starting_and_uses_explicit_db(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("POSTGRES_USER=p135\nPOSTGRES_PASSWORD=local-fixture\nOPENAI_API_KEY=synthetic-provider\n"
                        "AUTH_ADMIN_PASSWORD=fixture-admin\nDATABASE_URL=postgresql://localhost/p135\n"
                        "ROUTER_URL=http://localhost:9999\nCORS_ORIGINS=http://localhost:3000\n"
                        "LIVE_DEMO_ENABLED=true\n", encoding="utf-8")
    monkeypatch.setenv("P135_GATEWAY_KEY", "fixture-key")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5174")
    events = []

    def catalog(dsn, *, for_startup):
        assert "/selected_db?" in dsn and for_startup
        events.append("validated")
        return {"irt_fixture": ("irt_openai", "fixture")}

    def run(command, *, cwd, env):
        assert events == ["validated"]
        assert command[-4:] == ["--host", "127.0.0.1", "--port", "8010"]
        assert "src.main:app" in command
        assert "/selected_db?" in env["DATABASE_URL"]
        assert env["ROUTER_URL"] == "http://127.0.0.1:8090"
        assert env["CORS_ORIGINS"].split(",") == ["http://localhost:3000", "http://localhost:5174", "http://127.0.0.1:5175"]
        assert env["LIVE_DEMO_ENABLED"] == "false"
        assert env["OPENAI_API_KEY"] == "synthetic-provider"
        assert env["AUTH_ADMIN_PASSWORD"] == env["AUTH_ENGINEER_PASSWORD"] == ""
        assert "P135_GATEWAY_KEY" not in env
        return 0

    monkeypatch.setattr(launcher, "read_irt_catalog", catalog)
    monkeypatch.setattr(launcher, "router_model_names", lambda *_: {"fixture"})
    monkeypatch.setattr(launcher.subprocess, "call", run)
    monkeypatch.setattr(launcher, "require_free_port", lambda port: None)
    assert launcher.main(["--env-file", str(env_file), "--database", "selected_db", "--serve",
                          "--dashboard-origin", "http://127.0.0.1:5175"]) == 0
    with pytest.raises(SystemExit):
        launcher.main(["--env-file", str(env_file), "--serve"])


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
def test_accepts_local_dashboard_origin(origin):
    assert launcher.dashboard_origin(origin) == origin


@pytest.mark.parametrize("origin", [
    "http://example.test:5173", "http://localhost:5173/login", "http://localhost:5173/",
    "http://localhost:5173?", "http://localhost:5173#", "http://user@localhost:5173", "http://localhost:0",
    "https://localhost:5173", "http://localhost", "http://localhost:\n5173",
])
def test_rejects_invalid_dashboard_origin(origin):
    with pytest.raises(launcher.DemoError):
        launcher.dashboard_origin(origin)


def test_gateway_stops_on_busy_port_before_db_checks(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / ".env"
    env_file.touch()
    monkeypatch.setattr(launcher, "read_irt_catalog", lambda *_a, **_kw: pytest.fail("DB was opened"))
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        monkeypatch.setattr(launcher, "DEMO_GATEWAY_URL", f"http://127.0.0.1:{port}")
        assert launcher.main(["--env-file", str(env_file), "--database", "fixture", "--serve"]) == 2
    assert f"Cổng {port}" in capsys.readouterr().err

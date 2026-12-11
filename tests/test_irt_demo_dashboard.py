"""Local Dashboard launcher uses an isolated child environment."""

import os
import socket

import pytest

from eval import run_irt_demo_dashboard as dashboard


def test_dashboard_launch_passes_api_url_to_child_only(tmp_path, monkeypatch):
    client = tmp_path / "client"
    cli = client / "node_modules/next/dist/bin/next"
    cli.parent.mkdir(parents=True)
    cli.touch()
    config = client / ".env.local"
    config.write_text("NEXT_PUBLIC_API_BASE_URL=http://localhost:8000\n", encoding="utf-8")
    monkeypatch.setattr(dashboard, "CLIENT_DIR", client)
    monkeypatch.setattr(dashboard, "require_free_port", lambda port: None)
    monkeypatch.setattr(dashboard.shutil, "which", lambda name: "node-test")
    monkeypatch.setenv("NEXT_PUBLIC_API_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("NEXT_PUBLIC_F02_MOCK", "true")

    def run(command, *, cwd, env):
        assert command == ["node-test", str(cli), "dev", "--webpack", "--hostname", "127.0.0.1", "--port", "5174"]
        assert cwd == client
        assert env["NEXT_PUBLIC_API_BASE_URL"] == "http://127.0.0.1:8010"
        assert env["NEXT_PUBLIC_F02_MOCK"] == "false"
        return 0

    monkeypatch.setattr(dashboard.subprocess, "call", run)
    assert dashboard.main(["--dashboard-origin", "http://127.0.0.1:5174"]) == 0
    assert os.environ["NEXT_PUBLIC_API_BASE_URL"] == "http://localhost:8000"
    assert config.read_text(encoding="utf-8") == "NEXT_PUBLIC_API_BASE_URL=http://localhost:8000\n"
    assert sorted(path.name for path in client.glob(".env*")) == [".env.local"]


def test_dashboard_refuses_busy_port_without_starting_child(monkeypatch, capsys):
    monkeypatch.setattr(dashboard.subprocess, "call", lambda *_a, **_kw: pytest.fail("Dashboard was started"))
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        assert dashboard.main(["--dashboard-origin", f"http://localhost:{port}"]) == 2
        assert f"Cổng {port}" in capsys.readouterr().err

"""Launcher safety without starting a server or passing real credentials."""

import pytest

from eval import run_irt_demo_gateway as launcher


def test_launcher_reads_catalog_before_starting_and_uses_explicit_db(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("POSTGRES_USER=p135\nPOSTGRES_PASSWORD=local-fixture\nOPENAI_API_KEY=synthetic-provider\n"
                        "AUTH_ADMIN_PASSWORD=fixture-admin\nDATABASE_URL=postgresql://localhost/p135\n", encoding="utf-8")
    monkeypatch.setenv("P135_GATEWAY_KEY", "fixture-key")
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
        assert env["OPENAI_API_KEY"] == "synthetic-provider"
        assert env["AUTH_ADMIN_PASSWORD"] == env["AUTH_ENGINEER_PASSWORD"] == ""
        assert "P135_GATEWAY_KEY" not in env
        return 0

    monkeypatch.setattr(launcher, "read_irt_catalog", catalog)
    monkeypatch.setattr(launcher, "router_model_names", lambda *_: {"fixture"})
    monkeypatch.setattr(launcher.subprocess, "call", run)
    assert launcher.main(["--env-file", str(env_file), "--database", "selected_db", "--serve"]) == 0
    with pytest.raises(SystemExit):
        launcher.main(["--env-file", str(env_file), "--serve"])

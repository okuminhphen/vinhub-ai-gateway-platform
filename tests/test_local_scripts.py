"""Tests for the local CI runner and the smoke test (scripts/check_local.py, scripts/smoke_test.py)."""

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts import check_local, smoke_test

# ---------------------------------------------------------------------------
# check_local
# ---------------------------------------------------------------------------


def test_read_env_file_handles_comments_quotes_and_export(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "# comment\n\nA=1\nexport B = two \nC=\"quoted value\"\nD='single'\nNO_EQUALS\nE=x=y\n",
        encoding="utf-8",
    )
    assert check_local.read_env_file(path) == {"A": "1", "B": "two", "C": "quoted value", "D": "single", "E": "x=y"}
    assert check_local.read_env_file(tmp_path / "missing") == {}


def test_secret_values_keep_sensitive_names_and_url_passwords_only():
    env = {
        "OPENAI_API_KEY": "sk-real-value-123456789",
        "AUTH_SECRET": "short",  # too short to match reliably
        "LOG_LEVEL": "INFO-but-very-long-value",
        "DATABASE_URL": "postgresql://p135:averylongpassword42@127.0.0.1:5432/p135",
        "TEMPLATE": "${POSTGRES_PASSWORD}",
    }
    found = check_local.secret_values(env)
    assert found == {"OPENAI_API_KEY": "sk-real-value-123456789", "DATABASE_URL (password)": "averylongpassword42"}


def test_secret_values_skip_variable_references_inside_urls():
    env = {"DATABASE_DOCKER_URL": "postgresql://p135:${POSTGRES_PASSWORD}@postgres:5432/p135"}
    assert check_local.secret_values(env) == {}


def test_scan_text_reports_patterns_and_known_values_without_the_value():
    fake_key = "sk-ant-" + "a" * 30
    text = f"ok line\nANTHROPIC_API_KEY={fake_key}\nurl uses averylongpassword42 here\n"
    findings = check_local.scan_text("notes.md", text, {"DATABASE_URL (password)": "averylongpassword42"})
    assert [(f.line, f.label) for f in findings] == [(2, "Anthropic key"), (3, "value of DATABASE_URL (password) from .env")]
    assert all("averylongpassword42" not in f.label for f in findings)


def test_scan_text_reports_a_slack_token_like_github_does():
    text = '{"note": "\u200bxoxb-' + '1234567890-abc644946345911"}'
    assert [finding.label for finding in check_local.scan_text("sample.json", text, {})] == ["Slack token"]


@pytest.mark.parametrize("text", ["OPENAI_API_KEY=sk-your-key-here", "AUTH_SECRET=change-me", "see sk-ant-short"])
def test_scan_text_ignores_placeholders(text):
    assert check_local.scan_text(".env.example", text, {}) == []


def test_tracked_env_files_allow_templates_only():
    paths = [".env", "deploy/.env.production", ".env.example", "client/.env.sample", "src/env.py", ".envrc"]
    assert check_local.tracked_env_files(paths) == [".env", "deploy/.env.production"]


def test_database_name_rejects_unsafe_names():
    assert check_local.database_name("postgresql://u:p@127.0.0.1:5432/p135_test") == "p135_test"
    with pytest.raises(ValueError):
        check_local.database_name("postgresql://u:p@h/p135;DROP")
    with pytest.raises(ValueError):
        check_local.database_name("postgresql://u:p@h/")


def test_docker_command_prefers_native_then_wsl():
    def which(*available):
        return lambda name: f"/bin/{name}" if name in available else None

    assert check_local.docker_command(which("docker", "wsl"), windows=True) == ["docker"]
    assert check_local.docker_command(which("wsl"), windows=True)[:2] == ["wsl", "--cd"]
    assert check_local.docker_command(which("wsl"), windows=False) is None
    assert check_local.docker_command(which(), windows=True) is None


def test_ci_environment_drops_project_settings_and_sets_ci_values():
    base = {"PATH": "/usr/bin", "OPENAI_API_KEY": "sk-real", "DATABASE_URL": "postgresql://dev", "LIVE_DEMO_ENABLED": "true",
            check_local.TEST_DB_ENV: "postgresql://stale/other"}
    env = check_local.ci_test_environment(base, {"OPENAI_API_KEY", "DATABASE_URL", "LIVE_DEMO_ENABLED"},
                                          "postgresql://u:p@h/p135_test")
    assert env["PATH"] == "/usr/bin"
    assert env["OPENAI_API_KEY"] == "test-key" and env["APP_ENV"] == "test"
    assert "DATABASE_URL" not in env and "LIVE_DEMO_ENABLED" not in env
    assert env[check_local.TEST_DB_ENV] == "postgresql://u:p@h/p135_test"
    assert check_local.TEST_DB_ENV not in check_local.ci_test_environment(base, set(), None)


def test_ci_environment_only_uses_the_given_test_redis():
    base = {check_local.TEST_REDIS_ENV: "redis://stale/0"}
    assert check_local.TEST_REDIS_ENV not in check_local.ci_test_environment(base, set(), None)
    env = check_local.ci_test_environment(base, {check_local.TEST_REDIS_ENV}, None, "redis://h/15")
    assert env[check_local.TEST_REDIS_ENV] == "redis://h/15"


def test_select_steps_keeps_order_and_rejects_unknown():
    assert check_local.select_steps(None, None) == list(check_local.STEPS)
    assert check_local.select_steps("tests,lint", None) == ["lint", "tests"]
    assert check_local.select_steps(None, "frontend,docs") == ["secrets", "lint", "tests", "eval-gate", "audit", "go"]
    with pytest.raises(SystemExit):
        check_local.select_steps("lnit", None)


def test_clean_copy_excludes_ignored_env_and_skips_deleted(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(check_local, "ROOT", root)
    target = tmp_path / "copy"
    copied = check_local.make_clean_copy(["src/app.py", "src/deleted.py"], target)
    assert copied == 1
    assert (target / "src" / "app.py").read_text(encoding="utf-8") == "x = 1\n"
    assert not (target / ".env").exists()


def test_secret_values_skip_unchanged_template_placeholders():
    env = {"LANGCHAIN_API_KEY": "your-langsmith-key-here", "OPENAI_API_KEY": "sk-real-value-123456789"}
    assert check_local.secret_values(env, ["your-langsmith-key-here"]) == {"OPENAI_API_KEY": "sk-real-value-123456789"}


def test_git_files_list_tracked_and_new_files_but_not_ignored_env(tmp_path, monkeypatch):
    # Own throwaway repo: the suite itself runs from a copy without .git.
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text(".env\n", encoding="utf-8")
    (tmp_path / ".env").write_text("OPENAI_API_KEY=sk-real\n", encoding="utf-8")
    (tmp_path / "tracked.py").write_text("", encoding="utf-8")
    (tmp_path / "new.py").write_text("", encoding="utf-8")
    subprocess.run(["git", "add", ".gitignore", "tracked.py"], cwd=tmp_path, check=True)
    monkeypatch.setattr(check_local, "ROOT", tmp_path)
    assert check_local.git_files() == [".gitignore", "new.py", "tracked.py"]


def test_audit_fails_with_install_hint_when_tools_are_missing(monkeypatch):
    monkeypatch.setattr(check_local.importlib.util, "find_spec", lambda name: None)
    ok, detail = check_local.step_audit()
    assert not ok and "pip_audit" in detail and check_local.SECURITY_TOOLS in detail


def test_audit_runs_all_three_tools_and_reports_each_failure(monkeypatch):
    commands = []
    monkeypatch.setattr(check_local.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(check_local.shutil, "which", lambda name: "npm")
    monkeypatch.setattr(check_local, "PIP_AUDIT_IGNORED", {"GHSA-test": "no fix yet"})

    def fake_run(command, env=None, **_kwargs):
        commands.append(command)
        assert "pip_audit" not in command or env["PYTHONUTF8"] == "1"
        return 1 if "bandit" in command else 0

    monkeypatch.setattr(check_local, "run", fake_run)
    ok, detail = check_local.step_audit()
    assert not ok and detail == "bandit reported findings"
    assert ["--ignore-vuln", "GHSA-test"] == commands[0][-2:]
    assert commands[1] == ["npm", "audit", "--audit-level=high"]
    assert "src" in commands[2] and "bandit.yaml" in commands[2]


def test_tests_step_runs_test_paths_with_coverage_and_exports_xml(monkeypatch, tmp_path):
    copy, root = tmp_path / "copy", tmp_path / "root"
    copy.mkdir()
    root.mkdir()
    monkeypatch.setattr(check_local, "ROOT", root)
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        (copy / "coverage.xml").write_text('<coverage line-rate="0.8125"></coverage>', encoding="utf-8")
        return 0

    monkeypatch.setattr(check_local, "run", fake_run)
    ok, detail = check_local.step_tests(copy, {check_local.TEST_DB_ENV: "postgresql://x/p135_test"})
    command, kwargs = calls[0]
    assert ok and kwargs["cwd"] == copy
    assert command[1:3] == ["-m", "pytest"]
    for path in check_local.TEST_PATHS:
        assert path in command
    for flag in ("--cov=src", "--cov-report=term", "--cov-report=xml"):
        assert flag in command
    assert not any(part.startswith("--cov-fail-under") for part in command)
    assert (root / "coverage.xml").read_text(encoding="utf-8").startswith("<coverage")
    assert "coverage src 81.2%" in detail and "coverage.xml" in detail


def test_tests_step_reports_missing_coverage_and_skipped_postgres(monkeypatch, tmp_path):
    monkeypatch.setattr(check_local, "ROOT", tmp_path)
    monkeypatch.setattr(check_local, "run", lambda command, **kwargs: 1)
    ok, detail = check_local.step_tests(tmp_path / "copy", {})
    assert not ok
    assert "coverage.xml not produced" in detail and "tests/postgres skipped" in detail
    assert "tests/contract skipped" in detail
    assert not (tmp_path / "coverage.xml").exists()


@pytest.mark.parametrize("failing, tools, databases, expected", [
    (None, True, True, (True, "go vet, go test, golangci-lint run, sqlc diff, tests/contract")),
    (None, False, False, (True, "go vet, go test; golangci-lint not installed; sqlc not installed; "
                                "P135_TEST_POSTGRES_URL or P135_TEST_REDIS_URL not set: tests/contract skipped")),
    ("test", True, True, (False, "go test failed")),
    ("run", True, True, (False, "golangci-lint run failed")),
    ("diff", True, True, (False, "sqlc diff failed")),
    ("-m", True, True, (False, "tests/contract failed on the Go gateway")),
])
def test_go_step_checks_the_gateway(monkeypatch, failing, tools, databases, expected):
    commands = []
    env = {check_local.TEST_DB_ENV: "postgres", check_local.TEST_REDIS_ENV: "redis"} if databases else {}
    monkeypatch.setattr(check_local.shutil, "which", lambda name: f"/tools/{name}" if name == "go" or tools else None)

    def fake_run(command, cwd, env):
        in_repo = command[1] == "-m"
        assert cwd == (check_local.ROOT if in_repo else check_local.ROOT / "gateway")
        commands.append(command[1])
        return int(command[1] == failing)

    monkeypatch.setattr(check_local, "run", fake_run)
    assert check_local.step_go(env) == expected
    if not failing:
        assert commands == ["vet", "test", *(["run", "diff"] if tools else []), *(["-m"] if databases else [])]


def test_go_step_is_skipped_with_a_message_without_go(monkeypatch, capsys):
    monkeypatch.setattr(check_local, "git_files", lambda: [])
    monkeypatch.setattr(check_local, "docker_command", lambda: None)
    monkeypatch.setattr(check_local.shutil, "which", lambda name: None)
    assert check_local.main(["--only", "go"]) == 0
    out = capsys.readouterr().out
    assert "SKIP  go" in out and "Go is not installed" in out


def test_main_reports_failure_and_summary(monkeypatch, capsys):
    monkeypatch.setattr(check_local, "git_files", lambda: [])
    monkeypatch.setattr(check_local, "docker_command", lambda: None)
    monkeypatch.setattr(check_local, "step_lint", lambda: (False, "boom"))
    monkeypatch.setattr(check_local, "step_docs", lambda: (True, ""))
    assert check_local.main(["--only", "lint,docs"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  lint" in out and "PASS  docs" in out and "SKIP  tests" in out and "Failed: lint" in out


# ---------------------------------------------------------------------------
# smoke_test
# ---------------------------------------------------------------------------


class StubApi(BaseHTTPRequestHandler):
    routes = {"/health": None, "/api/v1/auth/login": None, "/api/v1/auth/me": None}
    health = {"status": "ok", "env": "test"}
    anonymous_me_status = 401

    def log_message(self, *_args):
        pass

    def _send(self, status, body):
        data = json.dumps(body).encode() if not isinstance(body, bytes) else body
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path == "/health":
            self._send(200, self.health)
        elif self.path == "/openapi.json":
            self._send(200, {"paths": self.routes})
        elif self.path == "/api/v1/auth/me":
            if self.headers.get("Authorization") == "Bearer good-token":
                self._send(200, {"id": "u1", "email": "a@b.c", "role": "platform_admin"})
            else:
                self._send(self.anonymous_me_status, {"detail": "unauthorized"})
        elif self.path == "/":
            self._send(200, b"<html>ok</html>")
        else:
            self._send(404, {})

    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/v1/auth/login" and body == {"email": "admin@x.io", "password": "right"}:
            self._send(200, {"access_token": "good-token", "expires_in": 3600})
        else:
            self._send(401, {"detail": "unauthorized"})


@pytest.fixture
def stub_server():
    handlers = []

    def start(**overrides):
        handler = type("Handler", (StubApi,), overrides)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        handlers.append(server)
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in handlers:
        server.shutdown()
        server.server_close()


def test_smoke_passes_against_healthy_stack_with_login_and_frontend(stub_server, capsys):
    url = stub_server()
    code = smoke_test.main(["--base-url", url, "--frontend-url", f"{url}/", "--email", "admin@x.io",
                            "--password", "right", "--attempts", "1"])
    out = capsys.readouterr().out
    assert code == 0, out
    for name in ("health", "routes", "auth-required", "login", "frontend"):
        assert f"PASS  {name}" in out


def test_smoke_fails_when_protected_route_is_open(stub_server, capsys):
    url = stub_server(anonymous_me_status=200)
    assert smoke_test.main(["--base-url", url, "--attempts", "1"]) == 1
    assert "FAIL  auth-required" in capsys.readouterr().out


def test_smoke_fails_on_wrong_login_and_missing_routes(stub_server, capsys):
    url = stub_server(routes={"/health": None})
    assert smoke_test.main(["--base-url", url, "--email", "admin@x.io", "--password", "wrong", "--attempts", "1"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  routes" in out and "FAIL  login" in out


def test_smoke_stops_after_unreachable_health(capsys):
    # Port 9 (discard) is closed on test machines; one quick attempt keeps the test fast.
    assert smoke_test.main(["--base-url", "http://127.0.0.1:9", "--attempts", "1", "--timeout", "1"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  health" in out and "routes" not in out


def test_wait_until_healthy_retries_then_succeeds(monkeypatch):
    calls = []

    def fake_request(url, timeout):
        calls.append(url)
        if len(calls) < 3:
            raise OSError("connection refused")
        return smoke_test.Response(200, b'{"status": "ok"}')

    monkeypatch.setattr(smoke_test, "request", fake_request)
    sleeps = []
    response = smoke_test.wait_until_healthy("http://x", attempts=5, delay=0.5, timeout=1, sleep=sleeps.append)
    assert response.status == 200 and len(calls) == 3 and sleeps == [0.5, 0.5]


def test_smoke_requires_both_credentials():
    with pytest.raises(SystemExit):
        smoke_test.main(["--email", "admin@x.io"])

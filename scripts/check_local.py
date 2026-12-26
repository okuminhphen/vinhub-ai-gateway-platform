"""Run the CI checks locally with one command, on Windows (WSL Docker) or Linux.

Usage:
    python scripts/check_local.py                 # every step
    python scripts/check_local.py --infra         # also start Postgres/Redis and the test database
    python scripts/check_local.py --only lint,tests
    python scripts/check_local.py --skip frontend

Steps: secrets, lint, docs, tests, eval-gate, audit, frontend, go.

`go` checks gateway/ with vet, the tests, golangci-lint and `sqlc diff`, then runs tests/contract against
the Go gateway. It is skipped when Go is not installed.

`audit` needs the tools in requirements-security.txt and network access:
pip-audit on requirements.txt, `npm audit --audit-level=high` in client/ and bandit on src/.

Backend tests and the F05 gate run in a temporary copy of the files git would
check out, so the developer's `.env` (real keys, the dev database) is never read:
the four Settings classes load `.env` from the working directory. Only
`P135_TEST_POSTGRES_URL` and `P135_TEST_REDIS_URL` are taken from `.env`, so
tests/postgres and tests/contract run instead of skipping.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
STEPS = ("secrets", "lint", "docs", "tests", "eval-gate", "audit", "frontend", "go")
SECURITY_TOOLS = "requirements-security.txt"
# Lỗ hổng phụ thuộc Python đã xem xét và tạm chấp nhận: ID → lý do và hạn xem lại.
# Chỉ thêm khi chưa có bản sửa hoặc nâng cấp làm hỏng tính năng; ghi lại trong PR.
PIP_AUDIT_IGNORED: dict[str, str] = {}
LINT_PATHS = (
    "src/", "tests/", "scripts/check_local.py", "scripts/export_provider_golden.py", "scripts/export_request_golden.py",
    "scripts/export_routing_golden.py", "scripts/export_safety_golden.py", "scripts/smoke_test.py",
)
# Paths the `tests` step hands to pytest; keep in sync with `testpaths` in pytest.ini.
# eval/test_public_router_benchmark.py stays out until its HumanEval timeout assertion matches the runner.
# Coverage is measured on src/ only; no fail-under threshold yet.
TEST_PATHS = ("tests", "eval/test_jev_public_benchmark.py")
COVERAGE_ARGS = ("--cov=src", "--cov-report=term", "--cov-report=xml")
COVERAGE_XML = "coverage.xml"
TEST_DB_ENV = "P135_TEST_POSTGRES_URL"
TEST_REDIS_ENV = "P135_TEST_REDIS_URL"
# Same values the CI workflow sets for the test job.
CI_TEST_ENV = {"APP_ENV": "test", "OPENAI_API_KEY": "test-key"}
REGRESSION_GATE_ARGS = (
    "--mode", "fixture", "--kind", "regression",
    "--dataset-id", "team_synthetic", "--dataset-version", "heldout_fixture_v1",
    "--baseline-model-id", "model_strong", "--policy-version", "policy_fixture_v1",
    "--rubric-version", "rubric_fixture_v1", "--criteria-version", "criteria_fixture_v1",
    "--fixture-scenario", "pass", "--strict",
)

SECRET_PATTERNS = {
    "Anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    "OpenAI key": re.compile(r"sk-(?!ant-)(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "Slack token": re.compile(r"\bxox[abprs]-[0-9]{10,}-[A-Za-z0-9-]{10,}"),
    "Private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
}
SENSITIVE_NAME = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL", re.IGNORECASE)
MIN_SECRET_LENGTH = 12
MAX_SCAN_BYTES = 2_000_000


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    label: str


@dataclass
class StepResult:
    name: str
    status: str  # PASS, FAIL or SKIP
    seconds: float
    detail: str = ""


# ---------------------------------------------------------------------------
# Pure helpers (unit tested)
# ---------------------------------------------------------------------------

def read_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines without interpolation; comments and blanks ignored."""
    if not path.is_file():
        return {}
    values = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def secret_values(env: dict[str, str], placeholders: Iterable[str] = ()) -> dict[str, str]:
    """Real secret values from `.env`: sensitive names plus passwords inside URLs.

    Values still equal to a `.env.example` placeholder are not secrets and are skipped.
    """
    skip = set(placeholders)
    found = {}
    for key, value in env.items():
        if not value or value.startswith("${") or value in skip:
            continue
        if SENSITIVE_NAME.search(key) and len(value) >= MIN_SECRET_LENGTH:
            found[key] = value
        if "://" in value:
            try:
                password = urlsplit(value).password
            except ValueError:
                password = None
            if password and not password.startswith("${") and len(password) >= MIN_SECRET_LENGTH:
                found[f"{key} (password)"] = password
    return found


def scan_text(path: str, text: str, known: dict[str, str]) -> list[Finding]:
    findings = []
    for number, line in enumerate(text.splitlines(), 1):
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(line):
                findings.append(Finding(path, number, label))
        for name, value in known.items():
            if value in line:
                findings.append(Finding(path, number, f"value of {name} from .env"))
    return findings


def tracked_env_files(paths: Iterable[str]) -> list[str]:
    """`.env` style files that must never be committed (templates are allowed)."""
    bad = []
    for path in paths:
        name = Path(path).name
        if (name == ".env" or name.startswith(".env.")) and not name.endswith((".example", ".sample", ".template")):
            bad.append(path)
    return bad


def database_name(url: str) -> str:
    name = urlsplit(url).path.lstrip("/")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", name):
        raise ValueError(f"{TEST_DB_ENV} must name a simple database, got {name!r}")
    return name


def docker_command(which: Callable[[str], str | None] = shutil.which, windows: bool = WINDOWS) -> list[str] | None:
    """Native Docker first, otherwise Docker Engine inside WSL on Windows."""
    if which("docker"):
        return ["docker"]
    if windows and which("wsl"):
        return ["wsl", "--cd", str(ROOT), "-e", "docker"]
    return None


def ci_test_environment(
    base: dict[str, str], env_keys: Iterable[str], test_db_url: str | None, test_redis_url: str | None = None,
) -> dict[str, str]:
    """CI-like environment: drop anything the project's .env could configure, then set CI values."""
    env = {key: value for key, value in base.items() if key not in set(env_keys)}
    env.pop(TEST_DB_ENV, None)
    env.pop(TEST_REDIS_ENV, None)
    env.update(CI_TEST_ENV)
    env["PYTHONIOENCODING"] = "utf-8"
    if test_db_url:
        env[TEST_DB_ENV] = test_db_url
    if test_redis_url:
        env[TEST_REDIS_ENV] = test_redis_url
    return env


def select_steps(only: str | None, skip: str | None) -> list[str]:
    def parse(value: str | None) -> list[str]:
        names = [item.strip() for item in (value or "").split(",") if item.strip()]
        unknown = sorted(set(names) - set(STEPS))
        if unknown:
            raise SystemExit(f"Unknown step(s): {', '.join(unknown)}. Choose from: {', '.join(STEPS)}")
        return names
    chosen = parse(only) or list(STEPS)
    skipped = set(parse(skip))
    return [step for step in STEPS if step in chosen and step not in skipped]


# ---------------------------------------------------------------------------
# Process helpers
# ---------------------------------------------------------------------------

def run(command: Sequence[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> int:
    print(f"$ {' '.join(command)}", flush=True)
    try:
        return subprocess.run(list(command), cwd=cwd, env=env, check=False).returncode
    except FileNotFoundError:
        print(f"Command not found: {command[0]}", file=sys.stderr)
        return 127


def git_files() -> list[str]:
    """Files git would check out, plus new files that are not ignored."""
    output = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, check=True, capture_output=True,
    ).stdout.decode("utf-8")
    return sorted({path for path in output.split("\0") if path})


def make_clean_copy(files: Iterable[str], target: Path) -> int:
    copied = 0
    for relative in files:
        source = ROOT / relative
        if not source.is_file():  # deleted in the working tree
            continue
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        copied += 1
    return copied


class WslKeepAlive:
    """WSL shuts its VM down when idle, which stops the Postgres container mid-test."""

    def __init__(self, docker: list[str] | None):
        self.enabled = bool(docker) and docker[0] == "wsl"
        self.process: subprocess.Popen | None = None

    def __enter__(self) -> WslKeepAlive:
        if self.enabled:
            self.process = subprocess.Popen(
                ["wsl", "-e", "sleep", "infinity"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        return self

    def __exit__(self, *_exc) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------

def step_secrets(files: list[str]) -> tuple[bool, str]:
    bad = tracked_env_files(files)
    if bad:
        return False, f".env file(s) tracked or not ignored: {', '.join(bad)}"
    known = secret_values(read_env_file(ROOT / ".env"), read_env_file(ROOT / ".env.example").values())
    findings: list[Finding] = []
    for relative in files:
        path = ROOT / relative
        if not path.is_file() or path.stat().st_size > MAX_SCAN_BYTES:
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        findings.extend(scan_text(relative, data.decode("utf-8", errors="replace"), known))
    for finding in findings:
        print(f"  {finding.path}:{finding.line}: {finding.label}", file=sys.stderr)
    if findings:
        return False, f"{len(findings)} possible secret(s); values are not printed"
    gitleaks = shutil.which("gitleaks")
    if gitleaks and run([gitleaks, "detect", "--no-banner", "--redact", "--source", str(ROOT)]) != 0:
        return False, "gitleaks reported findings"
    return True, f"{len(files)} files scanned" + ("" if gitleaks else " (gitleaks not installed)")


def step_lint() -> tuple[bool, str]:
    return run([sys.executable, "-m", "ruff", "check", *LINT_PATHS]) == 0, ""


def step_docs() -> tuple[bool, str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return run([sys.executable, "scripts/check_docs.py"], env=env) == 0, ""


def coverage_percent(xml_path: Path) -> float | None:
    """Total line coverage from a Cobertura `coverage.xml`, or None if unreadable."""
    match = re.search(r'line-rate="([0-9.]+)"', xml_path.read_text(encoding="utf-8")[:2000])
    return float(match.group(1)) * 100 if match else None


def step_tests(copy: Path, env: dict[str, str]) -> tuple[bool, str]:
    command = [sys.executable, "-m", "pytest", *TEST_PATHS, "-q", "-p", "no:cacheprovider", *COVERAGE_ARGS]
    code = run(command, cwd=copy, env=env)
    notes = []
    report = copy / COVERAGE_XML
    if report.is_file():
        # The clean copy is deleted afterwards; keep the report at a fixed path in the repo root.
        shutil.copyfile(report, ROOT / COVERAGE_XML)
        percent = coverage_percent(report)
        total = "unknown" if percent is None else f"{percent:.1f}%"
        notes.append(f"coverage src {total} -> {COVERAGE_XML}")
    else:
        notes.append(f"{COVERAGE_XML} not produced")
    if not env.get(TEST_DB_ENV):
        notes.append(f"{TEST_DB_ENV} not set: tests/postgres skipped")
    if not env.get(TEST_DB_ENV) or not env.get(TEST_REDIS_ENV):
        notes.append(f"{TEST_DB_ENV} or {TEST_REDIS_ENV} not set: tests/contract skipped")
    return code == 0, "; ".join(notes)


def step_eval_gate(copy: Path, env: dict[str, str]) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="p135-gate-") as output:
        command = [sys.executable, "eval/run_routing_eval.py", *REGRESSION_GATE_ARGS, "--output-dir", output]
        return run(command, cwd=copy, env=env) == 0, "F05 fixture regression --strict"


def step_audit() -> tuple[bool, str]:
    missing = [name for name in ("pip_audit", "bandit") if importlib.util.find_spec(name) is None]
    if missing:
        return False, f"missing {', '.join(missing)}: pip install -r {SECURITY_TOOLS}"
    failed = []
    pip_audit = [sys.executable, "-m", "pip_audit", "-r", "requirements.txt", "--progress-spinner", "off"]
    for vulnerability in PIP_AUDIT_IGNORED:
        pip_audit += ["--ignore-vuln", vulnerability]
    # requirements.txt has Vietnamese comments, which Windows would otherwise read as cp1252.
    if run(pip_audit, env={**os.environ, "PYTHONUTF8": "1"}) != 0:
        failed.append("pip-audit")
    npm = shutil.which("npm.cmd" if WINDOWS else "npm")
    if not npm:
        failed.append("npm not found")
    elif run([npm, "audit", "--audit-level=high"], cwd=ROOT / "client") != 0:
        failed.append("npm audit")
    bandit = [sys.executable, "-m", "bandit", "-c", "bandit.yaml", "-r", "src", "-q",
              "--severity-level", "medium", "--confidence-level", "medium"]
    if run(bandit) != 0:
        failed.append("bandit")
    if failed:
        return False, f"{', '.join(failed)} reported findings"
    return True, "pip-audit, npm audit (high), bandit (medium)"


def step_frontend() -> tuple[bool, str]:
    npm = shutil.which("npm.cmd" if WINDOWS else "npm")
    if not npm:
        return False, "npm not found"
    client = ROOT / "client"
    if not (client / "node_modules").is_dir() and run([npm, "ci"], cwd=client) != 0:
        return False, "npm ci failed"
    # test:evaluations exports Python fixtures; use this interpreter rather than a .venv guess.
    env = {**os.environ, "P135_PYTHON": sys.executable}
    for script in ("lint", "build", "test:evaluations", "test:routes"):
        if run([npm, "run", script], cwd=client, env=env) != 0:
            return False, f"npm run {script} failed"
    return True, ""


def step_go(env: dict[str, str]) -> tuple[bool | None, str]:
    go = shutil.which("go")
    if not go:
        return None, "Go is not installed: gateway/ was not checked"
    done, missing = [], []
    for tool, action in (("go", ("vet", "./...")), ("go", ("test", "./...")), ("golangci-lint", ("run",)), ("sqlc", ("diff",))):
        path = shutil.which(tool)
        if not path:
            missing.append(f"{tool} not installed")
        elif run([path, *action], cwd=ROOT / "gateway", env=env) != 0:
            return False, f"{tool} {action[0]} failed"
        else:
            done.append(f"{tool} {action[0]}")
    if env.get(TEST_DB_ENV) and env.get(TEST_REDIS_ENV):
        contract = [sys.executable, "-m", "pytest", "tests/contract", "--gateway", "go", "-q", "-p", "no:cacheprovider"]
        if run(contract, cwd=ROOT, env=env) != 0:
            return False, "tests/contract failed on the Go gateway"
        done.append("tests/contract")
    else:
        missing.append(f"{TEST_DB_ENV} or {TEST_REDIS_ENV} not set: tests/contract skipped")
    return True, "; ".join([", ".join(done), *missing])


def start_infra(docker: list[str] | None, test_db_url: str | None) -> tuple[bool, str]:
    if docker is None:
        return False, "Docker not found (install Docker, or Docker Engine inside WSL)"
    compose = [*docker, "compose", "-f", "infrastructure.yml"]
    if run([*compose, "up", "-d", "--wait"]) != 0:
        return False, "docker compose up failed"
    if not test_db_url:
        return True, f"{TEST_DB_ENV} not set: no test database created"
    name = database_name(test_db_url)
    script = (
        f"psql -U $POSTGRES_USER -d $POSTGRES_DB -tAc \"SELECT 1 FROM pg_database WHERE datname='{name}'\" "
        f"| grep -q 1 || psql -U $POSTGRES_USER -d $POSTGRES_DB -c 'CREATE DATABASE {name}'"
    )
    if run([*compose, "exec", "-T", "postgres", "sh", "-c", script]) != 0:
        return False, f"could not create database {name}"
    return True, f"database {name} ready"


# ---------------------------------------------------------------------------

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the CI checks locally")
    parser.add_argument("--only", help=f"Comma-separated steps: {', '.join(STEPS)}")
    parser.add_argument("--skip", help="Comma-separated steps to skip")
    parser.add_argument("--infra", action="store_true", help="Start Postgres/Redis and create the test database first")
    args = parser.parse_args(argv)
    steps = select_steps(args.only, args.skip)

    dotenv = read_env_file(ROOT / ".env")
    env_keys = set(dotenv) | set(read_env_file(ROOT / ".env.example"))
    test_db_url = os.environ.get(TEST_DB_ENV) or dotenv.get(TEST_DB_ENV) or None
    test_redis_url = os.environ.get(TEST_REDIS_ENV) or dotenv.get(TEST_REDIS_ENV) or None
    docker = docker_command()
    files = git_files()
    results: list[StepResult] = []

    def record(name: str, action: Callable[[], tuple[bool | None, str]]) -> None:
        print(f"\n=== {name} ===", flush=True)
        started = time.monotonic()
        try:
            ok, detail = action()
        except Exception as error:  # report and keep going so the summary stays complete
            ok, detail = False, f"{type(error).__name__}: {error}"
        status = {True: "PASS", False: "FAIL", None: "SKIP"}[ok]
        results.append(StepResult(name, status, time.monotonic() - started, detail))

    with WslKeepAlive(docker), tempfile.TemporaryDirectory(prefix="p135-check-") as temp:
        if args.infra:
            record("infra", lambda: start_infra(docker, test_db_url))
        copy = Path(temp) / "repo"
        if {"tests", "eval-gate"} & set(steps):
            make_clean_copy(files, copy)
        test_env = ci_test_environment(dict(os.environ), env_keys, test_db_url, test_redis_url)
        actions: dict[str, Callable[[], tuple[bool | None, str]]] = {
            "secrets": lambda: step_secrets(files),
            "lint": step_lint,
            "docs": step_docs,
            "tests": lambda: step_tests(copy, test_env),
            "eval-gate": lambda: step_eval_gate(copy, test_env),
            "audit": step_audit,
            "frontend": step_frontend,
            "go": lambda: step_go(test_env),
        }
        for name in steps:
            record(name, actions[name])

    for name in STEPS:
        if name not in steps:
            results.append(StepResult(name, "SKIP", 0.0))
    print("\n=== Summary ===")
    for result in results:
        print(f"{result.status:<5} {result.name:<10} {result.seconds:6.1f}s  {result.detail}")
    failed = [result.name for result in results if result.status == "FAIL"]
    print("\nAll checks passed." if not failed else f"\nFailed: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Smoke-test a running P-135 stack (local Docker or a deployed server).

Usage:
    python scripts/smoke_test.py                                  # backend on http://127.0.0.1:8000
    python scripts/smoke_test.py --base-url https://api.example --frontend-url https://app.example
    SMOKE_ADMIN_EMAIL=... SMOKE_ADMIN_PASSWORD=... python scripts/smoke_test.py   # also checks login

Checks: /health is ok, the API routes are mounted, protected routes reject
anonymous calls, and (optionally) a dashboard login works and the frontend
answers. Standard library only, so it runs on a fresh server. Exit 1 on failure.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass

REQUIRED_ROUTES = ("/health", "/api/v1/auth/login", "/api/v1/auth/me")
PROTECTED_ROUTE = "/api/v1/auth/me"


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes

    def json(self):
        return json.loads(self.body.decode("utf-8"))


class SmokeError(Exception):
    pass


def request(url: str, *, method: str = "GET", payload: dict | None = None, token: str | None = None,
            timeout: float = 10.0) -> Response:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL is operator supplied
            return Response(resp.status, resp.read())
    except urllib.error.HTTPError as error:
        return Response(error.code, error.read())


def wait_until_healthy(base_url: str, *, attempts: int, delay: float, timeout: float,
                       sleep: Callable[[float], None] = time.sleep) -> Response:
    last_error = "no response"
    for attempt in range(1, attempts + 1):
        try:
            response = request(f"{base_url}/health", timeout=timeout)
            if response.status == 200:
                return response
            last_error = f"HTTP {response.status}"
        except (urllib.error.URLError, OSError) as error:
            last_error = str(getattr(error, "reason", error))
        if attempt < attempts:
            sleep(delay)
    raise SmokeError(f"/health not ready after {attempts} attempt(s): {last_error}")


def check_health(base_url: str, args) -> str:
    response = wait_until_healthy(base_url, attempts=args.attempts, delay=args.delay, timeout=args.timeout)
    body = response.json()
    if body.get("status") != "ok":
        raise SmokeError(f"/health returned {body!r}")
    return f"env={body.get('env', '?')}"


def check_routes(base_url: str, args) -> str:
    response = request(f"{base_url}/openapi.json", timeout=args.timeout)
    if response.status != 200:
        raise SmokeError(f"/openapi.json returned HTTP {response.status}")
    paths = set(response.json().get("paths", {}))
    missing = [route for route in REQUIRED_ROUTES if route not in paths]
    if missing:
        raise SmokeError(f"routes missing: {', '.join(missing)}")
    return f"{len(paths)} routes"


def check_auth_required(base_url: str, args) -> str:
    response = request(f"{base_url}{PROTECTED_ROUTE}", timeout=args.timeout)
    if response.status != 401:
        raise SmokeError(f"anonymous {PROTECTED_ROUTE} returned HTTP {response.status}, expected 401")
    return "anonymous call rejected"


def check_login(base_url: str, args) -> str:
    login = request(f"{base_url}/api/v1/auth/login", method="POST",
                    payload={"email": args.email, "password": args.password}, timeout=args.timeout)
    if login.status != 200:
        raise SmokeError(f"login returned HTTP {login.status}")
    token = login.json().get("access_token")
    if not token:
        raise SmokeError("login response has no access_token")
    me = request(f"{base_url}{PROTECTED_ROUTE}", token=token, timeout=args.timeout)
    if me.status != 200:
        raise SmokeError(f"{PROTECTED_ROUTE} with token returned HTTP {me.status}")
    return f"role={me.json().get('role', '?')}"


def check_frontend(_base_url: str, args) -> str:
    response = request(args.frontend_url, timeout=args.timeout)
    if response.status != 200:
        raise SmokeError(f"frontend returned HTTP {response.status}")
    return f"{len(response.body)} bytes"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smoke-test a running P-135 stack")
    parser.add_argument("--base-url", default=os.environ.get("SMOKE_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--frontend-url", default=os.environ.get("SMOKE_FRONTEND_URL"))
    parser.add_argument("--email", default=os.environ.get("SMOKE_ADMIN_EMAIL"))
    parser.add_argument("--password", default=os.environ.get("SMOKE_ADMIN_PASSWORD"))
    parser.add_argument("--attempts", type=int, default=30, help="Health polls before giving up")
    parser.add_argument("--delay", type=float, default=2.0, help="Seconds between health polls")
    parser.add_argument("--timeout", type=float, default=10.0, help="Per-request timeout in seconds")
    args = parser.parse_args(argv)
    if bool(args.email) != bool(args.password):
        parser.error("Give both --email and --password (or neither)")
    base_url = args.base_url.rstrip("/")

    checks: list[tuple[str, Callable]] = [
        ("health", check_health), ("routes", check_routes), ("auth-required", check_auth_required),
    ]
    if args.email:
        checks.append(("login", check_login))
    if args.frontend_url:
        checks.append(("frontend", check_frontend))

    failed = 0
    for name, check in checks:
        try:
            detail = check(base_url, args)
            print(f"PASS  {name:<14} {detail}")
        except (SmokeError, urllib.error.URLError, OSError, ValueError) as error:
            failed += 1
            print(f"FAIL  {name:<14} {error}")
            if name == "health":
                break  # nothing else can pass without a live backend
    skipped = [name for name, enabled in (("login", args.email), ("frontend", args.frontend_url)) if not enabled]
    if skipped:
        print(f"SKIP  {', '.join(skipped)} (not configured)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

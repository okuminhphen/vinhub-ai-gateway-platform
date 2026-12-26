"""Diễn tập chuyển traffic /v1 giữa Gateway Python và Gateway Go trên máy, theo docs/deploy/go-gateway-cutover.md.

Dựng đúng Compose, Nginx, tài khoản PostgreSQL và `go-share.sh` của production trong một project Docker riêng. Hãng
model và router là bản giả, không tốn tiền. Trong lúc giữ tải đều, script tăng tỷ lệ Go tới 100%, đưa về 0%, rồi dừng và
giết Gateway Go. Kết quả đối chiếu với log của Nginx và trace trong PostgreSQL. Mã thoát khác 0 khi có request rớt ngoài
bước giết Go, thiếu trace, hoặc quay về 0% lâu hơn một phút.

Cần Docker, `sh`, cổng 18080 trống, và hai image đã build:

    docker compose -f eval/gateway_baseline.compose.yml build gateway gateway-go
    python -m eval.rehearse_go_cutover
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiohttp

from eval.run_gateway_baseline import QUESTION, SYSTEM, Bench
from src.services.internal_auth import new_key_pair

ROOT = Path(__file__).parents[1]
DEPLOY = ROOT / "deploy/ec2"
PROJECT = "p135-cutover-rehearsal"
SITE = "http://127.0.0.1:18080"
LOG_LINE = re.compile(r'gateway=(\w+) status=(\d+) .*request=(\S+) upstream="([^"]*)"')
BACK, KILL = "Go 100% về 0%", "Giết Go đột ngột"
FILES = (DEPLOY / "compose.yml", DEPLOY / "compose.gateway.yml", ROOT / "eval/cutover_rehearsal.compose.yml")


def settings() -> dict[str, str]:
    """Cấu hình tổng hợp, chỉ dùng cho project này. Hai Gateway có khóa riêng như trên production."""
    python_key, python_public = new_key_pair("fastapi-rehearsal")
    go_key, go_public = new_key_pair("gateway-rehearsal")
    return {
        "EC2_BACKEND_IMAGE": "p135-gateway-baseline", "EC2_GATEWAY_IMAGE": "vinhub-gateway:bench",
        "EC2_FRONTEND_IMAGE": "unused", "EC2_ROUTER_IMAGE": "unused", "EC2_PROXY_BIND_HOST": "127.0.0.1",
        "POSTGRES_DB": "rehearsal", "POSTGRES_USER": "rehearsal", "POSTGRES_PASSWORD": os.urandom(16).hex(),
        "GATEWAY_DB_PASSWORD": os.urandom(32).hex(), "AUTH_SECRET": os.urandom(32).hex(), "APP_ENV": "production",
        "INTERNAL_AUTH_SIGNING_KEY": python_key, "GATEWAY_INTERNAL_AUTH_SIGNING_KEY": go_key,
        "INTERNAL_AUTH_PUBLIC_KEYS": f"{python_public},{go_public}",
        "IRT_ROUTER_AUTH_PUBLIC_KEYS": f"{python_public},{go_public}",
        "AUTH_ADMIN_EMAIL": "admin@example.test", "AUTH_ADMIN_PASSWORD": os.urandom(16).hex(),
        "ROUTER_URL": "http://upstream:9000/router", "ROUTER_MODE": "", "GATEWAY_LOG_LEVEL": "",
        "OPENAI_API_KEY": "synthetic", "GEMINI_API_KEY": "synthetic", "ANTHROPIC_API_KEY": "synthetic",
        "DEEPSEEK_API_KEY": "synthetic", "DASHSCOPE_API_KEY": "synthetic",
        "DATABASE_POOL_MAX_SIZE": "10", "TRACE_ASYNC_ENABLED": "true", "POLICY_CACHE_TTL_S": "5",
        "POLICY_STALE_MAX_S": "30", "GATEWAY_RATE_LIMIT_PER_MINUTE": "1000000",
    }


@dataclass
class Stack:
    env_file: Path
    env: dict[str, str] = field(default_factory=dict)

    def run(self, *command: str, stdin: str | None = None, check: bool = True) -> str:
        done = subprocess.run(
            command, cwd=DEPLOY, env={**os.environ, **self.env}, input=stdin, capture_output=True, text=True, encoding="utf-8",
        )
        if check and done.returncode:
            raise RuntimeError(f"{' '.join(command[-4:])}: {done.stderr[-800:]}")
        return done.stdout

    def compose(self, *command: str, **options: Any) -> str:
        files = [part for file in FILES for part in ("-f", str(file))]
        return self.run("docker", "compose", "--env-file", str(self.env_file), "-p", PROJECT, *files, *command, **options)

    def share(self, *arguments: str) -> str:
        return self.run("sh", "go-share.sh", *arguments).strip()

    def psql(self, statement: str, user: str = "rehearsal") -> str:
        """Tài khoản của Go phải đăng nhập bằng mật khẩu qua mạng, như Gateway."""
        host = ("-h", "postgres") if user != "rehearsal" else ()
        done = subprocess.run(
            ["docker", "compose", "--env-file", str(self.env_file), "-p", PROJECT,
             *(part for file in FILES for part in ("-f", str(file))), "exec", "-T", "-e", "PGPASSWORD", "postgres",
             "psql", *host, "-U", user, "-d", "rehearsal", "-Atc", statement],
            cwd=DEPLOY, env={**os.environ, "PGPASSWORD": self.env["GATEWAY_DB_PASSWORD"]}, capture_output=True, text=True, encoding="utf-8",
        )
        return (done.stdout + done.stderr).strip()


@dataclass
class Sent:
    started: float
    finished: float
    status: int  # 0 là mất kết nối
    request_id: str | None
    error: str = ""


class Load:
    """Gửi đều `rate` request mỗi giây, không chờ request trước xong."""

    def __init__(self, http: aiohttp.ClientSession, headers: dict[str, str], rate: float) -> None:
        self.http, self.headers, self.rate = http, headers, rate
        self.sent: list[Sent] = []
        self.running: set[asyncio.Task[None]] = set()

    async def one(self, index: int) -> None:
        started, status, request_id, error = time.time(), 0, None, ""
        body = {"model": "auto" if index % 2 else "irt_alibaba-qwen-flash", "messages": [
            {"role": "system", "content": SYSTEM}, {"role": "user", "content": QUESTION.format(mark=f"r{index}x")},
        ]}
        try:
            async with self.http.post("/v1/chat/completions", json=body, headers=self.headers) as response:
                await response.read()
                status, request_id = response.status, response.headers.get("x-request-id")
        except aiohttp.ClientError as lost:
            error = type(lost).__name__
        self.sent.append(Sent(started, time.time(), status, request_id, error))

    async def forever(self) -> None:
        start = time.perf_counter()
        for index in range(10**9):
            await asyncio.sleep(max(0.0, start + index / self.rate - time.perf_counter()))
            task = asyncio.create_task(self.one(index))
            self.running.add(task)
            task.add_done_callback(self.running.discard)


@dataclass
class Step:
    name: str
    started: float
    done: float
    running: int  # số request đang chạy lúc ra lệnh
    ended: float = 0.0


async def rehearse(stack: Stack, rate: float, seconds: float) -> dict[str, Any]:
    async with aiohttp.ClientSession(SITE, connector=aiohttp.TCPConnector(limit=0)) as http:
        os.environ.update({name: stack.env[name] for name in ("AUTH_ADMIN_EMAIL", "AUTH_ADMIN_PASSWORD")})
        bench = Bench(http, None)  # type: ignore[arg-type]
        await bench.login()
        load = Load(http, await bench.application("Cutover rehearsal", guarded=True), rate)
        steps: list[Step] = []

        async def step(name: str, action: Callable[[], Any], wait: float = seconds) -> None:
            started, running = time.time(), len(load.running)
            await asyncio.to_thread(action)
            steps.append(Step(name, started, time.time(), running))
            await asyncio.sleep(wait)
            steps[-1].ended = time.time()

        sender = asyncio.create_task(load.forever())
        for share in ("0", "5", "25", "50", "100"):
            await step(f"Go {share}%", lambda share=share: stack.share(share))
        await step(BACK, lambda: stack.share("0"))
        await step("Go 100% lần hai", lambda: stack.share("100"))
        await step("Dừng Go đúng cách", lambda: stack.compose("stop", "gateway"))
        await step("Bật lại Go", lambda: stack.compose("start", "gateway"), wait=max(seconds, 15))
        await step(KILL, lambda: stack.compose("kill", "gateway"))
        await step("Về 0% khi Go đã chết", lambda: stack.share("0"))
        sender.cancel()
        await asyncio.gather(*load.running)
    return await summarize(stack, load.sent, steps)


async def summarize(stack: Stack, sent: list[Sent], steps: list[Step]) -> dict[str, Any]:
    served = {}
    for line in stack.compose("logs", "--no-log-prefix", "proxy").splitlines():
        if match := LOG_LINE.search(line):
            chosen, _, request_id, upstream = match.groups()
            served[request_id] = "python thay go" if chosen == "go" and upstream.endswith(":8000") else chosen
    answered_by = {id(item): served.get(item.request_id or "", "?") for item in sent}
    rows = []
    for step in steps:
        mine = [item for item in sent if step.started <= item.started < step.ended]
        last_go = max((item.started for item in mine if answered_by[id(item)] == "go"), default=None)
        crossing = [item for item in sent if item.started < step.started < item.finished]
        rows.append({
            "step": step.name, "command_s": round(step.done - step.started, 1), "requests": len(mine),
            "served_by": dict(Counter(answered_by[id(item)] for item in mine)),
            # Theo lúc hỏng, vì request hỏng khi giết Go có thể đã bắt đầu từ bước trước.
            "failed": sum(item.status != 200 and step.started <= item.finished < step.ended for item in sent),
            "running_at_command": len(crossing), "running_failed": sum(item.status != 200 for item in crossing),
            "last_go_request_after_s": None if last_go is None else round(last_go - step.started, 1),
        })
    good = sum(item.status == 200 for item in sent)
    for _ in range(12):  # trace được ghi theo lô
        traces = int(stack.psql("SELECT count(*) FROM requests WHERE status = 'success'"))
        if traces >= good:
            break
        await asyncio.sleep(2)
    dropped = sum(row["failed"] for row in rows if row["step"] != KILL)
    back = next(row["last_go_request_after_s"] or 0 for row in rows if row["step"] == BACK)
    return {
        "passed": dropped == 0 and traces == good and back < 60,
        "lost_connections": dict(Counter(item.error for item in sent if item.error)),
        "requests": len(sent), "statuses": dict(Counter(item.status for item in sent)), "traces": traces, "steps": rows,
        "report": stack.share("report", "30m").splitlines(),
        "role": {
            "api_keys": stack.psql("SELECT count(*) FROM api_keys", "vinhub_gateway"),
            "requests": stack.psql("SELECT count(*) FROM requests", "vinhub_gateway"),
            "write": stack.psql("UPDATE applications SET status = 'active'", "vinhub_gateway"),
            "write_forced": stack.psql(
                "SET TRANSACTION READ WRITE; UPDATE applications SET status = 'active'", "vinhub_gateway"),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rate", type=float, default=12, help="request/giây")
    parser.add_argument("--seconds", type=float, default=8, help="thời gian giữ mỗi mức")
    parser.add_argument("--keep", action="store_true", help="không dọn các container khi xong")
    args = parser.parse_args()
    values = settings()
    with tempfile.TemporaryDirectory() as folder:
        env_file = Path(folder) / "rehearsal.env"
        env_file.write_text("".join(f"{name}={value}\n" for name, value in values.items()), encoding="utf-8")
        stack = Stack(env_file, {**values, "EC2_RUNTIME_ENV_FILE": str(env_file), "COMPOSE_PROJECT_NAME": PROJECT})
        try:
            # Cùng thứ tự với hướng dẫn: FastAPI chạy migration, tạo tài khoản, rồi mới bật Gateway Go.
            stack.compose("up", "-d", "upstream")
            stack.compose("up", "-d", "--wait", "proxy")
            stack.compose("exec", "-T", "-e", "GATEWAY_DB_PASSWORD", "postgres", "sh", "-c",
                          'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                          stdin=(DEPLOY / "postgres/gateway-role.sql").read_text(encoding="utf-8"))
            stack.compose("up", "-d", "--wait", "gateway")
            stack.psql("UPDATE providers SET verified_at = now(); UPDATE models SET verified_at = now()")
            result = asyncio.run(rehearse(stack, args.rate, args.seconds))
            print(json.dumps(result, ensure_ascii=False, indent=1))
        finally:
            stack.share("0") if stack.run("docker", "ps", "-q", "--filter", f"name={PROJECT}-proxy") else None
            if not args.keep:
                stack.compose("down", "-v")
    if not result["passed"]:
        raise SystemExit("Diễn tập không đạt")


if __name__ == "__main__":
    main()

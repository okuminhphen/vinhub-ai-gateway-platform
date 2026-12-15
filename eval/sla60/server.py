"""Temporary entrypoint. No production settings or real provider credentials."""

import asyncio
import json
import os
import secrets
import socket
import sys
import time
from contextvars import ContextVar
from pathlib import Path
from types import SimpleNamespace as Result

out = Path("/out")
app_id, _, auth = json.loads((out / "session").read_text())
assert os.environ["DATABASE_URL"] == "postgresql://postgres@db/zero"
os.environ.update(AUTH_SECRET=auth, F01_EXTERNAL_EGRESS_APP_IDS=app_id)
for vendor in ["GROQ", "OPENAI", "GEMINI", "ANTHROPIC", "DEEPSEEK", "DASHSCOPE"]:
    name = vendor + "_API_KEY"
    assert not os.environ.get(name)
    os.environ[name] = secrets.token_hex(24)

allowed = {
    (socket.gethostbyname("db"), 5432),
    (socket.gethostbyname("redis"), 6379),
    ("10.200.0.2", int(os.environ["ROUTER_URL"].split(":")[-1])),
}


def guard(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][:2] not in allowed:
        with open("/out/blocked", "a") as f:
            f.write("blocked\n")
        raise PermissionError("External connections disabled")


# Install egress guard before importing provider code.
sys.addaudithook(guard)
# ruff: noqa: E402
import httpx
import litellm
import uvicorn
from experiment import delay
from psycopg_pool import ConnectionPool

from src.main import app

borrow = ConnectionPool.getconn
give = ConnectionPool.putconn
held = set()


def take(pool, *args, **kwargs):
    t = time.perf_counter()
    c = borrow(pool, *args, **kwargs)
    held.add(id(c))
    with open("/out/pool", "a") as f:
        print(
            time.time(),
            round(1000 * (time.perf_counter() - t), 4),
            len(held),
            os.getpid(),
            socket.gethostname(),
            id(c),
            file=f,
        )
    return c


def put(pool, c, *args, **kwargs):
    held.discard(id(c))
    with open("/out/pool", "a") as f:
        print(time.time(), -1, len(held), os.getpid(), socket.gethostname(), id(c), file=f)
    return give(pool, c, *args, **kwargs)


ConnectionPool.getconn = take
ConnectionPool.putconn = put

state = ContextVar("scope")
record = ContextVar("record")
original = httpx.AsyncClient.request


async def measured(client, method, url, **opts):
    start = time.perf_counter()
    row = record.get(None)
    if row is not None and str(url).endswith("/route"):
        row["irt_start"] = time.time()
    try:
        response = await original(client, method, url, **opts)
        if str(url).endswith("/route"):
            row = record.get()
            row["worker"] = response.headers.get("x-irt-upstream")
            if response.status_code == 200:
                row["pick"] = response.json()["model"]
                row["irt_server_ms"] = response.json().get("latency_ms")
                row["chain"] = response.json().get("fallback_chain", [])[:2]
        return response
    finally:
        if str(url).endswith("/route"):
            record.get()["irt_ms"] = round((time.perf_counter() - start) * 1000, 3)


httpx.AsyncClient.request = measured


async def mock(**kwargs):
    row = record.get()
    row["calls"] += 1
    group = row["case"]
    rid = state.get()["state"]["request_id"]
    model = kwargs["model"].split("/")[-1]
    row.setdefault("replica", socket.gethostname())
    planned = delay(group, model, row["index"], row["calls"])
    cap = float(kwargs.get("timeout", 24))
    t = time.time()
    finished = False
    try:
        await asyncio.sleep(min(planned, cap))
        if planned >= cap:
            raise httpx.ReadTimeout("simulated attempt deadline")
        finished = True
    finally:
        with open("/out/mock.jsonl", "a") as f:
            print(json.dumps([t, time.time(), group, rid, model, planned, cap, finished, row["calls"]]), file=f)
    return Result(
        choices=[Result(message=Result(content="mock-ok"), finish_reason="stop")],
        usage=Result(prompt_tokens=40, completion_tokens=20, total_tokens=60),
    )


litellm.acompletion = mock


async def instrument(scope, receive, send):
    if scope["type"] != "http":
        return await app(scope, receive, send)
    row = {"case": dict(scope["headers"]).get(b"x-case", b"").decode(), "calls": 0}
    row["index"] = int(dict(scope["headers"]).get(b"x-index", b"0"))
    state.set(scope)
    record.set(row)

    async def respond(msg):
        if msg["type"] == "http.response.start":
            msg["headers"].append((b"x-measure", json.dumps(row).encode()))
        await send(msg)

    try:
        await app(scope, receive, respond)
    finally:
        if scope["path"] == "/v1/chat/completions":
            with open("/out/end.jsonl", "a") as file:
                print(json.dumps([time.time(), row["case"], scope.get("state", {}).get("request_id"), row]), file=file)


uvicorn.run(instrument, host="0.0.0.0", port=8000, access_log=False, log_level="warning")

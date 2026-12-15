"""Launch one isolated HTTPS wave. Persist counters only, never keys, prompts or bodies."""

import asyncio
import json
import ssl
import sys
import time
from pathlib import Path

import aiohttp

domain = "c5-app-t135.vinhub.duckdns.org"
base = "https://" + domain + ":8443"


def body_at(prompts, i):
    body = {k: v for k, v in prompts[i % len(prompts)].items() if k in ("model", "messages")}
    if i % 10 == 0:
        messages = [dict(m) for m in body["messages"]]
        user = next(m for m in reversed(messages) if m["role"] == "user")
        user["content"] += " Contact pilot-parity@example.test, 0901234567."
        body["messages"] = messages
    return body


async def main(case, count, rate):
    keys = json.loads(Path("session").read_text())
    assert len(set(keys)) == 150 and count % 10 == 0 and (rate == 0 or rate <= 100)
    prompts = json.loads(Path("prompts.json").read_text())
    assert len(prompts) == 304
    rows = []
    ctx = ssl.create_default_context(cafile="tls.crt")
    connector = aiohttp.TCPConnector(limit=0, ssl=ctx)
    async with aiohttp.ClientSession(
        connector=connector, timeout=aiohttp.ClientTimeout(total=75, ceil_threshold=100)
    ) as client:
        async with client.get(base + "/health") as res:
            assert res.status == 200
            await res.read()

        async def one(i):
            row = dict(i=i, t=time.time(), http=0, app=i % 150)
            start = time.monotonic()
            try:
                async with client.post(
                    base + "/v1/chat/completions",
                    headers={
                        "Authorization": "Bearer " + keys[i % 150],
                        "X-Case": case,
                        "X-Index": str(i),
                        "X-Gateway-Cache": "bypass",
                    },
                    json=body_at(prompts, i),
                    allow_redirects=False,
                ) as res:
                    raw = await res.read()
                    row["http"] = res.status
                    if res.status == 200:
                        data = json.loads(raw)
                        row["ok"] = data["choices"][0]["message"]["content"] == "mock-ok"
                        row["id"] = data["gateway_metadata"]["request_id"]
                    elif res.content_type == "application/json":
                        err = json.loads(raw).get("error", {})
                        if isinstance(err, dict):
                            row["code"] = err.get("code")
            except Exception as exc:
                row["exception"] = type(exc).__name__
            row["ms"] = round((time.monotonic() - start) * 1000, 3)
            rows.append(row)

        async def watch():
            while True:
                if Path("stop").exists() or Path("host.jsonl").stat().st_mtime < time.time() - 5:
                    raise RuntimeError("GCP safety stop")
                await asyncio.sleep(0.5)

        async def launch():
            start = time.monotonic()
            async with asyncio.TaskGroup() as tasks:
                for i in range(count):
                    if rate:
                        await asyncio.sleep(max(0, start + i / rate - time.monotonic()))
                    tasks.create_task(one(i))

        t = time.time()
        guard = asyncio.create_task(watch())
        work = asyncio.create_task(launch())
        await asyncio.wait([guard, work], return_when=asyncio.FIRST_COMPLETED)
        if guard.done():
            guard.result()
        guard.cancel()
        await work
        end = time.time()
        Path(case + ".json").write_text(json.dumps(dict(start=t, end=end, rate=rate, rows=rows)))
        print(
            case,
            len(rows),
            sum(x["http"] == 200 for x in rows),
            sum(x["http"] == 429 for x in rows),
            sum(x["ms"] > 60000 for x in rows),
            round(end - t, 2),
        )


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3])))

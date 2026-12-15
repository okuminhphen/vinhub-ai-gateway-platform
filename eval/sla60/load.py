import asyncio
import collections
import json
import math
import os
import sys
import time
from pathlib import Path

import aiohttp

out = Path("/out")
key = json.loads((out / "session").read_text())[1]
headers = {"Authorization": "Bearer " + key, "X-Gateway-Cache": "bypass"}
name = sys.argv[1]
count, ccu = map(int, sys.argv[2:4])
rps = float(sys.argv[4])
base = "http://backend:8000" if os.environ["ROUTER_URL"].endswith("8091") else "http://nginx"


def letters(i):
    return "".join(chr(97 + (i // 26**p) % 26) for p in range(5))


def prompt_for(index):
    suffix = name.encode().hex().translate(str.maketrans("0123456789", "ghijklmnop")) + letters(index)
    if name == "Variable":
        prompts = json.loads(Path("/bench/tasks.json").read_text())
        return "new", prompts[index % len(prompts)] + " Reference " + suffix
    return (
        "new",
        f"Summarize warehouse dispatch batch {suffix}. Most orders shipped but a small number are pending. Reply briefly.",
    )


rows = []


def quant(nums):
    nums = sorted(nums)
    return [nums[math.ceil(p * len(nums)) - 1] for p in (0.5, 0.95, 0.99)] if nums else []


async def one(client, index):
    case, prompt = prompt_for(index)
    row = {"i": index, "t": round(time.time(), 4), "http": 0}
    begin = time.monotonic()
    try:
        async with client.post(
            base + "/v1/chat/completions",
            trace_request_ctx=row,
            headers={"X-Case": name, "X-Index": str(index)},
            json={"model": "auto", "messages": [{"role": "user", "content": prompt}]},
        ) as resp:
            await resp.read()
            row["http"] = resp.status
            row.update(json.loads(resp.headers.get("x-measure", "{}")))
            data = await resp.json() if resp.status == 200 else {}
            meta = data.get("gateway_metadata", {})
            row.update(
                id=meta.get("request_id")
                or resp.headers.get("x-request-id")
                or data.get("error", {}).get("request_id"),
                model=data.get("model"),
                error=data.get("error", {}).get("code"),
                ok=resp.status == 200 and data["choices"][0]["message"]["content"] == "mock-ok",
            )
    except Exception as exc:
        row["exception"] = type(exc).__name__
        row["errno"] = getattr(exc, "errno", None)
        row["timeout"] = isinstance(exc, TimeoutError)
    row["ms"] = round(1000 * (time.monotonic() - begin), 2)
    rows.append(row)
    if len(rows) % 300 == 0:
        print(
            name,
            len(rows),
            quant(r["ms"] for r in rows[-300:]),
            collections.Counter(r["http"] for r in rows[-300:]),
            flush=True,
        )


async def main():
    epoch = time.time()
    start = time.monotonic()
    assert count == ccu or rps > 0
    index = iter(range(count))
    trace = aiohttp.TraceConfig()

    async def sent(session, ctx, params):
        ctx.trace_request_ctx["sent"] = time.time()

    trace.on_request_headers_sent.append(sent)
    async with aiohttp.ClientSession(
        trace_configs=[trace],
        headers=headers,
        connector=aiohttp.TCPConnector(limit=ccu),
        timeout=aiohttp.ClientTimeout(total=75, ceil_threshold=100),
    ) as client:

        async def worker():
            for i in index:
                if rps:
                    await asyncio.sleep(max(0, start + i / rps - time.monotonic()))
                if (out / "stop").exists():
                    return
                await one(client, i)

        await asyncio.gather(*(worker() for _ in range(ccu)))
    elapsed = time.monotonic() - start
    (out / (name + ".time")).write_text(json.dumps([epoch, epoch + elapsed]))
    if not name.startswith("A"):
        await asyncio.sleep(7)
    import gzip

    with gzip.open(out / (name + ".jsonl.gz"), "wt") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    (out / (name + ".json")).write_text(
        json.dumps(
            dict(
                count=len(rows),
                ok=sum(x["http"] == 200 for x in rows),
                rate=sum(x["http"] == 200 for x in rows) / elapsed,
                accepted=sum(x["http"] != 429 for x in rows),
                late=sum(x["ms"] > 60000 for x in rows),
                errors=sum(x["http"] == 0 or x["http"] >= 500 for x in rows),
            )
        )
    )


asyncio.run(main())

"""Các cảnh demo scale ngang của Gateway, chạy qua load balancer của deploy/scale-demo.

    python scripts/scale_demo.py balance      # request được chia cho các bản backend
    python scripts/scale_demo.py watch        # theo dõi từng giây khi tắt một bản hoặc đổi cấu hình
    python scripts/scale_demo.py load         # thông lượng và độ trễ theo số request đồng thời

Gateway key đọc từ biến môi trường P135_GATEWAY_KEY và không bao giờ được in ra.
Mọi lệnh chỉ gọi GET /v1/models.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import math
import os
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

import httpx

DEFAULT_URL = "http://127.0.0.1:8088"
KEY_ENV = "P135_GATEWAY_KEY"


@dataclass(frozen=True)
class Reply:
    status: int  # 0 khi không nhận được phản hồi
    upstream: str
    seconds: float
    body: dict
    error: str = ""


def upstream_of(headers) -> str:
    """Bản backend đã trả lời. Khi nginx chuyển bản, header liệt kê các bản đã thử; bản cuối là bản trả lời."""
    value = headers.get("x-upstream", "")
    return value.split(",")[-1].strip() or "không rõ"


def percentile(values: list[float], fraction: float) -> float:
    """Phân vị theo hạng gần nhất. Trả 0 khi không có mẫu."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = min(len(ordered), max(1, math.ceil(len(ordered) * fraction)))
    return ordered[rank - 1]


def model_digest(body: dict) -> str:
    """Dấu vân tay của danh sách model, để thấy các bản có trả cùng cấu hình không."""
    ids = sorted(item.get("id", "") for item in body.get("data", []))
    return f"{len(ids)} model/{hashlib.sha256(','.join(ids).encode()).hexdigest()[:4]}"


def tally(replies: list[Reply]) -> tuple[Counter, Counter]:
    """Đếm lượt thành công theo bản backend và lượt lỗi theo mã."""
    served = Counter(reply.upstream for reply in replies if reply.status == 200)
    failed = Counter(reply.error or str(reply.status) for reply in replies if reply.status != 200)
    return served, failed


def format_counts(counts: Counter) -> str:
    return "  ".join(f"{name} x{count}" for name, count in sorted(counts.items())) or "-"


async def list_models(client: httpx.AsyncClient) -> Reply:
    started = time.perf_counter()
    try:
        response = await client.get("/v1/models")
    except httpx.HTTPError as error:
        return Reply(0, "không rõ", time.perf_counter() - started, {}, type(error).__name__)
    try:
        body = response.json()
    except ValueError:
        body = {}
    code = ""
    if response.status_code != 200:
        code = str((body.get("error") or {}).get("code") or response.status_code)
    return Reply(response.status_code, upstream_of(response.headers), time.perf_counter() - started,
                 body if isinstance(body, dict) else {}, code)


async def scene_balance(client: httpx.AsyncClient, args) -> int:
    gate = asyncio.Semaphore(10)

    async def one():
        async with gate:
            return await list_models(client)

    replies = await asyncio.gather(*(one() for _ in range(args.requests)))
    served, failed = tally(replies)
    print(f"{args.requests} request GET /v1/models qua {args.base_url}")
    for name, count in sorted(served.items()):
        print(f"  {name:<22} {count:>4} lượt  {'#' * round(40 * count / args.requests)}")
    print(f"  lỗi: {format_counts(failed)}")
    print(f"Kết luận: {len(served)} bản backend cùng phục vụ, không bản nào cần biết request trước đó đi đâu.")
    return 0 if served and not failed else 1


async def scene_watch(client: httpx.AsyncClient, args) -> int:
    print(f"Mỗi giây gửi {args.rps} request GET /v1/models trong {args.seconds} giây.")
    print("Trong lúc này: tắt một bản backend, hoặc khoá app trong Dashboard, rồi xem dòng tiếp theo.")
    total_failed: Counter = Counter()
    for _ in range(args.seconds):
        tick = time.perf_counter()
        replies = await asyncio.gather(*(list_models(client) for _ in range(args.rps)))
        served, failed = tally(replies)
        total_failed.update(failed)
        digests = sorted({model_digest(reply.body) for reply in replies if reply.status == 200})
        print(f"  {datetime.now():%H:%M:%S}  {format_counts(served):<60} lỗi: {format_counts(failed):<22} "
              f"cấu hình: {' | '.join(digests) or '-'}")
        await asyncio.sleep(max(0.0, 1.0 - (time.perf_counter() - tick)))
    print(f"Tổng lỗi trong cả lượt theo dõi: {format_counts(total_failed)}")
    return 0


async def scene_load(client: httpx.AsyncClient, args) -> int:
    print(f"Tải GET /v1/models, mỗi mức {args.seconds} giây. Nhãn: {args.label}")
    print(f"  {'đồng thời':>10} {'req/giây':>10} {'p50 ms':>9} {'p95 ms':>9} {'lỗi':>6}  số bản trả lời")
    for concurrency in args.concurrency:
        replies: list[Reply] = []
        deadline = time.perf_counter() + args.seconds

        async def worker(deadline=deadline, replies=replies):
            while time.perf_counter() < deadline:
                replies.append(await list_models(client))

        started = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        elapsed = time.perf_counter() - started
        served, failed = tally(replies)
        latencies = [reply.seconds * 1000 for reply in replies if reply.status == 200]
        print(f"  {concurrency:>10} {len(latencies) / elapsed:>10.1f} {percentile(latencies, 0.50):>9.0f} "
              f"{percentile(latencies, 0.95):>9.0f} {sum(failed.values()):>6}  {len(served)}")
    return 0


SCENES = {"balance": scene_balance, "watch": scene_watch, "load": scene_load}


def parse_levels(value: str) -> list[int]:
    levels = [int(part) for part in value.split(",") if part.strip()]
    if not levels or min(levels) < 1:
        raise argparse.ArgumentTypeError("Dùng danh sách số nguyên dương, ví dụ 1,10,50")
    return levels


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Demo scale ngang của Gateway P-135")
    parser.add_argument("--base-url", default=os.getenv("P135_SCALE_DEMO_URL", DEFAULT_URL))
    scenes = parser.add_subparsers(dest="scene", required=True)
    scenes.add_parser("balance").add_argument("--requests", type=int, default=60)
    watch = scenes.add_parser("watch")
    watch.add_argument("--seconds", type=int, default=60)
    watch.add_argument("--rps", type=int, default=10)
    load = scenes.add_parser("load")
    load.add_argument("--concurrency", type=parse_levels, default=[1, 10, 50])
    load.add_argument("--seconds", type=int, default=10)
    load.add_argument("--label", default="chưa đặt nhãn")
    return parser


async def run(args) -> int:
    key = os.getenv(KEY_ENV, "").strip()
    if not key:
        print(f"Thiếu Gateway key. Đặt biến môi trường {KEY_ENV} rồi chạy lại.", file=sys.stderr)
        return 2
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=100)
    async with httpx.AsyncClient(
        base_url=args.base_url, headers={"Authorization": f"Bearer {key}"}, timeout=30, limits=limits,
    ) as client:
        probe = await list_models(client)
        if probe.status != 200:
            print(f"Không gọi được {args.base_url}/v1/models: HTTP {probe.status} {probe.error}", file=sys.stderr)
            return 2
        return await SCENES[args.scene](client, args)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    return asyncio.run(run(build_parser().parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())

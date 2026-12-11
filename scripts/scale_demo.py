"""Các cảnh demo scale ngang của Gateway, chạy qua load balancer của deploy/scale-demo.

    python scripts/scale_demo.py balance      # request được chia cho các bản backend
    python scripts/scale_demo.py cache        # miss ở một bản, hit ở bản khác
    python scripts/scale_demo.py ratelimit    # giới hạn đếm chung giữa các bản
    python scripts/scale_demo.py watch        # theo dõi từng giây khi tắt một bản hoặc đổi cấu hình
    python scripts/scale_demo.py load         # thông lượng và độ trễ theo số request đồng thời

Gateway key đọc từ biến môi trường P135_GATEWAY_KEY và không bao giờ được in ra.
`balance`, `watch` và `load` chỉ gọi GET /v1/models nên không tốn phí provider.
`cache` gọi provider đúng một lần. `ratelimit` chỉ gọi provider khi app chưa bật cache.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import math
import os
import secrets
import string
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
    headers: dict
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


def demo_prompt() -> str:
    # Mã chỉ gồm chữ cái để bộ lọc PII không coi là số định danh, nếu không request sẽ bỏ qua cache.
    code = "".join(secrets.choice(string.ascii_lowercase) for _ in range(6))
    return f"Trả lời đúng một từ: thủ đô của Việt Nam là gì? (mã demo {code})"


async def call(client: httpx.AsyncClient, method: str, path: str, json: dict | None = None) -> Reply:
    started = time.perf_counter()
    try:
        response = await client.request(method, path, json=json)
    except httpx.HTTPError as error:
        return Reply(0, "không rõ", time.perf_counter() - started, {}, {}, type(error).__name__)
    try:
        body = response.json()
    except ValueError:
        body = {}
    code = ""
    if response.status_code != 200:
        code = str((body.get("error") or {}).get("code") or response.status_code)
    return Reply(response.status_code, upstream_of(response.headers), time.perf_counter() - started,
                 body if isinstance(body, dict) else {}, dict(response.headers), code)


def chat(client: httpx.AsyncClient, prompt: str):
    return call(client, "POST", "/v1/chat/completions", {
        "model": "auto", "messages": [{"role": "user", "content": prompt}], "max_tokens": 16,
    })


def cache_state(reply: Reply) -> str:
    metadata = reply.body.get("gateway_metadata") or {}
    state = metadata.get("cache") or reply.headers.get("x-gateway-cache") or "?"
    reason = metadata.get("cache_bypass_reason")
    return f"{state} ({reason})" if reason else state


async def scene_balance(client: httpx.AsyncClient, args) -> int:
    gate = asyncio.Semaphore(10)

    async def one():
        async with gate:
            return await call(client, "GET", "/v1/models")

    replies = await asyncio.gather(*(one() for _ in range(args.requests)))
    served, failed = tally(replies)
    print(f"{args.requests} request GET /v1/models qua {args.base_url}")
    for name, count in sorted(served.items()):
        print(f"  {name:<22} {count:>4} lượt  {'#' * round(40 * count / args.requests)}")
    print(f"  lỗi: {format_counts(failed)}")
    print(f"Kết luận: {len(served)} bản backend cùng phục vụ, không bản nào cần biết request trước đó đi đâu.")
    return 0 if served and not failed else 1


async def scene_cache(client: httpx.AsyncClient, args) -> int:
    prompt = demo_prompt()
    print("Gửi cùng một prompt nhiều lần. Lượt đầu gọi provider, các lượt sau phải lấy từ Redis.")
    replies = []
    for index in range(args.repeats + 1):
        reply = await chat(client, prompt)
        replies.append(reply)
        metadata = reply.body.get("gateway_metadata") or {}
        source = metadata.get("cache_source_request_id") or "-"
        print(f"  lượt {index + 1}: HTTP {reply.status}  bản {reply.upstream:<20} cache={cache_state(reply):<24} "
              f"{reply.seconds * 1000:7.0f} ms  nguồn={source}")
        if reply.status != 200:
            print(f"  Dừng: Gateway trả lỗi {reply.error}.")
            return 1
    hits = [reply for reply in replies[1:] if cache_state(reply) == "hit"]
    if not hits:
        print("Không có lượt hit. Kiểm tra: policy của app đã bật cache, app có quyền egress, và backend có "
              "F01_RESPONSE_CACHE_KEY. Lý do bỏ qua nằm trong ngoặc ở cột cache.")
        return 1
    others = {reply.upstream for reply in hits} - {replies[0].upstream}
    print(f"Kết luận: {len(hits)}/{args.repeats} lượt lặp là hit"
          + (f", trong đó có lượt do bản khác trả ({', '.join(sorted(others))})." if others
             else ". Các lượt hit trùng bản với lượt miss; chạy lại để thấy bản khác trả."))
    return 0


async def scene_ratelimit(client: httpx.AsyncClient, args) -> int:
    prompt = demo_prompt()
    first = await chat(client, prompt)
    second = await chat(client, prompt)
    if first.status != 200 or second.status != 200:
        print(f"Dừng: hai lượt mồi trả {first.status} và {second.status} ({first.error or second.error}). "
              "Nếu là RATE_LIMIT_EXCEEDED, đợi 60 giây cho cửa sổ đếm trôi qua.")
        return 1
    if cache_state(second) != "hit" and not args.allow_provider_calls:
        print(f"Dừng: app chưa dùng được cache (cache={cache_state(second)}), nên {args.requests} request sẽ "
              "gọi provider thật. Bật cache cho app, hoặc thêm --allow-provider-calls nếu chấp nhận chi phí.")
        return 1
    replies = await asyncio.gather(*(chat(client, prompt) for _ in range(args.requests)))
    served, failed = tally(replies)
    limited = failed.pop("RATE_LIMIT_EXCEEDED", 0)
    retry_after = sorted({reply.headers.get("retry-after", "?") for reply in replies if reply.status == 429})
    print(f"Bắn {args.requests} request cùng lúc, sau 2 lượt mồi:")
    print(f"  qua: {sum(served.values())}  ({format_counts(served)})")
    print(f"  bị chặn 429: {limited}  Retry-After: {', '.join(retry_after) or '-'} giây")
    print(f"  lỗi khác: {format_counts(failed)}")
    passed = sum(served.values()) + 2
    print(f"Kết luận: {passed} lượt qua tính cả 2 lượt mồi, giới hạn của app là {args.limit} mỗi phút. "
          "Hai số bằng nhau nghĩa là các bản đếm chung một bộ đếm trong Redis.")
    if passed != args.limit:
        print("  Lệch có thể do còn request chat trong 60 giây trước đó, hoặc --limit khác cấu hình backend.")
    return 0 if limited and not failed else 1


async def scene_watch(client: httpx.AsyncClient, args) -> int:
    print(f"Mỗi giây gửi {args.rps} request GET /v1/models trong {args.seconds} giây.")
    print("Trong lúc này: tắt một bản backend, hoặc khoá app trong Dashboard, rồi xem dòng tiếp theo.")
    total_failed: Counter = Counter()
    for _ in range(args.seconds):
        tick = time.perf_counter()
        replies = await asyncio.gather(*(call(client, "GET", "/v1/models") for _ in range(args.rps)))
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
                replies.append(await call(client, "GET", "/v1/models"))

        started = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        elapsed = time.perf_counter() - started
        served, failed = tally(replies)
        latencies = [reply.seconds * 1000 for reply in replies if reply.status == 200]
        print(f"  {concurrency:>10} {len(latencies) / elapsed:>10.1f} {percentile(latencies, 0.50):>9.0f} "
              f"{percentile(latencies, 0.95):>9.0f} {sum(failed.values()):>6}  {len(served)}")
    return 0


SCENES = {"balance": scene_balance, "cache": scene_cache, "ratelimit": scene_ratelimit,
          "watch": scene_watch, "load": scene_load}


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
    scenes.add_parser("cache").add_argument("--repeats", type=int, default=5)
    limit = scenes.add_parser("ratelimit")
    limit.add_argument("--requests", type=int, default=100)
    limit.add_argument("--limit", type=int, default=60, help="GATEWAY_RATE_LIMIT_PER_MINUTE của backend")
    limit.add_argument("--allow-provider-calls", action="store_true")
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
        probe = await call(client, "GET", "/v1/models")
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

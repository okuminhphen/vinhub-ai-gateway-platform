"""Đo CPU, RAM và thời gian Gateway thêm vào mỗi request, cho Gateway Python và Gateway Go.

Các vai trò chạy trong container riêng của `eval/gateway_baseline.compose.yml`:

- `upstream`: hãng model và router giả, trả lời sau một khoảng chờ cố định.
- `gateway`: đúng `src.main:app`, chỉ đổi địa chỉ hãng sang `upstream`. Khi đo Gateway Go, tiến trình này cấp cấu
  hình và lưu trace như trên production.
- `load`: bắn tải và đọc CPU, RAM của tiến trình Gateway. Gateway Go là container `gateway-go`, build từ `gateway/`.

Vai trò `litellm` đo riêng CPU của bước gọi hãng, chạy trong container `gateway`.

Thời gian Gateway thêm vào = thời gian phía client đo được - thời gian `upstream` giữ chính request đó.
Bản giả ghi lại thời gian giữ từng request theo mã nằm trong prompt.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import os
import re
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODELS = ("qwen-flash", "gpt-5.6-luna", "gemini-3.1-flash-lite", "deepseek-v4-flash", "claude-sonnet-5-5")
CATALOG = {
    "qwen-flash": "irt_alibaba-qwen-flash", "gpt-5.6-luna": "irt_openai-gpt-5-6-luna",
    "gemini-3.1-flash-lite": "irt_google-gemini-3-1-flash-lite",
    "deepseek-v4-flash": "irt_deepseek-deepseek-v4-flash", "claude-sonnet-5-5": "irt_anthropic-claude-sonnet-5-5",
}
MARK = re.compile(r"mã (r\d+x)")
PROVIDER_DELAY_S, ROUTER_DELAY_S = float(os.getenv("PROVIDER_DELAY_S", "0.3")), 0.02
RAMP_S = 3.0
# Câu hỏi cỡ request thật của ứng dụng hỗ trợ khách hàng, có một email và một số điện thoại để bộ che làm việc.
SYSTEM = (
    "Bạn là trợ lý chăm sóc khách hàng của một cửa hàng điện máy. Trả lời ngắn gọn, lịch sự, chỉ dùng thông tin "
    "trong chính sách sau. Đổi trả trong 30 ngày nếu còn hóa đơn. Bảo hành 12 tháng với hàng điện tử, 24 tháng với "
    "tủ lạnh và máy giặt. Giao hàng nội thành trong 4 giờ, ngoại tỉnh từ 2 đến 4 ngày. "
) * 3
QUESTION = (
    "Yêu cầu mã {mark}. Tôi mua máy giặt hôm 12 tháng trước, email khach.hang@example.test, số 0912345678. Máy kêu to "
    "khi vắt, tôi muốn hỏi còn bảo hành không và cần mang giấy tờ gì. Nếu phải sửa thì mất bao lâu?"
)


# --- upstream -------------------------------------------------------------------------------------------------

def run_upstream() -> None:
    from aiohttp import web

    held: dict[str, float] = defaultdict(float)

    async def hold(request: web.Request, delay_s: float) -> tuple[dict[str, Any], str]:
        started = time.perf_counter()
        raw = await request.text()
        await asyncio.sleep(delay_s)
        body = json.loads(raw)
        # Body có thể viết tiếng Việt dạng \u, nên tìm mã trong nội dung đã giải mã.
        if mark := MARK.search(json.dumps(body, ensure_ascii=False)):
            held[mark[1]] += time.perf_counter() - started
        return body, raw

    async def openai(request: web.Request) -> web.Response:
        body, _ = await hold(request, PROVIDER_DELAY_S)
        return web.json_response({
            "id": "x", "object": "chat.completion", "created": 1_800_000_000, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": ANSWER}}],
            "usage": {"prompt_tokens": 400, "completion_tokens": 120, "total_tokens": 520},
        })

    async def gemini(request: web.Request) -> web.Response:
        await hold(request, PROVIDER_DELAY_S)
        return web.json_response({
            "candidates": [{"index": 0, "finishReason": "STOP", "content": {"role": "model", "parts": [{"text": ANSWER}]}}],
            "usageMetadata": {"promptTokenCount": 400, "candidatesTokenCount": 120, "totalTokenCount": 520},
        })

    async def route(request: web.Request) -> web.Response:
        body, _ = await hold(request, ROUTER_DELAY_S)
        order = [name for name in MODELS if name in body["candidates"]]
        return web.json_response({
            "model": order[0], "mode": body.get("mode"), "tau": None, "P": {name: 0.8 for name in order},
            "fallback_chain": order, "reason": "baseline",
        })

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "order_cheap_to_expensive": MODELS, "disabled_models": []})

    async def models(_request: web.Request) -> web.Response:
        return web.json_response({"models": [{"name": m, "api_model": m, "enabled": True} for m in MODELS]})

    async def latency(_request: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def timings(_request: web.Request) -> web.Response:
        taken = dict(held)
        held.clear()
        return web.json_response(taken)

    app = web.Application()
    app.add_routes([
        web.get("/router/health", health), web.get("/router/models", models), web.post("/router/route", route),
        web.post("/router/latency", latency), web.get("/timings", timings),
        web.post("/gemini/models/{model}", gemini), web.post("/{vendor}/chat/completions", openai),
    ])
    web.run_app(app, port=9000, access_log=None, print=None)


ANSWER = "Máy giặt của anh chị còn bảo hành 24 tháng. Vui lòng mang hóa đơn, thời gian sửa từ 3 đến 5 ngày. " * 5


# --- gateway --------------------------------------------------------------------------------------------------

def run_gateway() -> None:
    import uvicorn

    from tests.contract.python_gateway import redirect_providers

    redirect_providers(os.environ["UPSTREAM_URL"])
    # Như lệnh chạy trong Dockerfile.
    uvicorn.run("src.main:app", host="0.0.0.0", port=8000)  # noqa: S104 - chỉ mở trong mạng kín


# --- load -----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Process:
    """Một tiến trình trong không gian pid dùng chung của các container."""

    pid: int

    @classmethod
    def find(cls, program: str) -> Process:
        for folder in Path("/proc").glob("[0-9]*"):
            try:
                if (folder / "cmdline").read_bytes().split(b"\0")[0] == program.encode():
                    return cls(int(folder.name))
            except OSError:  # tiến trình vừa kết thúc
                continue
        raise RuntimeError(f"{program} is not running")

    def cpu_seconds(self) -> float:
        fields = Path(f"/proc/{self.pid}/stat").read_text().rpartition(")")[2].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")

    def memory_mib(self, name: str) -> float:
        lines = Path(f"/proc/{self.pid}/status").read_text().splitlines()
        return round(int(next(line for line in lines if line.startswith(name)).split()[1]) / 1024, 1)


@dataclass
class Target:
    """Một Gateway cần đo. `clients` là số request giữ đồng thời, đủ để tiến trình luôn bận."""

    url: str
    process: Process
    clients: int
    rates: list[float]
    idle: float = 0.0


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(len(ordered) * share))], 1)


class Bench:
    """`http` là FastAPI, nơi có Management API."""

    def __init__(self, http: Any, backend: Process) -> None:
        self.http, self.backend = http, backend
        self.backend_idle = 0.0
        self.marks = itertools.count()

    async def manage(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        async with self.http.request(method, f"/api/v1{path}", json=body, headers=self.admin) as response:
            assert response.ok, await response.text()
            return await response.json()

    async def login(self) -> None:
        body = {"email": os.environ["AUTH_ADMIN_EMAIL"], "password": os.environ["AUTH_ADMIN_PASSWORD"]}
        async with self.http.post("/api/v1/auth/login", json=body) as response:
            assert response.ok, await response.text()
            self.admin = {"Authorization": f"Bearer {(await response.json())['access_token']}"}

    async def activate(self, kind: str, draft: dict[str, Any]) -> None:
        await self.manage("POST", f"/admin/{kind}/{draft['id']}/activate",
                          {"version": draft["version"], "confirm": True, "reason": "Baseline measurement setup"})

    async def application(self, name: str, *, guarded: bool) -> dict[str, str]:
        # Chạy lại trên cụm đang bật thì tên cũ vẫn còn.
        name = f"{name} {time.time_ns()}"
        app = await self.manage("POST", "/applications", {"name": name})
        await self.manage("PATCH", f"/applications/{app['id']}", {"allow_external_egress": True})
        key = await self.manage("POST", f"/applications/{app['id']}/keys", {"name": "bench"})
        await self.activate("routing-policies", await self.manage("POST", "/admin/routing-policies", {
            "name": f"{name} policy", "application_id": app["id"],
            "smart_routing": {"allowed_model_ids": list(CATALOG.values())},
        }))
        if guarded:
            await self.activate("guardrail-policies", await self.manage("POST", "/admin/guardrail-policies", {
                "name": f"{name} guardrail", "application_id": app["id"],
                # Không có regex tự viết: app có regex thì Gateway Go giao cho Python xử lý.
                "content_filter": {"enabled": True, "blocked_keywords": ["mật khẩu quản trị", "hợp đồng nội bộ"]},
                "output_guard": {"enabled": True, "blocked_keywords": ["giá vốn"]},
            }))
        return {"Authorization": f"Bearer {key['key']}"}

    async def request(self, target: Target, headers: dict[str, str], model: str) -> tuple[str, float, int]:
        mark = f"r{next(self.marks)}x"
        body = {"model": model, "messages": [
            {"role": "system", "content": SYSTEM}, {"role": "user", "content": QUESTION.format(mark=mark)},
        ]}
        started = time.perf_counter()
        async with self.http.post(f"{target.url}/v1/chat/completions", json=body, headers=headers) as response:
            await response.read()
            return mark, time.perf_counter() - started, response.status

    async def held(self) -> dict[str, float]:
        async with self.http.get(f"{os.environ['UPSTREAM_URL']}/timings") as response:
            return await response.json()

    async def steady(
        self, target: Target, headers: dict[str, str], model: str, rate: float, seconds: float,
    ) -> dict[str, Any]:
        """Nhịp đều, không chờ request trước xong. Dùng để đo CPU mỗi request và thời gian thêm vào."""
        await self.held()
        start, cpu, behind = time.perf_counter(), target.process.cpu_seconds(), self.backend.cpu_seconds()
        tasks = []
        for index in range(int(rate * seconds)):
            await asyncio.sleep(max(0.0, start + index / rate - time.perf_counter()))
            tasks.append(asyncio.create_task(self.request(target, headers, model)))
        results = await asyncio.gather(*tasks)
        # Trace được ghi theo lô mỗi 5 giây, nên tính cả lượt ghi sau request cuối.
        await asyncio.sleep(5.5)
        used, behind = target.process.cpu_seconds() - cpu, self.backend.cpu_seconds() - behind
        elapsed, held = time.perf_counter() - start, await self.held()
        added = [(taken - held[mark]) * 1000 for mark, taken, status in results if status == 200]
        run = {
            "requests": len(results), "failed": sum(status != 200 for *_, status in results),
            "cpu_ms_per_request": round((used - target.idle * elapsed) / len(results) * 1000, 2),
            "added_ms_p50": percentile(added, 0.5), "added_ms_p95": percentile(added, 0.95),
            "rss_mib": target.process.memory_mib("VmRSS"),
        }
        if target.process != self.backend:
            # Phần FastAPI vẫn làm cho request của Gateway Go: lưu trace và cấp cấu hình.
            run["fastapi_cpu_ms_per_request"] = round((behind - self.backend_idle * elapsed) / len(results) * 1000, 2)
        return run

    async def saturate(self, target: Target, headers: dict[str, str], model: str, seconds: float) -> dict[str, Any]:
        """Giữ đủ số request đang chờ để Gateway luôn bận, rồi đếm số request xong mỗi giây."""
        done = failed = 0
        # Bỏ vài giây đầu, khi mọi client cùng gửi request thứ nhất.
        start = time.perf_counter() + RAMP_S

        async def client() -> None:
            nonlocal done, failed
            while time.perf_counter() - start < seconds:
                _, _, status = await self.request(target, headers, model)
                # Lỗi được đếm cả lúc khởi động, vì đó là lúc tải ập tới đột ngột nhất.
                failed += status != 200
                done += status == 200 and 0 <= time.perf_counter() - start < seconds

        workers = [asyncio.create_task(client()) for _ in range(target.clients)]
        await asyncio.sleep(RAMP_S)
        cpu = target.process.cpu_seconds()
        await asyncio.sleep(seconds)
        used = target.process.cpu_seconds() - cpu
        await asyncio.gather(*workers)
        return {
            "requests_per_second": round(done / seconds, 1), "failed": failed, "cpu_cores": round(used / seconds, 2),
            "rss_mib": target.process.memory_mib("VmRSS"),
        }


async def run_load(args: argparse.Namespace) -> None:
    import aiohttp

    connector = aiohttp.TCPConnector(limit=0)
    backend_url = os.environ["GATEWAY_URL"]
    async with aiohttp.ClientSession(backend_url, connector=connector) as http:
        await healthy(http, backend_url)
        backend = Process(1)
        targets = {"python": Target(backend_url, backend, args.clients, [args.rate])}
        if go_url := os.getenv("GATEWAY_GO_URL"):
            await healthy(http, go_url)
            targets["go"] = Target(go_url, Process.find("/gateway"), args.go_clients, [args.rate, args.go_rate])
        import psycopg

        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            conn.execute("UPDATE providers SET verified_at = now()")
            conn.execute("UPDATE models SET verified_at = now()")

        bench = Bench(http, backend)
        await bench.login()
        plain = await bench.application("Baseline", guarded=False)
        guarded = await bench.application("Baseline guarded", guarded=True)
        cases = {
            "model cụ thể": (plain, CATALOG["qwen-flash"]), "auto": (plain, "auto"),
            "auto + guardrail": (guarded, "auto"),
        }
        for target, (headers, model) in itertools.product(targets.values(), cases.values()):
            warm = await asyncio.gather(*(bench.request(target, headers, model) for _ in range(20)))
            assert {status for *_, status in warm} == {200}, warm
        await asyncio.sleep(6)
        before = {name: target.process.cpu_seconds() for name, target in targets.items()}
        await asyncio.sleep(5)
        report: dict[str, Any] = {"seconds": args.seconds, "targets": {}}
        for name, target in targets.items():
            target.idle = (target.process.cpu_seconds() - before[name]) / 5
            report["targets"][name] = {
                "clients": target.clients, "idle_cpu_cores": round(target.idle, 4),
                "idle_rss_mib": target.process.memory_mib("VmRSS"), "cases": {},
            }
        bench.backend_idle = targets["python"].idle
        steady: dict[tuple[str, str, float], list[dict[str, Any]]] = defaultdict(list)
        full: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        # Xen kẽ các tình huống và hai Gateway để tải nền của máy ảnh hưởng đều.
        for _ in range(args.runs):
            for (case, (headers, model)), (name, target) in itertools.product(cases.items(), targets.items()):
                for rate in target.rates:
                    steady[name, case, rate].append(await bench.steady(target, headers, model, rate, args.seconds))
        for _ in range(args.runs):
            for (case, (headers, model)), (name, target) in itertools.product(cases.items(), targets.items()):
                full[name, case].append(await bench.saturate(target, headers, model, args.seconds))
        for (name, case), runs in full.items():
            report["targets"][name]["cases"][case] = {
                "steady": {str(rate): summary(steady[name, case, rate]) for rate in targets[name].rates},
                "saturated": summary(runs),
            }
        for name, target in targets.items():
            report["targets"][name]["peak_rss_mib"] = target.process.memory_mib("VmHWM")
        print(json.dumps(report, ensure_ascii=False, indent=1))


async def healthy(http: Any, url: str) -> None:
    import aiohttp

    for _ in range(180):
        try:
            async with http.get(f"{url}/health") as response:
                if response.ok:
                    return
        except aiohttp.ClientError:
            pass
        await asyncio.sleep(1)
    raise RuntimeError(f"{url} did not become healthy")


def summary(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Giá trị giữa của mỗi số đo, kèm giá trị từng lượt."""
    return {name: {"median": statistics.median(values), "runs": values}
            for name in runs[0] if (values := [run[name] for run in runs])}


# --- litellm --------------------------------------------------------------------------------------------------

async def run_litellm(calls: int = 200) -> None:
    """CPU của riêng bước gọi hãng, so với gửi cùng nội dung bằng httpx."""
    import httpx

    from src.services.litellm_provider import LiteLLMProvider, ModelBinding
    from tests.contract.python_gateway import redirect_providers

    redirect_providers(os.environ["UPSTREAM_URL"])
    model = "qwen-flash"
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": QUESTION.format(mark="0")}]
    provider = LiteLLMProvider({model: ModelBinding(
        vendor="alibaba", model_name=model, api_key="synthetic", max_output_tokens=2048, timeout_seconds=30,
        max_input_tokens=32768,
    )})

    async def cost(call: Any) -> float:
        await asyncio.gather(*(call() for _ in range(20)))
        started = time.process_time()
        for _ in range(calls // 20):
            await asyncio.gather(*(call() for _ in range(20)))
        return round((time.process_time() - started) / calls * 1000, 2)

    payload = json.dumps({"messages": messages, "temperature": 0.2}, ensure_ascii=False)
    async with httpx.AsyncClient() as http:
        url = f"{os.environ['UPSTREAM_URL']}/alibaba/chat/completions"
        body = {"model": model, "messages": messages, "temperature": 0.2, "max_tokens": 2048}
        print(json.dumps({
            "litellm_cpu_ms": await cost(lambda: provider.invoke(model, payload)),
            "httpx_cpu_ms": await cost(lambda: http.post(url, json=body)),
        }))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("role", choices=("upstream", "gateway", "load", "litellm"))
    parser.add_argument("--rate", type=float, default=16, help="request/giây khi đo nhịp đều")
    parser.add_argument("--go-rate", type=float, default=65, help="nhịp đều thứ hai, chỉ đo với Gateway Go")
    parser.add_argument("--clients", type=int, default=24, help="số request giữ đồng thời khi đo mức tối đa")
    parser.add_argument("--go-clients", type=int, default=200, help="như --clients, với Gateway Go")
    parser.add_argument("--seconds", type=float, default=10, help="thời gian mỗi lượt đo")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.role == "upstream":
        run_upstream()
    elif args.role == "gateway":
        run_gateway()
    else:
        asyncio.run(run_load(args) if args.role == "load" else run_litellm())


if __name__ == "__main__":
    main()

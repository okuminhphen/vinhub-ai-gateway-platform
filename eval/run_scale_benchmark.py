"""Benchmark scale ngang của Gateway: cùng một tải, trước và sau khi thêm pool và thêm bản backend.

Script tự dựng một schema tạm trên PostgreSQL test, khởi động các bản backend thật
(`eval/scale_bench_server.py`), bắn tải vào `POST /v1/chat/completions` rồi ghi kết quả:

- `eval/results/gateway-scale-benchmark-irt/REPORT.md`
- `eval/results/gateway-scale-benchmark-irt/report.json`

Provider là bản giả trong backend, router IRT chạy local. Không tốn phí và không có dữ liệu
nào ra khỏi máy. PostgreSQL, Redis và toàn bộ đường xử lý request của Gateway là thật.

    python eval/run_scale_benchmark.py
    python eval/run_scale_benchmark.py --seconds 5 --concurrency 10,50 --upstream-ms 0,2000
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import math
import os
import platform
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_OUTPUT_DIR = Path("eval/results/gateway-scale-benchmark-irt")
DEFAULT_REDIS_URL = "redis://127.0.0.1:6379/15"
DEFAULT_CONFIGS = "1x0@develop,1x10@develop,3x0@develop,3x10@develop,3x10,6x10"
LEGACY_SUFFIX = "@develop"
# Mức provider từ ngưỡng này trở lên chỉ đo cho cấu hình đầu và cuối, trừ khi có --full-matrix.
SLOW_UPSTREAM_MS = 5000
DEFAULT_CONCURRENCY = "10,100,500"
DEFAULT_UPSTREAM_MS = "0,20,2000,8000"
APPLICATION_NAME = "p135-scale-bench"
RATE_LIMIT_KEY_PREFIX = "p135:gateway-rate"
CLIENT_TIMEOUT_SECONDS = 30.0
# Ngưỡng chốt trước khi đo. Overhead = độ trễ đo được trừ thời gian provider giả.
LAG_OVERHEAD_P95_MS = 2000.0
DOWN_ERROR_RATE = 0.05
IRT_DEFAULT_FALLBACK_WARN_RATE = 0.05
# Số phiên PostgreSQL mới mỗi giây do tiến trình khác mở, đo lúc các bản backend đang nghỉ.
NOISE_SESSIONS_PER_SECOND = 1.0
# Phần CPU cả máy do chương trình khác dùng, đo lúc backend và máy bắn tải đang nghỉ.
NOISE_CPU_FRACTION = 0.15
# Một tiến trình Python bắn tải bị nghẽn ở chính nó khi giữ quá nhiều kết nối, nên tải được chia cho nhiều tiến trình.
CONNECTIONS_PER_LOAD_PROCESS = 50
DEFAULT_LOAD_PROCESSES = 8
CHAT_PATH = "/v1/chat/completions"
ECHO_PATH = "/_bench/echo"
# Thông lượng đo được vượt tỉ lệ này của trần máy bắn tải thì có thể do máy bắn tải giới hạn.
CEILING_SHARE = 0.7
CEILING_SECONDS = 5.0
LEVEL_NAMES = ("Bình thường", "Nhiều", "Cực nhiều")
from eval.scale_bench_prompts import PROMPTS  # noqa: E402
from eval.scale_bench_report import merge_fake_comparison, render_live_section, render_router_section  # noqa: E402

BENCH_MODELS = ("irt_alibaba-qwen-flash", "irt_google-gemini-3-1-flash-lite", "irt_openai-gpt-5-6-luna")
DEFAULT_ROUTER_MODEL = "qwen-flash"
BASELINE_DEVELOP_SHA = "0e66f0411e04321815204e5a99337adb604e77a0"
STRIP_PREFIXES = (
    "ROUTER_", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "LANGSMITH_", "LANGCHAIN_", "OTEL_",
    "F01_", "F02_", "F03_", "F04_", "F05_", "LANGFUSE_", "LIVE_DEMO_", "AUTH_", "JEV_",
    "DATABASE_", "GATEWAY_", "SCALE_DEMO_", "P135_",
)
STRIP_NAMES = frozenset({
    "OPENAI_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "TYPESAFE_API_KEY", "OPENROUTER_API_KEY",
    "PROVIDER_CREDENTIAL_ENCRYPTION_KEY", "REDIS_URL", "APP_ENV", "CORS_ORIGINS",
    "ANTHROPIC_API_KEY", "DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY",
})

@dataclass(frozen=True, slots=True)
class Sample:
    latency_ms: float
    outcome: str
    request_id: str | None = None


class BenchmarkError(RuntimeError):
    """Lỗi có lời giải thích cho người chạy, in ra không kèm traceback."""


# ---------------------------------------------------------------------------
# Phần tính toán thuần: không I/O, có unit test.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BenchConfig:
    replicas: int
    pool: int
    # True: backend chạy đường đọc PostgreSQL như nhánh develop. False: chạy code đã sửa.
    legacy: bool = False

    @property
    def key(self) -> str:
        return f"{self.replicas}x{self.pool}" + (LEGACY_SUFFIX if self.legacy else "")

    @property
    def label(self) -> str:
        pool = f"pool {self.pool}" if self.pool else "không pool"
        code = "code hiện tại" if self.legacy else "code đã sửa"
        return f"{self.replicas} bản, {pool}, {code}"

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "replicas": self.replicas, "pool": self.pool, "legacy": self.legacy}


def parse_configs(text: str) -> list[BenchConfig]:
    configs = []
    for item in (part.strip() for part in text.split(",")):
        if not item:
            continue
        legacy = item.endswith(LEGACY_SUFFIX)
        replicas, _, pool = item.removesuffix(LEGACY_SUFFIX).partition("x")
        if not (replicas.isdigit() and pool.isdigit()) or int(replicas) < 1:
            raise BenchmarkError(
                f"Cấu hình '{item}' sai dạng. Dùng <số bản>x<trần pool>, ví dụ 3x10, thêm {LEGACY_SUFFIX} cho code hiện tại."
            )
        config = BenchConfig(int(replicas), int(pool), legacy)
        if config not in configs:
            configs.append(config)
    if not configs:
        raise BenchmarkError("Cần ít nhất một cấu hình.")
    return configs


def parse_numbers(text: str, name: str, *, minimum: int) -> list[int]:
    try:
        values = [int(part) for part in text.split(",") if part.strip()]
    except ValueError:
        raise BenchmarkError(f"{name} phải là các số nguyên cách nhau bằng dấu phẩy.") from None
    if not values or min(values) < minimum:
        raise BenchmarkError(f"{name} cần ít nhất một giá trị và mọi giá trị phải từ {minimum} trở lên.")
    return list(dict.fromkeys(values))


def percentile(values: list[float], percent: float) -> float:
    """Phân vị theo hạng gần nhất. Danh sách rỗng trả 0."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(percent / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def planned_cells(
    configs: list[BenchConfig], levels: list[int], upstreams: list[int], *, full: bool = False,
) -> list[tuple[BenchConfig, int, int]]:
    """Thứ tự các lượt đo. Mức provider chậm chỉ đo ở cấu hình đầu và cuối để tiết kiệm thời gian."""
    cells = []
    for config in configs:
        ends = config in (configs[0], configs[-1])
        cells += [
            (config, upstream, concurrency) for upstream in upstreams
            if full or ends or upstream < SLOW_UPSTREAM_MS for concurrency in levels
        ]
    return cells


def remaining_cells(
    plan: list[tuple[BenchConfig, int, int]], measured: list[dict[str, Any]],
) -> list[tuple[BenchConfig, int, int]]:
    """Bỏ các lượt đã có số trong báo cáo cũ, để đo tiếp sau khi bị ngắt giữa chừng."""
    done = {(cell["config"], cell["upstream_ms"], cell["concurrency"]) for cell in measured}
    return [item for item in plan if (item[0].key, item[1], item[2]) not in done]


def load_shares(concurrency: int, processes: int) -> list[int]:
    """Chia số request đồng thời cho các tiến trình bắn tải, lệch nhau nhiều nhất một."""
    count = max(1, min(processes, math.ceil(concurrency / CONNECTIONS_PER_LOAD_PROCESS)))
    share, extra = divmod(concurrency, count)
    return [share + (1 if index < extra else 0) for index in range(count)]


def duration_for(seconds: float, upstream_ms: float) -> float:
    """Mỗi lượt đo dài ít nhất sáu lần thời gian provider, để có đủ vòng request."""
    return max(float(seconds), 6 * upstream_ms / 1000)


def summarize(samples: list[Sample], wall_seconds: float, *, simulated_ms: float) -> dict[str, Any]:
    """Gộp các mẫu (độ trễ ms, kết quả) của một lượt đo. Phân vị chỉ tính trên request thành công."""
    ok = [sample.latency_ms for sample in samples if sample.outcome == "ok"]
    errors = Counter(sample.outcome for sample in samples if sample.outcome != "ok")
    total = len(samples)
    overhead = [max(latency - simulated_ms, 0.0) for latency in ok]
    return {
        "requests": total,
        "ok": len(ok),
        "errors": dict(sorted(errors.items())),
        "error_rate": (total - len(ok)) / total if total else 1.0,
        "rps": len(ok) / wall_seconds if wall_seconds > 0 else 0.0,
        "p50_ms": percentile(ok, 50),
        "p95_ms": percentile(ok, 95),
        "p99_ms": percentile(ok, 99),
        "overhead_p50_ms": percentile(overhead, 50),
        "overhead_p95_ms": percentile(overhead, 95),
    }


def verdict(cell: dict[str, Any]) -> str:
    if cell.get("server_exited") or cell["ok"] == 0 or cell["error_rate"] > DOWN_ERROR_RATE:
        return "sập"
    if cell["overhead_p95_ms"] > LAG_OVERHEAD_P95_MS:
        return "lag"
    return "ổn"


def scoped_url(url: str, schema: str, application_name: str = APPLICATION_NAME) -> str:
    """Gắn search_path của schema tạm và tên ứng dụng vào DSN, để mọi kết nối của backend đo nhận diện được."""
    parts = urlsplit(url)
    options = dict(parse_qsl(parts.query))
    options["options"] = f"-csearch_path={schema}"
    options["application_name"] = application_name
    return urlunsplit(parts._replace(query=urlencode(options)))


def database_name(url: str) -> str:
    return urlsplit(url).path.lstrip("/")


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name.strip().removeprefix("export ").strip()] = value
    return values


def url_from_env_file(values: dict[str, str], database: str) -> str:
    user, password = values.get("POSTGRES_USER", "p135"), values.get("POSTGRES_PASSWORD", "")
    if not password:
        raise BenchmarkError("File env không có POSTGRES_PASSWORD. Đặt P135_TEST_POSTGRES_URL để chỉ thẳng DB test.")
    port = values.get("POSTGRES_PORT", "5432")
    return f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}@127.0.0.1:{port}/{database}"


def server_env(
    base: dict[str, str], *, database_url: str, redis_url: str, pool: int, auth_secret: str,
    legacy: bool = False, router: str = "real", router_url: str = "http://127.0.0.1:8090",
    router_mode: str = "", router_timeout_ms: int = 2000, router_catalog_ttl_s: float = 60,
    router_default_model: str = DEFAULT_ROUTER_MODEL,
) -> dict[str, str]:
    """Môi trường của một bản backend đo: bỏ hết key và cấu hình của người chạy, đặt lại giá trị tổng hợp."""
    env = {
        name: value for name, value in base.items()
        if name.upper() not in STRIP_NAMES and not name.upper().startswith(STRIP_PREFIXES)
    }
    env.update({
        "SCALE_BENCH": "1",
        "SCALE_BENCH_ROUTER": router,
        "ROUTER_URL": router_url,
        "ROUTER_MODE": router_mode,
        "ROUTER_TIMEOUT_MS": str(router_timeout_ms),
        "ROUTER_CATALOG_TTL_S": str(router_catalog_ttl_s),
        "ROUTER_DEFAULT_MODEL": router_default_model,
        "NO_PROXY": "localhost,127.0.0.1,::1",
        "DASHSCOPE_API_KEY": "synthetic-bench-alibaba",
        "SCALE_BENCH_AS_DEVELOP": "1" if legacy else "0",
        "APP_ENV": "development",
        "DATABASE_URL": database_url,
        "DATABASE_POOL_MAX_SIZE": str(pool),
        "REDIS_URL": redis_url,
        # Giữ bộ đếm Redis trên đường xử lý nhưng không để nó chặn tải đo.
        "GATEWAY_RATE_LIMIT_PER_MINUTE": "100000000",
        "AUTH_SECRET": auth_secret,
        "AUTH_LOGIN_PER_IP_PER_MINUTE": "0",
        "AUTH_LOGIN_PER_EMAIL_PER_MINUTE": "0",
        "OPENAI_API_KEY": "synthetic-bench-openai",
        "GEMINI_API_KEY": "synthetic-bench-gemini",
        "GROQ_API_KEY": "",
        "TYPESAFE_API_KEY": "",
        "OPENROUTER_API_KEY": "",
        "PROVIDER_CREDENTIAL_ENCRYPTION_KEY": "",
        "F01_EXTERNAL_EGRESS_APP_IDS": "",
        "F01_CLASSIFIER_MODEL": "",
        # Cùng giá trị với runtime dev đã ghi trong eval/results/policy-v20-3tier/DEMO_V23.md.
        "F01_ATTEMPT_TIMEOUT_MS": "24000",
        "F01_REQUEST_TIMEOUT_MS": "60000",
        "F01_RESPONSE_CACHE_KEY": "",
        "F01_RESPONSE_CACHE_REDIS_URL": "",
        "F03_RUNTIME_DRIFT_MODE": "off",
        "LANGFUSE_ENABLED": "false",
        "LANGFUSE_PUBLIC_KEY": "",
        "LANGFUSE_SECRET_KEY": "",
        "LIVE_DEMO_ENABLED": "false",
        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
    })
    return env


def describe_failure(status: int, body: Any) -> str:
    code = None
    if isinstance(body, dict):
        error = body.get("error")
        code = error.get("code") if isinstance(error, dict) else body.get("code")
    return f"{status} {code}" if isinstance(code, str) and code else str(status)


# ---------------------------------------------------------------------------
# Báo cáo
# ---------------------------------------------------------------------------


def fmt_int(value: float) -> str:
    return f"{round(value):,}".replace(",", ".")


def fmt_dec(value: float, digits: int = 1) -> str:
    whole, _, fraction = f"{value:,.{digits}f}".partition(".")
    return whole.replace(",", ".") + ("," + fraction if fraction else "")


def fmt_pct(rate: float) -> str:
    return fmt_dec(rate * 100, 1) + "%"


def fmt_errors(cell: dict[str, Any]) -> str:
    if not cell["errors"]:
        return "0%"
    detail = ", ".join(f"{code} × {fmt_int(count)}" for code, count in cell["errors"].items())
    return f"{fmt_pct(cell['error_rate'])} ({detail})"


def level_name(index: int, total: int) -> str:
    if total == len(LEVEL_NAMES):
        return LEVEL_NAMES[index]
    return f"Mức {index + 1}"


def find_cell(cells: list[dict[str, Any]], config: str, upstream_ms: int, concurrency: int) -> dict[str, Any] | None:
    for cell in cells:
        if (cell["config"], cell["upstream_ms"], cell["concurrency"]) == (config, upstream_ms, concurrency):
            return cell
    return None


def upstream_title(upstream_ms: int) -> str:
    if upstream_ms == 0:
        return "Provider giả trả lời ngay (0 ms): riêng phần Gateway"
    return f"Provider giả trả lời sau {fmt_int(upstream_ms)} ms"


def headline_upstream(upstreams: list[int]) -> int:
    """Mức provider dùng cho câu kết luận: 2.000 ms nếu có đo, nếu không lấy mức ở giữa."""
    return 2000 if 2000 in upstreams else sorted(upstreams)[len(upstreams) // 2]


def findings(report: dict[str, Any]) -> list[str]:
    """Các câu kết luận sinh từ số đo. Không có số thì không có câu."""
    cells, configs = report["cells"], report["configs"]
    levels, upstreams = report["concurrency"], report["upstream_ms"]
    if not cells or not configs:
        return []
    lines: list[str] = []
    base, upgraded = configs[0], configs[-1]
    focus = headline_upstream(upstreams)
    compared = [(base, "Hệ thống hiện tại")] + ([(upgraded, "Sau nâng cấp")] if upgraded is not base else [])
    for config, name in compared:
        parts = []
        for concurrency in levels:
            cell = find_cell(cells, config["key"], focus, concurrency)
            if cell is None:
                continue
            parts.append(
                f"{fmt_int(concurrency)} đồng thời **{cell['verdict']}** "
                f"({fmt_dec(cell['rps'])} req/giây, p95 {fmt_int(cell['p95_ms'])} ms, lỗi {fmt_pct(cell['error_rate'])})"
            )
        if parts:
            lines.append(f"{name} ({config['label']}), provider {fmt_int(focus)} ms: " + "; ".join(parts) + ".")
    top = max(levels)
    before, after = find_cell(cells, base["key"], focus, top), find_cell(cells, upgraded["key"], focus, top)
    if before and after and before is not after and before["rps"] > 0:
        lines.append(
            f"Ở mức {fmt_int(top)} đồng thời với provider {fmt_int(focus)} ms, thông lượng đổi từ "
            f"{fmt_dec(before['rps'])} lên {fmt_dec(after['rps'])} req/giây "
            f"(×{fmt_dec(after['rps'] / before['rps'], 2)}), overhead p95 của Gateway từ "
            f"{fmt_int(before['overhead_p95_ms'])} ms xuống {fmt_int(after['overhead_p95_ms'])} ms."
        )
    same = [c for c in configs if c["replicas"] == base["replicas"] and c.get("legacy") == base.get("legacy")]
    pooled = next((c for c in same if c["pool"]), None)
    plain = next((c for c in same if not c["pool"]), None)
    if pooled and plain:
        a, b = find_cell(cells, plain["key"], min(upstreams), top), find_cell(cells, pooled["key"], min(upstreams), top)
        if a and b and a["ok"] and b["ok"]:
            lines.append(
                f"Tác dụng của pool ({plain['label']} so với {pooled['label']}, {fmt_int(top)} đồng thời, provider "
                f"{fmt_int(min(upstreams))} ms): mỗi request mở trung bình "
                f"{fmt_dec(sessions_per_request(a), 2)} kết nối PostgreSQL mới khi không có pool và "
                f"{fmt_dec(sessions_per_request(b), 2)} khi có pool. Đỉnh kết nối cùng lúc là "
                f"{fmt_int(a['pg_peak_bench'])} so với {fmt_int(b['pg_peak_bench'])}."
            )
    down = [cell for cell in cells if cell["verdict"] == "sập"]
    if down:
        worst = sorted(down, key=lambda cell: -cell["error_rate"])[:4]
        listed = "; ".join(
            f"{cell['config_label']}, provider {fmt_int(cell['upstream_ms'])} ms, {fmt_int(cell['concurrency'])} đồng thời "
            f"(lỗi {fmt_errors(cell)})" for cell in worst
        )
        lines.append(f"Có {len(down)} lượt đo rơi vào trạng thái sập. Nặng nhất: {listed}.")
    else:
        lines.append("Không lượt đo nào vượt ngưỡng lỗi 5%.")
    for cell in cells:
        requests = cell["requests"]
        defaults = cell.get("router_default_fallbacks", 0)
        if requests and defaults / requests > IRT_DEFAULT_FALLBACK_WARN_RATE:
            lines.append(
                f"**Định tuyến IRT đã bị bỏ qua** ở {cell['config_label']}, provider {fmt_int(cell['upstream_ms'])} ms, "
                f"{fmt_int(cell['concurrency'])} đồng thời. {fmt_int(defaults)}/{fmt_int(requests)} request "
                f"({fmt_pct(defaults / requests)}) dùng model mặc định vì IRT không trả được quyết định."
            )
    ceilings = report.get("generator_ceiling_rps") or {}
    capped = [cell for cell in cells if near_generator_ceiling(cell, ceilings)]
    if ceilings:
        fastest = max(cells, key=lambda cell: cell["rps"])
        line = (
            f"Máy bắn tải tự đạt {fmt_int(min(ceilings.values()))} đến {fmt_int(max(ceilings.values()))} req/giây khi gọi "
            f"endpoint rỗng của các bản backend. Thông lượng cao nhất đo được trên Gateway là {fmt_dec(fastest['rps'])} req/giây."
        )
        if capped:
            line += (
                f" Có {len(capped)} lượt vượt {fmt_int(CEILING_SHARE * 100)}% trần đó, đánh dấu † trong bảng: "
                "số của các lượt này có thể do máy bắn tải giới hạn, không phải Gateway."
            )
        else:
            line += f" Không lượt nào vượt {fmt_int(CEILING_SHARE * 100)}% trần đó, nên máy bắn tải không phải chỗ giới hạn."
        lines.append(line)
    limit = report["machine"].get("pg_max_connections")
    peak = max(cells, key=lambda cell: cell["pg_peak_total"])
    if limit:
        lines.append(
            f"Đỉnh kết nối PostgreSQL toàn máy chủ là {fmt_int(peak['pg_peak_total'])} trên trần {fmt_int(limit)}, "
            f"ở lượt {peak['config_label']}, provider {fmt_int(peak['upstream_ms'])} ms, "
            f"{fmt_int(peak['concurrency'])} đồng thời."
        )
    slow = max(upstreams)
    held = [cell for cell in cells if cell["upstream_ms"] == slow and cell["config"] == upgraded["key"]]
    if slow >= 1000 and held:
        most = max(held, key=lambda cell: cell["upstream_peak_active"])
        lines.append(
            f"Với provider chậm {fmt_int(slow)} ms, cấu hình {upgraded['label']} giữ cùng lúc tối đa "
            f"{fmt_int(most['upstream_peak_active'])} lượt gọi provider đang chờ, trong khi đỉnh kết nối PostgreSQL "
            f"của Gateway là {fmt_int(most['pg_peak_bench'])}."
        )
    return lines


def sessions_per_request(cell: dict[str, Any]) -> float:
    """Kết nối PostgreSQL mới chia cho số request Gateway đã xử lý tới bước gọi provider.

    Dùng số lượt gọi provider do backend đếm, vì nó gồm cả request của giai đoạn khởi động dần.
    """
    return cell["pg_new_sessions"] / max(cell.get("upstream_calls") or cell["requests"], 1)


def near_generator_ceiling(cell: dict[str, Any], ceilings: dict[str, float]) -> bool:
    ceiling = ceilings.get(cell["config"])
    return bool(ceiling) and cell["rps"] > CEILING_SHARE * ceiling


ROADMAP = (
    ("Xác định giới hạn tổng thời gian chờ trong `IrtRouterClient` (F01)",
     "Khi một lượt gọi IRT kéo dài quá ngân sách thời gian của request. Cần quyết định riêng với Kiên."),
    ("Đánh giá hàng đợi và hủy suy luận khi Gateway hết chờ",
     "IRT suy luận bằng một luồng và hiện giữ công việc trong hàng đợi sau khi Gateway hết chờ."),
    ("Đánh giá lượt mượn kết nối của `GET /ready`",
     "Khi pool bão hòa khiến probe readiness phải đợi cùng lượt mượn của traffic."),
    ("Load balancer có kiểm tra chủ động gọi `GET /ready`",
     "Chạy từ hai máy trở lên, hoặc cần loại tự động bản mất kết nối PostgreSQL."),
    ("Tự tăng giảm số bản theo CPU hoặc số request đang chờ",
     "Tải dao động mạnh trong ngày và chi phí máy chạy thường trực trở nên đáng kể."),
    ("PgBouncer hoặc pool phía PostgreSQL",
     "Số bản nhân trần pool tiến gần `max_connections`."),
    ("Ghi trace qua hàng đợi, tách khỏi đường trả lời",
     "Bước ghi trace chiếm phần lớn overhead của một request."),
    ("Bản sao chỉ đọc cho Dashboard và báo cáo F04",
     "Truy vấn báo cáo làm chậm việc ghi trace của traffic thật."),
    ("Chia bảng trace theo thời gian, xoá dữ liệu cũ theo phân vùng",
     "Bảng trace lớn tới mức xoá theo ngày lưu giữ gây khoá hoặc chậm."),
    ("Kho phân tích dạng cột cho số liệu dài hạn",
     "Cần giữ và truy vấn dữ liệu nhiều tháng, vượt quá thời hạn lưu của PostgreSQL."),
    ("Circuit breaker dùng chung qua Redis",
     "Nhiều bản cùng tiếp tục gọi một provider đang lỗi trước khi từng bản tự mở mạch."),
    ("Nhiều key và hàng đợi ưu tiên cho mỗi provider",
     "Quota của provider, chứ không phải Gateway, trở thành trần thông lượng."),
    ("PostgreSQL và Redis có bản dự phòng tự chuyển",
     "Thời gian ngừng do mất một máy cơ sở dữ liệu vượt mức doanh nghiệp chấp nhận."),
)


def render_markdown(report: dict[str, Any]) -> str:
    machine, cells, configs = report["machine"], report["cells"], report["configs"]
    levels, upstreams = report["concurrency"], report["upstream_ms"]
    base, upgraded = configs[0], configs[-1]
    noise = report.get("background_sessions_per_second") or {}
    cpu_noise = report.get("background_cpu_fraction") or {}
    ceilings = report.get("generator_ceiling_rps") or {}
    labels = {config["key"]: config["label"] for config in configs}
    out: list[str] = [
        "# Benchmark scale ngang của Gateway",
        "",
        f"Đo lúc {report['generated_at']} trên commit `{machine.get('git_commit', '?')}`. "
        + (f"Phép đo bị ngắt giữa chừng và được đo tiếp lúc {', '.join(report['resumed_at'])}. "
           if report.get("resumed_at") else "") +
        "Báo cáo do `eval/run_scale_benchmark.py` sinh ra, không sửa tay. Số thô nằm trong `report.json` cùng thư mục.",
        "",
        f"Baseline develop `{report.get('develop_commit', BASELINE_DEVELOP_SHA)}`.",
        "",
        "## Cách đo",
        "",
        "- Backend là `src.main:app` chạy thành tiến trình Uvicorn riêng, mỗi bản một worker, với PostgreSQL và Redis thật.",
        "- Tải là `POST /v1/chat/completions` với `model: auto`, đi qua xác thực key, rate limit, policy IRT, "
        "che PII, gọi provider và ghi trace.",
        f"- Router: `{report.get('router', 'real')}`, predictor `{report.get('router_health', {}).get('predictor', '—')}`, mode `{report.get('router_mode') or 'theo policy'}`. "
        "Provider giả ngủ đúng số mili giây ghi ở từng bảng rồi trả câu trả lời mẫu.",
        f"- Bộ đo chỉ đưa {len(BENCH_MODELS)} model ứng viên cho IRT. Nhóm model production dùng làm mốc so sánh gồm 11 model.",
        "- `ROUTER_TIMEOUT_MS` được truyền vào `httpx.AsyncClient(timeout=...)` làm giới hạn cho từng bước gồm "
        "chờ kết nối trống, kết nối, gửi và đọc. Tổng thời gian một lượt gọi router có thể vượt giá trị cấu hình.",
        f"- Máy bắn tải chạy ở các tiến trình riêng (tối đa {fmt_int(report.get('load_processes', 1))}, mỗi tiến trình giữ "
        f"khoảng {CONNECTIONS_PER_LOAD_PROCESS} request), giữ đúng số request đồng thời trong suốt lượt đo và chia vòng tròn "
        "cho các bản. Chờ kết nối hoặc chờ phản hồi quá 30 giây tính là lỗi `client_timeout`.",
        "- Các luồng bắn tải vào cuộc dần trong một chu kỳ của provider giả (ít nhất 1 giây, nhiều nhất 10 giây) "
        "và chỉ request gửi sau khoảng đó mới được tính. Nhờ vậy request đến rải đều thay vì dồn thành từng đợt cùng lúc.",
        "- Trước mỗi cấu hình, máy bắn tải gọi một endpoint rỗng của backend ở mức đồng thời cao nhất để biết trần của chính nó.",
        "- Overhead của Gateway là độ trễ đo được ở máy bắn tải trừ thời gian provider giả. "
        "Cột \"phía server\" là thời gian xử lý do Gateway tự ghi vào trace F04, không phụ thuộc máy bắn tải và "
        "không gồm bước xác thực key, rate limit và thời gian chờ được nhận.",
        "- Cấu hình ghi \"code hiện tại\" chạy như nhánh develop: đọc catalog model ngay trên event loop, mỗi lượt đọc "
        "PostgreSQL mượn một kết nối riêng và bước chọn model nạp cả policy lẫn lịch sử kích hoạt. "
        "Cấu hình ghi \"code đã sửa\" đọc catalog ở luồng riêng, gộp các lượt đọc liền nhau vào một kết nối và chỉ nạp catalog.",
        f"- Phân loại **sập** khi lỗi trên {fmt_int(DOWN_ERROR_RATE * 100)}%, một backend thoát hoặc không có request "
        f"thành công. Phân loại **lag** khi overhead p95 trên {fmt_int(LAG_OVERHEAD_P95_MS)} ms. Các ô còn lại **ổn**.",
        "",
        "| Hạng mục | Giá trị |",
        "| --- | --- |",
        f"| Máy | {machine.get('platform', '?')}, {machine.get('cpu_count', '?')} luồng CPU |",
        f"| Python | {machine.get('python', '?')} |",
        f"| PostgreSQL | {machine.get('pg_version', '?')}, `max_connections` {machine.get('pg_max_connections', '?')} |",
        f"| Redis | {machine.get('redis_version', '?')} |",
        f"| Kết nối PostgreSQL của tiến trình khác lúc bắt đầu | {machine.get('pg_other_connections', '?')} |",
        f"| Thời lượng mỗi lượt | {fmt_int(report['seconds'])} giây, hoặc 6 lần thời gian provider nếu dài hơn |",
        f"| Lượt kết nối ra ngoài bị chặn trong backend đo | {fmt_int(report.get('blocked_egress', 0))} |",
        f"| Phiên PostgreSQL mới mỗi giây của tiến trình khác, cao nhất | {fmt_dec(max(noise.values(), default=0.0))} |",
        "| CPU cả máy do chương trình khác dùng trước lượt đo, cao nhất | "
        + (fmt_pct(max(cpu_noise.values())) if cpu_noise else "không đo được") + " |",
        "| Trần của máy bắn tải trên endpoint rỗng | "
        + ("; ".join(f"{labels.get(key, key)}: {fmt_int(value)} req/giây" for key, value in ceilings.items()) or "chưa đo")
        + " |",
        "",
        "## Kết luận từ số đo",
        "",
    ]
    noisy = [labels[key] for key, value in noise.items() if value > NOISE_SESSIONS_PER_SECOND and key in labels]
    if noisy:
        out.append(
            "- **Số đo bị nhiễu.** Trong lúc đo có tiến trình khác dùng chung PostgreSQL ở các cấu hình: "
            + "; ".join(noisy) + ". Đo lại khi máy rảnh trước khi dùng số này."
        )
    busy = [labels[key] for key, value in cpu_noise.items() if value > NOISE_CPU_FRACTION and key in labels]
    if busy:
        out.append(
            f"- **Máy không rảnh lúc đo.** Chương trình khác dùng hơn {fmt_int(NOISE_CPU_FRACTION * 100)}% CPU cả máy "
            "ngay trước các lượt đo của " + ", ".join(busy) + ". CPU nền có thể ảnh hưởng đến thông lượng và độ trễ."
        )
    out += [f"- {line}" for line in findings(report)] or ["- Chưa có lượt đo nào hoàn tất."]
    out.append("")
    if upgraded["key"] != base["key"]:
        out += [f"## Trước và sau: {base['label']} so với {upgraded['label']}", ""]
    for upstream in upstreams if upgraded["key"] != base["key"] else ():
        out += [
            f"### {upstream_title(upstream)}",
            "",
            "| Mức tải | Đồng thời | Hiện tại: req/giây | p95 (ms) | Lỗi | Trạng thái "
            "| Sau nâng cấp: req/giây | p95 (ms) | Lỗi | Trạng thái |",
            "| --- | ---: | ---: | ---: | --- | --- | ---: | ---: | --- | --- |",
        ]
        for index, concurrency in enumerate(levels):
            row = [level_name(index, len(levels)), fmt_int(concurrency)]
            for config in (base, upgraded):
                cell = find_cell(cells, config["key"], upstream, concurrency)
                row += ["—"] * 4 if cell is None else [
                    fmt_dec(cell["rps"]), fmt_int(cell["p95_ms"]), fmt_errors(cell), f"**{cell['verdict']}**",
                ]
            out.append("| " + " | ".join(row) + " |")
        out.append("")
    out += [
        "## Toàn bộ số đo theo cấu hình",
        "",
        "Các cấu hình lần lượt thêm pool, thêm bản và đổi sang code đã sửa, để tách tác dụng của từng thay đổi. "
        "Mức provider chậm chỉ đo ở cấu hình đầu và cuối, trừ khi chạy với `--full-matrix`. "
        "Cột kết nối PostgreSQL chỉ đếm kết nối của các bản backend đo.",
        "",
    ]
    for upstream in upstreams:
        out += [
            f"### {upstream_title(upstream)}",
            "",
            "| Cấu hình | Đồng thời | req/giây | p50 (ms) | p95 (ms) | p99 (ms) | Overhead p95 (ms) | p95 phía server (ms) "
            "| Lỗi | Đỉnh kết nối PG | Kết nối PG mới mỗi request | Đỉnh lượt chờ provider | Trạng thái |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | --- |",
        ]
        for config in configs:
            for concurrency in levels:
                cell = find_cell(cells, config["key"], upstream, concurrency)
                if cell is None:
                    continue
                out.append("| " + " | ".join([
                    config["label"], fmt_int(concurrency),
                    fmt_dec(cell["rps"]) + (" †" if near_generator_ceiling(cell, ceilings) else ""),
                    fmt_int(cell["p50_ms"]),
                    fmt_int(cell["p95_ms"]), fmt_int(cell["p99_ms"]), fmt_int(cell["overhead_p95_ms"]),
                    fmt_int(cell["server_p95_ms"]) if cell.get("server_p95_ms") is not None else "—",
                    fmt_errors(cell), fmt_int(cell["pg_peak_bench"]),
                    fmt_dec(sessions_per_request(cell), 2),
                    fmt_int(cell["upstream_peak_active"]), cell["verdict"],
                ]) + " |")
        out.append("")
    out += [
        "## Giới hạn của phép đo",
        "",
        "- Các bản backend, IRT, PostgreSQL, Redis và máy bắn tải chia nhau CPU trên một máy. "
        "Đối chiếu các cấu hình ở những lượt có mức CPU nền tương đương.",
        "- Backend chạy trực tiếp trên hệ điều hành của máy đo, không qua nginx và không trong container. "
        "Tải được chia vòng tròn ở phía máy bắn.",
        "- Provider giả trả lời đúng một độ trễ cố định và không bao giờ lỗi. Provider thật dao động, "
        "có quota và có lúc trả `429`.",
        "- Router IRT dùng một luồng suy luận mỗi tiến trình; chế độ fake bỏ HTTP và suy luận.",
        "- Dữ liệu đo là một app, một policy IRT và catalog nhỏ. Cache phản hồi tắt để mọi request đi hết đường xử lý.",
        "- Số kết nối PostgreSQL mới lấy từ `pg_stat_database.sessions`, là số xấp xỉ vì PostgreSQL cập nhật thống kê trễ.",
        "- Máy bắn tải kiểu vòng kín: mỗi luồng chờ xong request trước rồi mới gửi request sau. "
        "Khi Gateway chậm, số request gửi đi cũng giảm theo.",
        "- Máy bắn tải viết bằng Python và chạy cùng máy với backend. Trần của nó được đo và ghi ở bảng trên; "
        "lượt nào chạm gần trần được đánh dấu †.",
        "",
        "## Hướng mở rộng tiếp theo",
        "",
        "Phần này chưa đo. Mỗi mục ghi dấu hiệu cho biết đã đến lúc làm.",
        "",
        "| Việc | Làm khi |",
        "| --- | --- |",
    ]
    out += [f"| {work} | {trigger} |" for work, trigger in ROADMAP]
    out.extend(render_router_section(report))
    out.extend(render_live_section(report))
    out += [
        "",
        "Chạy lại: `python eval/run_scale_benchmark.py`. Hướng dẫn và cách đọc số: "
        "[docs/deploy/scale-out-demo.md](../../../docs/deploy/scale-out-demo.md).",
        "",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Hạ tầng đo: PostgreSQL, tiến trình backend, máy bắn tải
# ---------------------------------------------------------------------------


class PgSampler:
    """Đọc số kết nối PostgreSQL trên một kết nối giữ sẵn, để vẫn đo được khi máy chủ hết chỗ."""

    def __init__(self, url: str, interval: float = 0.2) -> None:
        import psycopg

        self._conn = psycopg.connect(url, autocommit=True, application_name=f"{APPLICATION_NAME}-sampler")
        self._interval = interval
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.peak_bench = 0
        self.peak_total = 0
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _one(self, query: str, params: tuple = ()) -> tuple:
        with self._lock:
            return self._conn.execute(query, params).fetchone()

    def counts(self) -> tuple[int, int]:
        bench, total = self._one(
            "SELECT count(*) FILTER (WHERE application_name = %s), count(*) "
            "FROM pg_stat_activity WHERE backend_type = 'client backend'",
            (APPLICATION_NAME,),
        )
        return int(bench), int(total)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                bench, total = self.counts()
            except Exception:  # noqa: BLE001 - một lần đọc hỏng không được làm dừng phép đo
                continue
            self.peak_bench, self.peak_total = max(self.peak_bench, bench), max(self.peak_total, total)

    def reset(self) -> None:
        self.peak_bench = self.peak_total = 0

    def busy_backends(self) -> int:
        """Kết nối của backend đo đang chạy truy vấn hoặc đang giữ giao dịch."""
        return int(self._one(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name = %s AND state <> 'idle'",
            (APPLICATION_NAME,),
        )[0])

    def sessions(self) -> int:
        return int(self._one("SELECT sessions FROM pg_stat_database WHERE datname = current_database()")[0] or 0)

    def background_sessions_per_second(self, seconds: float = 1.5) -> float:
        """Phiên mới trên cả máy chủ PostgreSQL khi backend đo đang nghỉ: dấu hiệu có tiến trình khác dùng chung."""
        query = "SELECT coalesce(sum(sessions), 0) FROM pg_stat_database"
        time.sleep(1.5)  # chờ thống kê của lượt trước ghi xong và kết nối cũ đóng hẳn
        before = int(self._one(query)[0])
        time.sleep(seconds)
        return max(int(self._one(query)[0]) - before, 0) / seconds

    def server_latency(self, schema: str, request_ids: list[str]) -> tuple[float, float] | None:
        """p50 và p95 thời gian xử lý do Gateway tự ghi vào trace F04 cho đúng request được tính trong ô."""
        from psycopg import sql

        query = sql.SQL(
            "SELECT percentile_disc(0.5) WITHIN GROUP (ORDER BY latency_ms), "
            "percentile_disc(0.95) WITHIN GROUP (ORDER BY latency_ms) "
            "FROM {}.requests WHERE id = ANY(%s) AND status = 'success'"
        ).format(sql.Identifier(schema))
        p50, p95 = self._one(query, (request_ids,))
        return None if p50 is None else (float(p50), float(p95))

    def router_metrics(self, schema: str, request_ids: list[str], *, default_model: str) -> dict[str, Any]:
        from psycopg import sql

        query = sql.SQL("""
            WITH routes AS (
                SELECT routing_decision->'decision'->>'source' AS source,
                       routing_decision->>'strategy' AS strategy,
                       routing_decision->'decision_reasons' AS reasons,
                       (routing_decision->>'routing_latency_ms')::int AS latency
                FROM {}.requests
                WHERE id = ANY(%s) AND routing_decision IS NOT NULL
            )
            SELECT percentile_disc(0.5) WITHIN GROUP (ORDER BY latency) FILTER (WHERE source = 'irt_router'),
                   percentile_disc(0.95) WITHIN GROUP (ORDER BY latency) FILTER (WHERE source = 'irt_router'),
                   count(*) FILTER (WHERE source = 'irt_router'),
                   count(*) FILTER (WHERE strategy LIKE '%%:router_unavailable'),
                   count(*) FILTER (WHERE strategy LIKE '%%:router_unavailable'
                                    AND reasons::text LIKE '%%Used ROUTER_DEFAULT_MODEL %%'),
                   count(*) FILTER (WHERE strategy LIKE '%%:router_unavailable'
                                    AND reasons::text LIKE '%%Timeout%%')
            FROM routes
        """).format(sql.Identifier(schema))
        p50, p95, successes, errors, defaults, timeouts = self._one(query, (request_ids,))
        return {"router_p50_ms": p50, "router_p95_ms": p95, "router_successes": successes,
                "router_errors": errors, "router_default_fallbacks": defaults, "router_timeouts": timeouts,
                "router_default_model": default_model}

    def server_info(self) -> dict[str, Any]:
        bench, total = self.counts()
        return {
            "pg_version": self._one("SHOW server_version")[0].split()[0],
            "pg_max_connections": int(self._one("SHOW max_connections")[0]),
            "pg_other_connections": total - bench - 1,
        }

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self._conn.close()


def cpu_times() -> tuple[float, float] | None:
    """(thời gian bận, tổng thời gian) của CPU cả máy từ lúc khởi động. Hệ điều hành không hỗ trợ thì trả None."""
    if sys.platform == "win32":
        import ctypes

        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        total = kernel.value + user.value  # thời gian kernel của Windows đã gồm thời gian nghỉ
        return float(total - idle.value), float(total)
    try:
        fields = [float(value) for value in Path("/proc/stat").read_text(encoding="ascii").splitlines()[0].split()[1:]]
    except (OSError, ValueError, IndexError):
        return None
    if len(fields) < 5:
        return None
    return sum(fields) - fields[3] - fields[4], sum(fields)


def busy_fraction(before: tuple[float, float] | None, after: tuple[float, float] | None) -> float | None:
    if before is None or after is None or after[1] <= before[1]:
        return None
    return min(max((after[0] - before[0]) / (after[1] - before[1]), 0.0), 1.0)


@dataclass
class Server:
    port: int
    process: subprocess.Popen
    log: Path

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def loopback_url(url: str) -> bool:
    from eval.scale_bench_server import is_local_host

    parsed = urlsplit(url)
    if parsed.scheme in {"postgres", "postgresql"}:
        from psycopg.conninfo import conninfo_to_dict

        info = conninfo_to_dict(url)
        host = info.get("host")
        hostaddr = info.get("hostaddr", os.getenv("PGHOSTADDR", ""))
        return bool(host and is_local_host(host) and is_local_host(hostaddr)
                    and not info.get("service") and not os.getenv("PGSERVICE"))
    return bool(parsed.hostname and is_local_host(parsed.hostname))


def wait_for_router_idle(router_url: str, *, timeout: float = 120.0) -> float:
    """Wait for the IRT completion counter to settle after client timeouts."""
    began = time.monotonic()
    steady_since = None
    previous = None
    with httpx.Client(trust_env=False, timeout=2) as client:
        while time.monotonic() - began < timeout:
            count = None
            try:
                response = client.get(router_url.rstrip("/") + "/health")
                response.raise_for_status()
                count = response.json().get("n_requests")
            except (httpx.HTTPError, ValueError):
                pass
            now = time.monotonic()
            if not isinstance(count, int) or count != previous or steady_since is None:
                steady_since = now
            elif now - steady_since >= 2:
                return now - began
            previous = count
            time.sleep(0.5)
    raise BenchmarkError("Bộ đếm IRT chưa ổn định sau 120 giây. Đợi hàng đợi giải phóng rồi dùng --resume.")


def sample_router(container: str, delay: float) -> dict[str, str] | None:
    time.sleep(delay)
    try:
        result = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{json .}}", "--", container],
            capture_output=True, text=True, timeout=8, check=True,
        )
        data = json.loads(result.stdout)
        return {"cpu": data["CPUPerc"], "memory": data["MemUsage"]}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def log_tail(path: Path, lines: int = 15) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def start_servers(count: int, env: dict[str, str], log_dir: Path, *, timeout: float = 180.0) -> list[Server]:
    servers = []
    for _ in range(count):
        port = free_port()
        log = log_dir / f"server-{port}.log"
        process = subprocess.Popen(  # noqa: S603 - lệnh cố định, không lấy từ đầu vào bên ngoài
            [sys.executable, str(ROOT / "eval" / "scale_bench_server.py"), "--port", str(port)],
            cwd=log_dir, env=env, stdout=log.open("w", encoding="utf-8"), stderr=subprocess.STDOUT,
        )
        servers.append(Server(port, process, log))
    deadline = time.monotonic() + timeout
    try:
        for server in servers:
            while True:
                if server.process.poll() is not None:
                    raise BenchmarkError(f"Bản backend đo thoát lúc khởi động:\n{log_tail(server.log)}")
                try:
                    if httpx.get(f"{server.base_url}/ready", timeout=2, trust_env=False).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() > deadline:
                    raise BenchmarkError(f"Bản backend đo chưa sẵn sàng sau {timeout:.0f} giây:\n{log_tail(server.log)}")
                time.sleep(0.5)
    except BaseException:
        stop_servers(servers)
        raise
    return servers


def stop_servers(servers: list[Server]) -> None:
    for server in servers:
        if server.process.poll() is None:
            server.process.terminate()
    for server in servers:
        try:
            server.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.process.kill()
            server.process.wait(timeout=5)


def set_upstream(servers: list[Server], delay_ms: float) -> None:
    for server in servers:
        httpx.post(
            f"{server.base_url}/_bench/upstream", params={"delay_ms": delay_ms}, timeout=10, trust_env=False,
        ).raise_for_status()


def upstream_stats(servers: list[Server]) -> dict[str, int]:
    totals = Counter()
    for server in servers:
        try:
            stats = httpx.get(f"{server.base_url}/_bench/upstream", timeout=10, trust_env=False).json()
        except (httpx.HTTPError, ValueError):
            continue
        for name in ("calls", "peak_active", "blocked_egress", "active", "redis_fallbacks"):
            totals[name] += int(stats.get(name, 0))
    return dict(totals)


def wait_until_idle(servers: list[Server], sampler: PgSampler, *, timeout: float = 40.0) -> None:
    """Chờ backend xử lý xong việc tồn của lượt trước: request mà máy bắn tải đã bỏ vẫn chạy tiếp ở phía server."""
    deadline = time.monotonic() + timeout
    calm = 0
    while calm < 3 and time.monotonic() < deadline:
        busy = sampler.busy_backends() + upstream_stats(servers).get("active", 0)
        calm = calm + 1 if busy == 0 else 0
        time.sleep(0.3)


def expect(response: httpx.Response, status: int, what: str) -> dict[str, Any]:
    if response.status_code != status:
        raise BenchmarkError(f"{what} trả {response.status_code}: {response.text[:300]}")
    return response.json()


def seed_catalog(base_url: str, admin_email: str, admin_password: str, app_id: str) -> None:
    """Dựng provider, model và policy IRT đang active qua Management API, như một Admin thật."""
    with httpx.Client(base_url=base_url, timeout=30, trust_env=False) as client:
        token = expect(
            client.post("/api/v1/auth/login", json={"email": admin_email, "password": admin_password}),
            200, "Đăng nhập Admin",
        )["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        model_ids = list(BENCH_MODELS)
        draft = expect(client.post("/api/v1/admin/routing-policies", json={
            "name": "Scale benchmark", "application_id": app_id,
            "smart_routing": {"allowed_model_ids": model_ids},
            "constraints": {"max_cost_per_request_usd": "0.01"},
        }), 201, "Tạo policy")
        expect(client.post(f"/api/v1/admin/routing-policies/{draft['id']}/activate", json={
            "version": draft["version"], "confirm": True, "reason": "Scale benchmark synthetic policy",
        }), 200, "Kích hoạt policy")


def request_body(index: int) -> dict[str, Any]:
    return {
        "model": "auto",
        "messages": [{"role": "user", "content": PROMPTS[index % len(PROMPTS)]}],
        "max_tokens": 64,
    }


async def one_request(client: httpx.AsyncClient, body: dict[str, Any], url: str) -> Sample:
    began = time.perf_counter()
    request_id = None
    try:
        response = await client.post(url, json=body)
        request_id = response.headers.get("x-request-id")
        if response.status_code == 200:
            outcome = "ok"
        else:
            try:
                payload = response.json()
            except ValueError:
                payload = None
            outcome = describe_failure(response.status_code, payload)
    except httpx.TimeoutException:
        outcome = "client_timeout"
    except httpx.ConnectError:
        outcome = "connect_error"
    except httpx.HTTPError as error:
        outcome = type(error).__name__
    return Sample((time.perf_counter() - began) * 1000, outcome, request_id)


async def run_load(
    base_urls: list[str], api_key: str, *, concurrency: int, seconds: float,
    timeout: float = CLIENT_TIMEOUT_SECONDS, transport: httpx.AsyncBaseTransport | None = None,
    path: str = CHAT_PATH, offset: int = 0, ramp: float = 0.0, phase: float = 0.0, start_at: float | None = None,
) -> tuple[list[Sample], float]:
    """Giữ `concurrency` request đồng thời trong `seconds` giây, chia vòng tròn cho các bản.

    - `offset` là bản nhận request đầu tiên, để nhiều tiến trình bắn tải không cùng dồn vào một bản.
    - `ramp` là số giây khởi động dần: các luồng lần lượt vào cuộc, và chỉ request gửi sau khoảng này mới
      được tính. Thiếu bước này, mọi luồng gửi cùng một lúc rồi cùng nhận trả lời, thành từng đợt dồn dập.
    - `phase` (0 đến 1) xê dịch lịch khởi động, để các tiến trình bắn tải xen kẽ nhau trong khoảng `ramp`.
    - `start_at` là giờ hẹn chung (`time.time()`) của các tiến trình bắn tải.
    """
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    samples: list[Sample] = []
    turn = itertools.count(offset)
    # Một client cho mọi bản: dựng client mất chừng nửa giây vì nạp chứng chỉ, kể cả khi chỉ gọi http.
    async with httpx.AsyncClient(
        trust_env=False,
        headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout, limits=limits, transport=transport,
    ) as client:
        if start_at is not None:
            await asyncio.sleep(max(start_at - time.time(), 0.0))
        opened = time.perf_counter()
        began = opened + ramp
        deadline = began + seconds

        async def worker(position: int) -> None:
            await asyncio.sleep(max(opened + ramp * (position + phase) / concurrency - time.perf_counter(), 0.0))
            while (sent := time.perf_counter()) < deadline:
                index = next(turn)
                sample = await one_request(client, request_body(index), base_urls[index % len(base_urls)] + path)
                if sent >= began:
                    samples.append(sample)

        await asyncio.gather(*(worker(position) for position in range(concurrency)))
        wall = time.perf_counter() - began
    return samples, wall


def ramp_for(upstream_ms: float) -> float:
    """Khởi động dần trong một chu kỳ của provider giả, ít nhất 1 giây và nhiều nhất 10 giây."""
    return min(max(upstream_ms / 1000, 1.0), 10.0)


def _load_worker(
    base_urls: list[str], api_key: str, concurrency: int, seconds: float, path: str, offset: int,
    ramp: float, phase: float, start_at: float,
) -> tuple[list[Sample], float]:
    """Chạy trong một tiến trình bắn tải: dựng client, chờ tới giờ hẹn chung rồi bắn phần tải của mình."""
    return asyncio.run(run_load(
        base_urls, api_key, concurrency=concurrency, seconds=seconds, path=path, offset=offset,
        ramp=ramp, phase=phase, start_at=start_at,
    ))


def _ready(_: int) -> bool:
    time.sleep(0.3)  # đủ lâu để mỗi tiến trình trong nhóm nhận đúng một việc và khởi động xong
    return True


class LoadGenerator:
    """Nhóm tiến trình bắn tải giữ sẵn suốt phép đo, tách khỏi tiến trình điều phối và các bản backend."""

    def __init__(self, processes: int) -> None:
        self.processes = max(1, processes)
        self._pool = ProcessPoolExecutor(max_workers=self.processes)
        list(self._pool.map(_ready, range(self.processes)))

    def run(
        self, base_urls: list[str], api_key: str, *, concurrency: int, seconds: float, path: str = CHAT_PATH,
        ramp: float = 0.0,
    ) -> tuple[list[Sample], float]:
        shares = load_shares(concurrency, self.processes)
        start_at = time.time() + 2.0  # đủ cho mọi tiến trình dựng xong client trước giờ hẹn
        jobs = [
            self._pool.submit(
                _load_worker, base_urls, api_key, share, seconds, path, index, ramp, index / len(shares), start_at,
            )
            for index, share in enumerate(shares)
        ]
        results = [job.result() for job in jobs]
        return [sample for samples, _ in results for sample in samples], max(wall for _, wall in results)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


def measure_cell(
    servers: list[Server], api_key: str, sampler: PgSampler, generator: LoadGenerator, *, config: BenchConfig,
    upstream_ms: int, concurrency: int, seconds: float, schema: str, router_container: str | None = None,
    default_model: str = DEFAULT_ROUTER_MODEL, router_url: str | None = None,
) -> dict[str, Any]:
    wait_until_idle(servers, sampler)
    idle_wait = wait_for_router_idle(router_url) if router_url else None
    set_upstream(servers, upstream_ms)
    cpu_before = cpu_times()
    noise = sampler.background_sessions_per_second()  # backend đo và máy bắn tải đang nghỉ trong lúc này
    cpu_noise = busy_fraction(cpu_before, cpu_times())
    sessions_before = sampler.sessions()
    sampler.reset()
    router_usage = None
    with ThreadPoolExecutor(max_workers=1) as executor:
        # Read a Docker sample during the measured interval, not while the router is idle.
        usage = executor.submit(sample_router, router_container, 2 + ramp_for(upstream_ms) + seconds / 2) if router_container else None
        samples, wall = generator.run(
            [server.base_url for server in servers], api_key, concurrency=concurrency, seconds=seconds,
            ramp=ramp_for(upstream_ms),
        )
        if usage is not None:
            router_usage = usage.result()
    peak_bench, peak_total = sampler.peak_bench, sampler.peak_total
    exited = any(server.process.poll() is not None for server in servers)
    stats = {} if exited else upstream_stats(servers)
    time.sleep(1.5)
    request_ids = [sample.request_id for sample in samples if sample.request_id]
    server_side = sampler.server_latency(schema, request_ids)
    cell = {
        "config": config.key, "config_label": config.label, "replicas": config.replicas, "pool": config.pool,
        "upstream_ms": upstream_ms, "concurrency": concurrency, "seconds": seconds, "wall_seconds": round(wall, 3),
        **summarize(samples, wall, simulated_ms=upstream_ms),
        "pg_peak_bench": peak_bench, "pg_peak_total": peak_total,
        "pg_new_sessions": max(sampler.sessions() - sessions_before, 0),
        "upstream_calls": stats.get("calls", 0), "upstream_peak_active": stats.get("peak_active", 0),
        "blocked_egress": stats.get("blocked_egress", 0), "server_exited": exited,
        "redis_fallbacks": stats.get("redis_fallbacks", 0),
        "background_sessions_per_second": round(noise, 2),
        "background_cpu_fraction": None if cpu_noise is None else round(cpu_noise, 3),
        "server_p50_ms": server_side[0] if server_side else None,
        "server_p95_ms": server_side[1] if server_side else None,
    }
    cell["trace_request_ids"] = len(request_ids)
    cell.update(sampler.router_metrics(schema, request_ids, default_model=default_model))
    cell["router_container_stats"] = router_usage
    cell["router_idle_wait_seconds"] = idle_wait
    cell["verdict"] = verdict(cell)
    return cell


def resolve_database_url(args: argparse.Namespace) -> str:
    url = os.environ.get("P135_TEST_POSTGRES_URL", "").strip()
    if not url:
        candidates = [Path(args.env_file)] if args.env_file else [ROOT / ".env", *(p / ".env" for p in ROOT.parents[:2])]
        env_file = next((path for path in candidates if path.is_file()), None)
        if env_file is None:
            raise BenchmarkError(
                "Chưa biết PostgreSQL test ở đâu. Đặt P135_TEST_POSTGRES_URL hoặc truyền --env-file trỏ tới file .env của backend."
            )
        url = url_from_env_file(read_env_file(env_file), args.database)
    name = database_name(url)
    if "test" not in name.lower() and not args.allow_non_test_db:
        raise BenchmarkError(
            f"DB '{name}' không có chữ 'test' trong tên. Benchmark chỉ chạy trên DB test; "
            "thêm --allow-non-test-db nếu bạn chắc chắn."
        )
    return url


def machine_info(sampler: PgSampler, redis_url: str) -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(), "cpu_count": os.cpu_count(), "python": platform.python_version(),
        **sampler.server_info(),
    }
    try:
        from redis import Redis

        with Redis.from_url(redis_url, socket_timeout=3) as client:
            info["redis_version"] = client.info("server").get("redis_version")
    except Exception as error:  # noqa: BLE001 - thiếu Redis là lỗi cấu hình cần báo rõ
        raise BenchmarkError(f"Không nối được Redis ở --redis-url ({type(error).__name__}). Chạy infrastructure.yml trước.") from None
    try:
        commit = subprocess.run(  # noqa: S603, S607 - lệnh git cố định
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.strip()
        dirty = subprocess.run(  # noqa: S603, S607
            ["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.strip()
        info["git_commit"] = commit + (" (có thay đổi chưa commit)" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        info["git_commit"] = "?"
    return info


def write_report(report: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "report.json": json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        "REPORT.md": render_markdown(report),
    }
    for name, content in files.items():
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output_dir, delete=False) as handle:
            temp_file = Path(handle.name)
            try:
                handle.write(content)
                handle.close()
                temp_file.replace(output_dir / name)
            finally:
                temp_file.unlink(missing_ok=True)


def run(args: argparse.Namespace) -> int:
    import psycopg
    from psycopg import sql

    from src.db import migrate
    from src.services.postgres_applications import PostgresApplicationStore

    configs = parse_configs(args.configs)
    levels = parse_numbers(args.concurrency, "--concurrency", minimum=1)
    upstreams = parse_numbers(args.upstream_ms, "--upstream-ms", minimum=0)
    output_dir = Path(args.output_dir)
    plan = planned_cells(configs, levels, upstreams, full=args.full_matrix)
    previous: dict[str, Any] | None = None
    source = output_dir / "report.json"
    if source.exists() and not args.resume:
        raise BenchmarkError("Thư mục đã có report.json. Dùng --resume hoặc thư mục đầu ra mới.")
    if args.resume:
        if not source.is_file():
            raise BenchmarkError(f"Không thấy {source} để đo tiếp. Bỏ --resume để đo từ đầu.")
        previous = json.loads(source.read_text(encoding="utf-8"))
        wanted = {
            "configs": [c.as_dict() for c in configs], "concurrency": levels, "upstream_ms": upstreams,
            "router": args.router, "router_mode": args.router_mode, "router_timeout_ms": args.router_timeout_ms,
            "router_catalog_ttl_s": args.router_catalog_ttl_s, "router_default_model": args.router_default_model,
            "seconds": args.seconds, "load_processes": args.load_processes,
        }
        changed = [name for name, value in wanted.items() if previous.get(name) != value]
        if previous.get("blocked_egress"):
            raise BenchmarkError("Báo cáo cũ có egress bị chặn. Sửa môi trường và đo vào thư mục mới.")
        if changed:
            raise BenchmarkError(
                "Báo cáo cũ được đo với tham số khác (" + ", ".join(changed) + "). Chạy --resume với đúng tham số cũ."
            )
        plan = remaining_cells(plan, previous["cells"])
        if not plan:
            raise BenchmarkError("Báo cáo cũ đã đủ mọi lượt đo. Dùng --render-only nếu chỉ cần sinh lại REPORT.md.")
        print(f"Đo tiếp: giữ {len(previous['cells'])} lượt đã có.")
    if any(config.pool for config in configs):
        try:
            import psycopg_pool  # noqa: F401
        except ImportError:
            raise BenchmarkError(
                'Thiếu gói pool. Cài bằng: python -m pip install "psycopg[binary,pool]>=3.2,<4"'
            ) from None
    admin_url = resolve_database_url(args)
    if not all(loopback_url(url) for url in (admin_url, args.redis_url, args.router_url)):
        raise BenchmarkError("PostgreSQL, Redis và Router IRT phải dùng địa chỉ loopback.")
    router_health = {}
    if args.router == "real":
        try:
            with httpx.Client(trust_env=False, timeout=5) as client:
                health = client.get(args.router_url.rstrip("/") + "/health")
                health.raise_for_status()
                router_health = {key: health.json().get(key) for key in (
                    "status", "version", "predictor", "registry_version", "num_threads",
                )}
                if router_health["status"] != "ok":
                    raise BenchmarkError("Router IRT local chưa sẵn sàng.")
        except (httpx.HTTPError, ValueError):
            raise BenchmarkError("Không kết nối được Router IRT local qua /health.") from None
    schema = f"scale_bench_{secrets.token_hex(6)}"
    bench_url = scoped_url(admin_url, schema)
    log_dir = Path(tempfile.mkdtemp(prefix="p135-scale-bench-"))
    total = len(plan)
    estimate = sum(duration_for(args.seconds, upstream) + 6 for _, upstream, _ in plan) + 40 * len(configs)
    print(f"Sẽ đo {total} lượt, ước tính {estimate / 60:.0f} phút. Schema tạm: {schema}. Log backend: {log_dir}")

    try:
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    except psycopg.Error as error:
        raise BenchmarkError(f"Không tạo được schema đo trên PostgreSQL ({type(error).__name__}).") from None
    sampler: PgSampler | None = None
    generator: LoadGenerator | None = None
    servers: list[Server] = []
    report: dict[str, Any] = {}
    app_id = ""
    try:
        migrate(bench_url)
        with psycopg.connect(bench_url) as conn:
            # Isolated synthetic schema: declare built-in IRT entries verified without calling providers.
            conn.execute(
                "UPDATE providers SET verified_at = now() "
                "WHERE id IN (SELECT provider_id FROM models WHERE id = ANY(%s))",
                (list(BENCH_MODELS),),
            )
            conn.execute("UPDATE models SET verified_at = now() WHERE id = ANY(%s)", (list(BENCH_MODELS),))
        store = PostgresApplicationStore(bench_url)
        admin_email, password = "scale-bench-admin@example.test", secrets.token_urlsafe(24)
        store.add_user(admin_email, password, "platform_admin")
        engineer = store.add_user("scale-bench-engineer@example.test", secrets.token_urlsafe(24), "ai_engineer")
        application = store.create_app(engineer, "Scale benchmark", None)
        app_id = application.id
        with psycopg.connect(bench_url) as conn:
            conn.execute("UPDATE applications SET allow_external_egress = true WHERE id = %s", (app_id,))
        _, api_key = store.create_key(application, "Scale benchmark key")
        sampler = PgSampler(admin_url)
        report = {
            "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "develop_commit": BASELINE_DEVELOP_SHA,
            "router_health": router_health,
            "machine": machine_info(sampler, args.redis_url),
            "configs": [c.as_dict() for c in configs],
            "concurrency": levels, "upstream_ms": upstreams,
            "router": args.router, "router_mode": args.router_mode, "router_timeout_ms": args.router_timeout_ms,
            "router_catalog_ttl_s": args.router_catalog_ttl_s, "router_default_model": args.router_default_model,
            "seconds": args.seconds,
            "thresholds": {"lag_overhead_p95_ms": LAG_OVERHEAD_P95_MS, "down_error_rate": DOWN_ERROR_RATE},
            "cells": [], "blocked_egress": 0, "background_sessions_per_second": {},
            "background_cpu_fraction": {}, "generator_ceiling_rps": {}, "load_processes": args.load_processes,
        }
        if previous is not None:
            if previous.get("router_health") != router_health or previous.get("machine", {}).get("git_commit") != report["machine"]["git_commit"]:
                raise BenchmarkError("Router hoặc commit đã đổi; dùng thư mục đầu ra mới.")
            # Giữ số đã đo và thông tin lần đầu; ghi thêm mốc đo tiếp để báo cáo nói rõ phép đo bị ngắt quãng.
            report = previous | {
                "machine": previous["machine"] | {"git_commit": report["machine"]["git_commit"]},
                "resumed_at": [*previous.get("resumed_at", []), report["generated_at"]],
            }
            for name in ("background_sessions_per_second", "background_cpu_fraction", "generator_ceiling_rps"):
                report.setdefault(name, {})
        pg_limit = report["machine"]["pg_max_connections"]
        pg_other = report["machine"]["pg_other_connections"]
        if any(config.pool * config.replicas + pg_other + 2 >= pg_limit for config in configs):
            raise BenchmarkError("Tổng pool và kết nối nền phải nhỏ hơn max_connections của PostgreSQL.")
        generator = LoadGenerator(args.load_processes)
        auth_secret = secrets.token_urlsafe(48)
        seeded = False
        done = 0
        for config in configs:
            if not any(item[0] == config for item in plan):
                continue
            env = server_env(
                dict(os.environ), database_url=bench_url, redis_url=args.redis_url,
                pool=config.pool, auth_secret=auth_secret, legacy=config.legacy,
                router=args.router, router_url=args.router_url, router_mode=args.router_mode,
                router_timeout_ms=args.router_timeout_ms, router_catalog_ttl_s=args.router_catalog_ttl_s,
                router_default_model=args.router_default_model,
            )
            print(f"\n== {config.label}: khởi động {config.replicas} bản backend ==")
            servers = start_servers(config.replicas, env, log_dir)
            if not seeded:
                seed_catalog(servers[0].base_url, admin_email, password, app_id)
                seeded = True
            with psycopg.connect(bench_url, autocommit=True) as conn:
                conn.execute("TRUNCATE requests CASCADE")
            set_upstream(servers, 0)
            if args.router == "real":
                wait_for_router_idle(args.router_url)
            probe = httpx.post(
                f"{servers[0].base_url}/v1/chat/completions", json=request_body(0),
                headers={"Authorization": f"Bearer {api_key}"}, timeout=60, trust_env=False,
            )
            if probe.status_code != 200:
                raise BenchmarkError(f"Request thử trả {probe.status_code}: {probe.text[:300]}\n{log_tail(servers[0].log)}")
            probe_id = probe.headers.get("x-request-id")
            check = sampler.router_metrics(schema, [probe_id] if probe_id else [], default_model=args.router_default_model)
            if check["router_successes"] < 1:
                raise BenchmarkError("Request thử chưa có quyết định IRT thành công trong trace F04.")
            if upstream_stats(servers).get("blocked_egress", 0):
                raise BenchmarkError("Phát hiện egress bị chặn trong request thử.")
            urls = [server.base_url for server in servers]
            generator.run(urls, api_key, concurrency=10, seconds=args.warmup)
            echoed, echo_wall = generator.run(
                urls, api_key, concurrency=max(levels), seconds=CEILING_SECONDS, path=ECHO_PATH,
            )
            ceiling = summarize(echoed, echo_wall, simulated_ms=0)["rps"]
            report["generator_ceiling_rps"][config.key] = round(ceiling, 1)
            print(f"   trần của máy bắn tải trên endpoint rỗng: {ceiling:.0f} req/giây")
            for _, upstream, concurrency in (item for item in plan if item[0] == config):
                if any(server.process.poll() is not None for server in servers):
                    print("   một bản backend đã thoát, khởi động lại cả nhóm")
                    stop_servers(servers)
                    servers = start_servers(config.replicas, env, log_dir)
                cell = measure_cell(
                    servers, api_key, sampler, generator, config=config, upstream_ms=upstream, router_container=args.router_container if args.router == "real" else None,
                    concurrency=concurrency, seconds=duration_for(args.seconds, upstream), schema=schema,
                    default_model=args.router_default_model,
                    router_url=args.router_url if args.router == "real" else None,
                )
                report["cells"].append(cell)
                report["blocked_egress"] += cell["blocked_egress"]
                if cell["blocked_egress"]:
                    write_report(report, output_dir)
                    raise BenchmarkError("Phát hiện egress bị chặn; dừng đo tải.")
                if cell["redis_fallbacks"]:
                    print(f"   CẢNH BÁO: {cell['redis_fallbacks']} lượt rate limit dùng bộ đếm trong bộ nhớ.")
                noise = cell["background_sessions_per_second"]
                levels_seen = report["background_sessions_per_second"]
                levels_seen[config.key] = max(noise, levels_seen.get(config.key, 0.0))
                if noise > NOISE_SESSIONS_PER_SECOND:
                    print(
                        f"   CẢNH BÁO: trước lượt này tiến trình khác mở {noise:.1f} phiên PostgreSQL mỗi giây. "
                        "Số đo có thể bị nhiễu; nên tắt các chương trình khác rồi đo lại."
                    )
                cpu_noise = cell["background_cpu_fraction"]
                if cpu_noise is not None:
                    seen = report["background_cpu_fraction"]
                    seen[config.key] = max(cpu_noise, seen.get(config.key, 0.0))
                    if cpu_noise > NOISE_CPU_FRACTION:
                        print(f"   CẢNH BÁO: trước lượt này chương trình khác dùng {cpu_noise * 100:.0f}% CPU cả máy.")
                done += 1
                print(
                    f"[{done}/{total}] provider {upstream} ms · {concurrency} đồng thời → "
                    f"{cell['rps']:.1f} req/giây, p95 {cell['p95_ms']:.0f} ms"
                    + (f" (phía server {cell['server_p95_ms']:.0f} ms)" if cell["server_p95_ms"] is not None else "")
                    + f", lỗi {cell['error_rate'] * 100:.1f}%, PG đỉnh {cell['pg_peak_bench']} ({cell['verdict']})"
                )
                write_report(report, output_dir)
            stop_servers(servers)
            servers = []
    finally:
        stop_servers(servers)
        if generator is not None:
            generator.close()
        if sampler is not None:
            sampler.close()
        if args.keep_schema:
            print(f"Giữ lại schema {schema} theo --keep-schema.")
        else:
            try:
                with psycopg.connect(admin_url, autocommit=True) as conn:
                    conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
            except psycopg.Error:
                print(f"Chưa xoá được schema {schema}. Xoá tay bằng: DROP SCHEMA {schema} CASCADE;")
        if app_id:
            try:
                from redis import Redis

                with Redis.from_url(args.redis_url, socket_timeout=3) as client:
                    client.delete(f"{RATE_LIMIT_KEY_PREFIX}:{app_id}")
            except Exception:  # noqa: BLE001 - key tự hết hạn sau một phút
                pass
    write_report(report, output_dir)
    print(f"\nXong. Đọc báo cáo ở {output_dir / 'REPORT.md'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--configs", default=DEFAULT_CONFIGS,
                        help="Danh sách <số bản>x<trần pool>, thêm @develop để chạy bước đọc catalog như nhánh develop. "
                             "Cấu hình đầu là 'hiện tại', cuối là 'sau nâng cấp'.")
    parser.add_argument("--full-matrix", action="store_true",
                        help="Đo mức provider chậm cho mọi cấu hình thay vì chỉ cấu hình đầu và cuối.")
    parser.add_argument("--concurrency", default=DEFAULT_CONCURRENCY, help="Các mức request đồng thời.")
    parser.add_argument("--upstream-ms", default=DEFAULT_UPSTREAM_MS, help="Các mức độ trễ của provider giả (ms).")
    parser.add_argument("--router", choices=("real", "fake"), default="real")
    parser.add_argument("--router-url", default=os.getenv("ROUTER_URL", "http://127.0.0.1:8090"))
    parser.add_argument("--router-mode", default=os.getenv("ROUTER_MODE", ""))
    parser.add_argument("--router-timeout-ms", type=int, default=int(os.getenv("ROUTER_TIMEOUT_MS", "2000")))
    parser.add_argument("--router-catalog-ttl-s", type=float, default=float(os.getenv("ROUTER_CATALOG_TTL_S", "60")))
    parser.add_argument("--router-default-model", default=os.getenv("ROUTER_DEFAULT_MODEL") or DEFAULT_ROUTER_MODEL)
    parser.add_argument("--router-container", default="p135-infra-router-1")
    parser.add_argument("--compare-fake", type=Path, help="report.json của đối chứng fake, dùng với --render-only.")
    parser.add_argument("--seconds", type=float, default=20.0, help="Thời lượng tối thiểu của mỗi lượt đo.")
    parser.add_argument("--warmup", type=float, default=5.0, help="Thời gian làm nóng mỗi cấu hình.")
    parser.add_argument("--load-processes", type=int, default=DEFAULT_LOAD_PROCESSES,
                        help="Số tiến trình bắn tải tối đa. Mỗi tiến trình giữ khoảng "
                             f"{CONNECTIONS_PER_LOAD_PROCESS} request đồng thời.")
    parser.add_argument("--redis-url", default=os.getenv("P135_TEST_REDIS_URL") or DEFAULT_REDIS_URL)
    parser.add_argument("--env-file", default="", help="File .env có POSTGRES_USER/POSTGRES_PASSWORD/POSTGRES_PORT.")
    parser.add_argument("--database", default="p135_test", help="Tên DB test khi dựng URL từ --env-file.")
    parser.add_argument("--allow-non-test-db", action="store_true")
    parser.add_argument("--keep-schema", action="store_true", help="Không xoá schema tạm sau khi đo.")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--resume", action="store_true",
                        help="Đo tiếp các lượt còn thiếu trong report.json của --output-dir, giữ nguyên số đã đo.")
    parser.add_argument("--render-only", action="store_true",
                        help="Không đo. Sinh lại REPORT.md từ report.json đã có trong --output-dir.")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    try:
        if args.render_only:
            source = Path(args.output_dir) / "report.json"
            if not source.is_file():
                raise BenchmarkError(f"Không thấy {source}. Chạy đo trước rồi mới sinh lại báo cáo.")
            report = json.loads(source.read_text(encoding="utf-8"))
            if args.compare_fake is not None:
                try:
                    merge_fake_comparison(report, json.loads(args.compare_fake.read_text(encoding="utf-8")))
                except (OSError, ValueError) as error:
                    raise BenchmarkError(str(error)) from None
            write_report(report, Path(args.output_dir))
            print(f"Đã sinh lại {Path(args.output_dir) / 'REPORT.md'}")
            return 0
        if args.compare_fake is not None:
            raise BenchmarkError("--compare-fake cần đi cùng --render-only.")
        return run(args)
    except BenchmarkError as error:
        print(f"Lỗi: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Đã dừng theo yêu cầu. Số đo đã có vẫn nằm trong thư mục kết quả.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

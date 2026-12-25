"""Ghi lại cách Python tính trần token, trần chi phí và chọn model, làm mẫu cho Gateway Go (FR-013-13, 18).

Chạy từ thư mục gốc của repo:

    python -m scripts.export_routing_golden           # sinh lại mẫu
    python -m scripts.export_routing_golden --check   # báo lỗi nếu mẫu đã cũ
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from random import Random
from types import SimpleNamespace
from typing import Any

from src.models.f02 import PlaygroundRequest
from src.models.guardrail import ENTERPRISE_GUARDRAIL_PRESETS, GuardrailPolicySnapshot
from src.models.policy import ModelSnapshot, SnapshotPrice
from src.services.active_gateway import (
    ActivePolicyGateway,
    ActiveRoutingSettings,
    _output_token_limit,
    _token_plan,
)
from src.services.gateway import RoutingError
from src.services.guardrail_engine import evaluate_app_input

GOLDEN = Path(__file__).resolve().parents[1] / "gateway" / "testdata" / "golden"
SEED = 13
NOW = datetime(2026, 12, 24, 10, tzinfo=UTC)
REQUEST_MS = 60_000

Case = dict[str, Any]


# --- Trần token và chi phí của một lượt gọi ---------------------------------------------------------------------------

PLAN_DEFAULTS: Case = {
    "input": 64, "cost_limit": "0.1", "max_output_tokens": None, "context_limit": None, "model_limit": 1024,
    # Mỗi giá là [giá vào, giá ra, hiệu lực sau NOW bao nhiêu mili giây].
    "prices": [["1", "2", -1000]],
}
PLAN_CASES: dict[str, Case] = {
    "model_limit": {},
    "server_limit": {"model_limit": 100_000},
    "no_model_limit": {"model_limit": None},
    "invalid_model_limit": {"model_limit": 0},
    "client_limit": {"max_output_tokens": 7},
    "client_limit_above_model": {"max_output_tokens": 5000},
    "context_limit": {"context_limit": 1000},
    "context_filled": {"context_limit": 64},
    "context_exceeded": {"context_limit": 10},
    "cost_limit": {"prices": [["0.05", "0.40", -1000]], "cost_limit": "0.0001"},
    "cost_only_covers_input": {"cost_limit": "0.000064"},
    "cost_covers_one_token": {"cost_limit": "0.000066"},
    "cost_below_input": {"cost_limit": "0.00006"},
    "free_model": {"prices": [["0", "0", -1000]], "cost_limit": "0"},
    "free_output": {"prices": [["1", "0", -1000]], "cost_limit": "0.000064"},
    "free_input": {"prices": [["0", "2", -1000]], "cost_limit": "0.001"},
    "rounded_up": {"prices": [["0.0000003", "0.0000007", -1000]]},
    "no_price": {"prices": []},
    "price_not_started": {"prices": [["1", "2", 1]]},
    "price_starts_now": {"prices": [["1", "2", 0]]},
    "latest_price_counts": {"prices": [["9", "9", -2000], ["1", "2", -1000]], "cost_limit": "0.0005"},
    "price_rises_before_deadline": {"prices": [["1", "2", -1000], ["1", "4", REQUEST_MS]], "cost_limit": "0.0005"},
    "price_rises_after_deadline": {"prices": [["1", "2", -1000], ["1", "4", REQUEST_MS + 1]], "cost_limit": "0.0005"},
    "price_drops": {"prices": [["3", "4", -1000], ["1", "2", 500]], "cost_limit": "0.0005"},
    "highest_of_each_price": {"prices": [["3", "2", -1000], ["1", "9", 500]], "cost_limit": "0.0005"},
    "price_missing": {"prices": [["1", None, -1000]]},
    "next_price_missing": {"prices": [["1", "2", -1000], [None, "2", 500]]},
    "old_price_missing": {"prices": [[None, None, -2000], ["1", "2", -1000]]},
}


def _random_plans(random: Random, count: int) -> Iterator[Case]:
    amounts = ["0", "0.05", "0.0375", "0.4", "1.75", "3.333333", "12.5", "75", None]
    for _ in range(count):
        offsets = sorted(random.sample([-90_000_000, -2000, -1, 0, 1, 30_000, REQUEST_MS, REQUEST_MS + 1], random.randint(1, 4)))
        yield {
            "input": random.choice([64, 65, 777, 4096, 32_768]),
            "cost_limit": random.choice(["0.1", "0.01", "0.0005", "0.000123456789", "2"]),
            "max_output_tokens": random.choice([None, None, 1, 100, 4000]),
            "context_limit": random.choice([None, 1000, 32_000, 1_000_000]),
            "model_limit": random.choice([None, 1, 256, 2000, 8192]),
            "prices": [[random.choice(amounts), random.choice(amounts), offset] for offset in offsets],
        }


def plans() -> Iterator[Case]:
    settings = ActiveRoutingSettings(_env_file=None)
    named = ({"case": name} | PLAN_DEFAULTS | case for name, case in PLAN_CASES.items())
    drawn = ({"case": f"random_{index}"} | case for index, case in enumerate(_random_plans(Random(SEED), 400)))
    for case in (*named, *drawn):
        limit = case.pop("model_limit")
        model = SimpleNamespace(
            capabilities={} if limit is None else {"max_output_tokens": limit}, context_limit=case["context_limit"],
        )
        pinned = ModelSnapshot(
            id="m", provider_id="p", provider_kind="external", model_name="m", price_in=None, price_out=None,
            context_limit=case["context_limit"], prices=tuple(
                SnapshotPrice(price_in=price_in, price_out=price_out, effective_from=NOW + timedelta(milliseconds=offset))
                for price_in, price_out, offset in case["prices"]
            ),
        )
        plan = _token_plan(
            model, pinned, settings, case["input"], Decimal(case["cost_limit"]), NOW,
            NOW + timedelta(milliseconds=REQUEST_MS), max_output_tokens=case["max_output_tokens"],
        )
        yield case | {"output_token_limit": _output_token_limit(model, settings), "plan": plan}


# --- Độ dài đầu vào ---------------------------------------------------------------------------------------------------

# Mã che dài hơn hoặc ngắn hơn giá trị thật, nên bản dài nhất đổi theo từng message.
TEXTS = [
    "", "Xin chào, thời tiết Huế thế nào?", "SĐT 0912345678", "Gọi 0912345678 hoặc 0987654321, mail a@b.vn",
    "Thư điện tử: nguyen.van.an.rat.dai.dong.ky.tu@cong-ty-co-phan-thuong-mai.example.com", "Số thẻ 4111 1111 1111 1111",
    "mật khẩu: hunter2-synthetic", "CCCD 001099012345 của tôi", "🙂" * 5, "Địa chỉ IP 10.0.0.1",
]
ARGUMENTS = ["", "{}", '{"phone":"0912345678","n":1.50}', '{"phone": 0912345678}', '{"to": "a@b.vn"}', "[1, 2]", "không phải JSON 0912345678"]
SCHEMAS: list[Any] = [
    None, {}, {"type": "object", "properties": {"sđt": {"type": "string", "description": "Ví dụ 0912345678", "maximum": 1e21}}},
    {"enum": ["a@b.vn", None, 1.0, True], "default": "0987654321"},
]


def _random_requests(random: Random, count: int) -> Iterator[Case]:
    for _ in range(count):
        messages: list[Case] = [{"role": "system", "content": random.choice(TEXTS)}] if random.random() < 0.4 else []
        for turn in range(random.randint(1, 3)):
            messages.append({"role": "user", "content": random.choice(TEXTS)})
            if random.random() < 0.3:
                calls = [f"call_{turn}{index}" for index in range(random.randint(1, 2))]
                messages.append({"role": "assistant", "content": random.choice([None, *TEXTS]), "tool_calls": [
                    {"id": call, "type": "function", "function": {"name": "f", "arguments": random.choice(ARGUMENTS)}}
                    for call in calls
                ]})
                messages.extend({"role": "tool", "tool_call_id": call, "content": random.choice(TEXTS)} for call in calls)
        body: Case = {"messages": messages}
        if random.random() < 0.5:
            body["tools"] = [
                {"type": "function", "function": {"name": f"f{index}"} | {
                    key: value for key, value in (
                        ("description", random.choice([None, *TEXTS])), ("parameters", random.choice(SCHEMAS)),
                        ("strict", random.choice([None, True, False])),
                    ) if value is not None or random.random() < 0.3
                }} for index in range(random.randint(1, 2))
            ]
            body |= random.choice([{}, {"tool_choice": "auto"}, {"tool_choice": {"type": "function", "function": {"name": "f0"}}}])
            body |= random.choice([{}, {"parallel_tool_calls": False}])
        body |= random.choice([{}, {}, {"response_format": {"type": "json_object"}}, {"response_format": {
            "type": "json_schema", "json_schema": {"name": "a", "description": random.choice(TEXTS), "schema": random.choice(SCHEMAS[1:])},
        }}])
        yield body


def _input_bound(request: PlaygroundRequest, guardrails: tuple[GuardrailPolicySnapshot, ...]) -> int:
    """Trần 0 thì mọi request đều vượt, và lỗi trả về cho biết độ dài đã tính."""
    gateway = SimpleNamespace(_input_ceiling=lambda constraints: 0)
    policy = SimpleNamespace(snapshot=SimpleNamespace(application_id=None, constraints=None))
    try:
        ActivePolicyGateway.bind_snapshot(
            gateway, policy, "app", request.messages, NOW, guardrails=guardrails, options=request.options(),
        )
    except RoutingError as error:
        return int(error.message.split(" bytes")[0].rsplit(" ", 1)[1])
    raise AssertionError("the input is never empty")


def inputs() -> Iterator[Case]:
    random = Random(SEED)
    presets = [
        GuardrailPolicySnapshot(
            version="v1", application_id=None, config_hash="hash", created_at=NOW, name=preset.name,
            **preset.model_dump(exclude={"id", "name", "summary"}),
        ) for preset in ENTERPRISE_GUARDRAIL_PRESETS
    ]
    for body in _random_requests(random, 300):
        request = PlaygroundRequest.model_validate(body)
        guardrails = tuple(random.sample(presets, random.choice([0, 0, 1])))
        sanitized = evaluate_app_input(guardrails, request.messages).sanitized_messages if guardrails else request.messages
        options = request.options()
        yield {
            "messages": [message.wire() for message in request.messages],
            "sanitized": [message.content for message in sanitized],
            "options": options.body() if options else {},
            "bound": _input_bound(request, guardrails),
        }


# --- Ghi file ---------------------------------------------------------------------------------------------------------

FILES: dict[str, Callable[[], Iterable[Case]]] = {
    "budget/plans.json": plans,
    "budget/inputs.json": inputs,
}


def render(cases: Iterable[Case]) -> str:
    return "[\n" + ",\n".join(json.dumps(case, ensure_ascii=False) for case in cases) + "\n]\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="chỉ so với file đang có")
    check = parser.parse_args().check
    outdated = []
    for name, build in FILES.items():
        path, text = GOLDEN / name, render(build())
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            continue
        outdated.append(name)
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    if check and outdated:
        print(f"File mẫu đã cũ: {', '.join(outdated)}. Chạy: python -m scripts.export_routing_golden")
        return 1
    print(f"Đã cập nhật {len(outdated)} trên {len(FILES)} file")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())

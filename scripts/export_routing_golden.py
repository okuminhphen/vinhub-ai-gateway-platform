"""Ghi lại cách Python tính trần token, trần chi phí và chọn model, làm mẫu cho Gateway Go (FR-013-13, 18).

Chạy từ thư mục gốc của repo:

    python -m scripts.export_routing_golden           # sinh lại mẫu
    python -m scripts.export_routing_golden --check   # báo lỗi nếu mẫu đã cũ
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from random import Random
from types import SimpleNamespace
from typing import Any

import httpx

from src.config import Settings
from src.models.f02 import PlaygroundRequest, ToolCall
from src.models.guardrail import ENTERPRISE_GUARDRAIL_PRESETS, EgressGuardrailConfig, GuardrailPolicySnapshot
from src.models.policy import (
    Model,
    ModelPrice,
    ModelSnapshot,
    PolicyConstraints,
    PolicySnapshot,
    PolicyVersion,
    Provider,
    SnapshotPrice,
)
from src.services.active_gateway import (
    ActivePolicyGateway,
    ActiveRoutingSettings,
    _output_token_limit,
    _token_plan,
)
from src.services.gateway import RoutingError
from src.services.guardrail_engine import evaluate_app_input
from src.services.litellm_provider import ANTHROPIC_ENDPOINT, DASHSCOPE_ENDPOINT, DEEPSEEK_ENDPOINT
from src.services.observability import InMemoryTraceStore
from src.services.policy_cache import Approved
from src.services.policy_store import PolicyStore
from src.services.smart_routing.contracts import SmartRoutingObjective
from src.services.smart_routing.irt_router import IrtRouter, IrtRouterClient, tag_tool_calls
from src.services.smart_routing.model_registry import DynamicModelRegistry
from src.services.smart_routing.request_extractor import extract_request_metadata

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
    # Python viết tool ra bằng repr để ước lượng token, nên dấu nháy và ký tự không in được làm đổi độ dài.
    "It's\u00a0\"quoted\"\n\tand \\ long", "it's one\u200b \x1c two\u3000three\x7f", "a b c d e f g h", '"double" only',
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


def _needs(request: PlaygroundRequest) -> list[Any]:
    """Số token ước lượng, có cần gọi tool và có cần đầu ra theo cấu trúc hay không."""
    options = request.options()
    found = extract_request_metadata(
        request_id="request", application_id="app", messages=request.messages, tools=list(options.tools) if options else None,
        response_format=options.response_format if options else None,
    )
    return [found.input_tokens, found.has_tools, found.requires_structured_output]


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
            "needs": _needs(request),
        }


# --- Chọn model -------------------------------------------------------------------------------------------------------

GOOGLE = "https://generativelanguage.googleapis.com/v1beta"
OPENAI = "https://api.openai.com/v1"
PROVIDERS = {
    "irt_openai": (OPENAI, "OPENAI_API_KEY"), "irt_google": (GOOGLE, "GEMINI_API_KEY"),
    "irt_anthropic": (ANTHROPIC_ENDPOINT, "ANTHROPIC_API_KEY"), "irt_deepseek": (DEEPSEEK_ENDPOINT, "DEEPSEEK_API_KEY"),
    "irt_alibaba": (DASHSCOPE_ENDPOINT, "DASHSCOPE_API_KEY"), "prov_openai": (OPENAI, "OPENAI_API_KEY"),
}
# Provider và tên API. Router đặt tên riêng cho một số model, và không biết model cuối cùng.
CATALOG = [
    ("irt_anthropic", "claude-haiku-5-5"), ("irt_alibaba", "qwen-flash"), ("irt_google", "gemini-3.1-flash-lite"),
    ("irt_openai", "gpt-5.6-luna"), ("irt_deepseek", "deepseek-v4-flash"), ("irt_google", "gemini-4-hydrogen"),
    ("irt_openai", "gpt-6.2-sol"), ("irt_anthropic", "claude-sonnet-5-5"), ("irt_google", "gemini-4-neon"),
    ("irt_anthropic", "claude-opus-5-5"), ("prov_openai", "gpt-5-nano"), ("irt_openai", "gpt-unmeasured"),
]
ROUTER_NAMES = {name: name if index < 5 else f"chat-{name}" for index, (_, name) in enumerate(CATALOG[:10])}
CONFIGS, DECISIONS = 24, 240


def _model_id(provider_id: str, name: str) -> str:
    return f"{provider_id}-{name}".replace(".", "-")


def _provider(provider_id: str) -> Provider:
    base_url, secret_ref = PROVIDERS[provider_id]
    return Provider(
        id=provider_id, name=provider_id, base_url=base_url, secret_ref=secret_ref, kind="external", status="active", created_at=NOW,
    )


def _random_model(random: Random, provider_id: str, name: str) -> Model:
    amounts = ["0", "0.05", "0.4", "0.4", "1.25", "5", "20"]
    offsets = random.choice([[-1000]] * 12 + [[-5000, -1000], [-1000, 20_000], [1000], []])
    capabilities = {"chat": True, "max_output_tokens": random.choice([256, 8192, 8192])}
    capabilities |= {"text": False} if random.random() < 0.03 else {}
    for flag in ("function_calling", "structured_output"):
        capabilities |= random.choice([{flag: True}] * 8 + [{flag: False}, {}])
    context_limit = random.choice([None, *[128_000] * 6, 850])
    if context_limit is None:
        capabilities["context_window"] = random.choice([560, 32_000])
    return Model(
        id=_model_id(provider_id, name), provider_id=provider_id, model_name=name, enabled=True, created_at=NOW,
        context_limit=context_limit, capabilities=capabilities,
        prices=[
            ModelPrice(
                price_in=random.choice(amounts), price_out=random.choice(amounts), effective_from=NOW + timedelta(milliseconds=offset),
            ) for offset in offsets
        ],
    )


def _random_app(random: Random) -> tuple[ActivePolicyGateway, Approved]:
    """Gateway thật với catalog, policy và guardrail ngẫu nhiên, không cần PostgreSQL."""
    chosen = random.sample(CATALOG, random.choice([2, 10, 12, 12, 12]))
    catalog = [(_provider(provider_id), _random_model(random, provider_id, name)) for provider_id, name in chosen]
    ids = [model.id for _, model in catalog]
    objective = SmartRoutingObjective(
        strategy=random.choice(["balanced", "cost_optimized", "quality_optimized", "latency_optimized", "custom"]),
        allowed_model_ids=random.choice([(), (), (), tuple(random.sample(ids, (len(ids) * 2 + 1) // 3))]),
        allowed_provider_ids=random.choice([(), (), (), ("irt_openai", "irt_google", "irt_anthropic", "irt_alibaba")]),
        max_estimated_cost_usd=random.choice([None, None, "0.004", "0.010"]),
        min_selection_probability=random.choice([None, 0.8]),
        explicit_fallback_models=random.choice([(), ("missing", *random.sample(ids, min(len(ids), 2)))]),
    )
    snapshot = PolicySnapshot(
        version="v7", name="policy", rules=(), smart_routing=objective, uncertain_difficulty="hard", on_exhausted="error",
        constraints=PolicyConstraints(
            max_cost_per_request_usd=random.choice([None, None, None, "0.002"]), max_latency_ms=random.choice([None, 10_000]),
        ), global_fallback_models=(), models=(), config_hash="hash",
    )
    guardrail = GuardrailPolicySnapshot(
        version="v1", application_id=None, config_hash="hash", created_at=NOW, name="guardrail",
        egress=EgressGuardrailConfig(allow_external_providers=random.random() > 0.2, blocked_model_ids=tuple(random.sample(ids, 1))),
    )
    keys = {secret.lower(): "synthetic" for _, secret in PROVIDERS.values()}
    if random.random() < 0.2:
        keys[PROVIDERS[random.choice(chosen)[0]][1].lower()] = ""
    settings = Settings(_env_file=None, app_env="test", database_url="memory://", policy_cache_ttl_s=0, **keys)
    approved = Approved(
        policy=PolicyVersion(policy_id="p", version="v7", seq=7, created_by="admin", created_at=NOW, snapshot=snapshot),
        activation=None, guards=random.choice([(), (), (guardrail,)]), catalog=catalog, egress=random.random() > 0.04, loaded=0,
    )
    return ActivePolicyGateway(settings, ActiveRoutingSettings(_env_file=None), InMemoryTraceStore()), approved


def _apps() -> list[tuple[ActivePolicyGateway, Approved]]:
    random = Random(SEED)
    return [_random_app(random) for _ in range(CONFIGS)]


def configs() -> Iterator[Case]:
    unrelated = {"loaded_at", "config_hash", "runtime_fingerprint", "safety_rules", "activation_id"}
    for gateway, approved in _apps():
        gateway._approved = lambda _app_id, approved=approved: approved
        gateway.trace_pipeline = object()  # có luồng ghi trace thì Go mới tự phục vụ app
        yield gateway.gateway_config("app").model_dump(mode="json", exclude=unrelated)


def _router_answers(random: Random) -> Callable[[str, Case], tuple[int, str]]:
    """Một router trả lời đúng, thiếu, thừa hoặc lỗi."""
    fault = random.choice([None] * 10 + ["health", "models", "overloaded", "deadline", "status", "text", "no_probabilities", "unknown", "unknown"])
    order = list(ROUTER_NAMES.values())
    listed = random.sample(order, random.choice([2, 8, 10, 10, 10]))

    def answer(path: str, body: Case) -> tuple[int, str]:
        if path == "/health":
            if fault == "health":
                return 200, '{"status": "starting"}'
            disabled = random.sample(order, random.choice([0, 0, 1, 3]))
            return 200, json.dumps({"order_cheap_to_expensive": [n for n in order if n in listed], "disabled_models": disabled or None})
        if path == "/models":
            if fault == "models":
                return 404, "{}"
            return 200, json.dumps({"models": [
                {"name": name, "api_model": random.choice([api] * 20 + [None]), "enabled": random.random() > 0.05}
                for api, name in ROUTER_NAMES.items()
            ]})
        if fault in ("overloaded", "deadline", "status"):
            code = {"overloaded": "IRT_OVERLOADED", "deadline": "IRT_DEADLINE_EXCEEDED"}.get(fault, "OTHER")
            return 503, json.dumps({"detail": {"code": code}})
        if fault == "text":
            return 200, "<html>"
        names = [ROUTER_NAMES[candidate] for candidate in body["candidates"]]
        pick = "chat-unknown" if fault == "unknown" else random.choice(names)
        chain = random.sample([*order, "chat-unknown"], random.choice([0, 3, 11]))
        scored = [name for name in names if random.random() < 0.9]
        return 200, json.dumps({
            "model": pick, "mode": random.choice([body["mode"], "tiet_kiem", None]), "tau": random.choice([body.get("tau"), 0.8123456789, None]),
            "P": None if fault == "no_probabilities" else {name: random.choice([random.random(), 1.0000001, 0.1234565]) for name in scored},
            "fallback_chain": random.choice([[pick, *chain], chain]),
            "reason": random.choice(["quy tắc P − λ × giá", "", None, "dài " * 80]),
        })

    return answer


def _decision_requests(random: Random, model_ids: list[str]) -> Iterator[Case]:
    for body in _random_requests(random, DECISIONS):
        if random.random() < 0.15:
            # Ứng dụng gửi kết quả tool: request quay lại model đã gọi tool.
            call = ToolCall(id="call_1", type="function", function={"name": "f", "arguments": "{}"})
            tagged = tag_tool_calls((call,), random.choice(model_ids))[0].model_dump()
            body["messages"] += [
                {"role": "assistant", "content": None, "tool_calls": [tagged]},
                {"role": "tool", "tool_call_id": tagged["id"], "content": random.choice(TEXTS)},
            ] + random.choice([[], [], [{"role": "user", "content": "Câu hỏi mới"}]])
        yield body


async def _decide(body: Case, app: tuple[ActivePolicyGateway, Approved], random: Random) -> Case:
    gateway, approved = app
    request, answer = PlaygroundRequest.model_validate(body), _router_answers(random)
    replies: dict[str, Any] = {}
    sent: Case = {}

    def handle(call: httpx.Request) -> httpx.Response:
        payload = json.loads(call.content) if call.content else {}
        if call.url.path == "/route":
            sent.update(payload)
            # Go không gửi content rỗng của message chỉ có tool call. Router đọc hai cách như nhau.
            sent["messages"] = [{key: value for key, value in m.items() if value is not None} for m in payload["messages"]]
        replies[call.url.path] = status, text = answer(call.url.path, payload)
        return httpx.Response(status, text=text)

    mode, default_model = random.choice(["", "", "", "dam_bao"]), random.choice(["", "gemini-4-hydrogen", "irt_openai-gpt-6-2-sol"])
    open_providers = random.choice([[], [], [], [], ["irt_google"]])
    max_tokens = random.choice([None, None, 100, 2000])
    client = IrtRouterClient("http://router.test", mode=mode, transport=httpx.MockTransport(handle))
    gateway.smart_router = IrtRouter(DynamicModelRegistry(PolicyStore()), client, default_model=default_model)
    gateway.circuit_breaker = SimpleNamespace(open_providers=lambda: frozenset(open_providers))

    options = request.options()
    routing = gateway.bind_snapshot(
        approved.policy, "app", request.messages, NOW, max_output_tokens=max_tokens, guardrails=approved.guards,
        approved=approved, options=options,
    )
    routing = gateway._with_guardrail_egress(replace(routing, guardrails=approved.guards))
    result: Case = {"available": gateway._available_models(routing)}
    try:
        decision = await gateway._smart_decision(
            routing, routing.smart_objective, request.messages, options, request_id="request", at=NOW, max_output_tokens=max_tokens,
        )
    except RoutingError as error:
        result |= {"error": error.message, "excluded_reasons": error.details["excluded_reasons"]}
    else:
        dump = decision.model_dump(mode="json", exclude={"routing_latency_ms"}, exclude_none=True)
        dump["decision"]["estimated_cost_usd"] = f"{decision.decision.estimated_cost_usd.normalize():f}"
        result["decision"] = dump
    await client.aclose()
    return {
        "messages": [message.wire() for message in request.messages], "options": options.body() if options else {},
        "max_output_tokens": max_tokens, "circuit_open": open_providers, "mode": mode, "default_model": default_model,
        "router": replies, "sent": sent or None,
    } | result


def decisions() -> Iterator[Case]:
    random, apps = Random(SEED), _apps()
    model_ids = [_model_id(provider_id, name) for provider_id, name in CATALOG]
    logging.disable(logging.WARNING)
    with asyncio.Runner() as runner:
        for index, body in enumerate(_decision_requests(random, model_ids)):
            config = index % CONFIGS
            yield {"config": config} | runner.run(_decide(body, apps[config], random))


# --- Ghi file ---------------------------------------------------------------------------------------------------------

FILES: dict[str, Callable[[], Iterable[Case]]] = {
    "budget/plans.json": plans,
    "budget/inputs.json": inputs,
    "routing/configs.json": configs,
    "routing/decisions.json": decisions,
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

"""Live, synthetic-only Jev smoke test through an isolated F01 policy."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import httpx
from dotenv import dotenv_values

from eval.guarded import BudgetedClassifier, BudgetedProvider, open_ledger
from eval.pilot_data import score_answer
from src.config import get_settings
from src.models.f02 import ChatMessage
from src.models.observability import TokenUsage
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot
from src.services.litellm_provider import LiteLLMProvider, ModelBinding, Vendor
from src.services.prompt_classifier import ClassifierOutputError, LLMClassification, PromptClassifier, parse_classification
from src.services.prompt_routing import InMemoryTraceStore, ModelProvider, MonotonicClock, PromptRouter

APP_ID = "eval_jev_three_tier"
JEV_MODEL = "jev-1.14.0"
JEV_URL = "https://api.typesafe.ai/v1/systemone"
JEV_PRICE = (Decimal("0.042"), Decimal("0"))
QUESTIONS = Path(__file__).parent / "datasets" / "jev_classifier_v1" / "questions_v3.json"
CONFIDENCE_THRESHOLD = 0.60
CLASSIFIER_TIMEOUT_MS = 4000
ATTEMPT_TIMEOUT_MS = 20000
MAX_OUTPUT_TOKENS = 768


@dataclass(frozen=True)
class Tier:
    vendor: Vendor
    model: str
    reasoning_effort: str
    prices: tuple[Decimal, Decimal]


TIERS = {
    "cheap": Tier("gemini", "gemini-3.5-flash-lite", "minimal", (Decimal("0.30"), Decimal("2.50"))),
    "medium": Tier("openai", "gpt-5.4-mini", "none", (Decimal("0.75"), Decimal("4.50"))),
    "strong": Tier("openai", "gpt-5.4", "low", (Decimal("2.50"), Decimal("15.00"))),
}
POLICY = PolicySnapshot(
    version="eval_jev_three_tier_v1",
    app_id=APP_ID,
    models=tuple(ModelCandidate(tier, config.vendor, True, ATTEMPT_TIMEOUT_MS, 0) for tier, config in TIERS.items()),
    routes={"easy": ("cheap", "medium", "strong"), "medium": ("medium", "strong"), "hard": ("strong",)},
    uncertain_difficulty="hard",
    max_latency_ms=3 * ATTEMPT_TIMEOUT_MS + CLASSIFIER_TIMEOUT_MS + 5000,
    max_cost_units=0,
    allow_external_egress=True,
    use_rubric_on_classifier_failure=False,
)
CALLER = CallerContext("jev_smoke", "ai_engineer", frozenset({APP_ID}))


@dataclass(frozen=True)
class SmokeCase:
    case_id: str
    prompt: str
    answer: dict


CASES = (
    SmokeCase("easy-pickup", "Phiếu cho biết quầy nhận hàng là B2. Trả một JSON với khóa result chứa mã quầy.",
              {"result": "B2"}),
    SmokeCase("easy-ticket", "Dòng ghi nhận mã máy là LAB-12 và mã lỗi là E-384. Trả một JSON có khóa result chỉ chứa mã lỗi.",
              {"result": "E-384"}),
    SmokeCase(
        "medium-queue",
        "Lọc các phiếu còn mở, phân mức theo quy tắc tuổi từ 60 phút là late, dưới 60 phút là on_time, "
        "rồi sắp xếp theo tuổi giảm dần. Phiếu A mở 40 phút, B đóng 90 phút, C mở 68 phút. "
        "Trả JSON với khóa result là danh sách đối tượng có khóa id và status.",
        {"result": [{"id": "C", "status": "late"}, {"id": "A", "status": "on_time"}]},
    ),
    SmokeCase(
        "medium-credit",
        "Đơn A đã thanh toán 420.000 đồng và có khoản hoàn 50.000 đồng. Đơn B đã thanh toán 310.000 đồng, "
        "không hoàn. Quy tắc tặng điểm chỉ xét đơn có thực thu ít nhất 350.000 đồng và tặng 1 điểm "
        "mỗi 10.000 đồng thực thu. Tính số điểm từng đơn. Trả JSON có khóa A và B với giá trị nguyên.",
        {"A": 37, "B": 0},
    ),
    SmokeCase(
        "hard-outage",
        "Sau khi đổi cấu hình, hai cụm máy trạm không vào được cổng nội bộ bằng tên nhưng vào được bằng IP. "
        "Máy chưa đổi cấu hình dùng cùng mạng vẫn truy cập bình thường. Xét ba giả thuyết UPLINK "
        "(mất đường mạng), DNS_CLIENT (cấu hình phân giải tên trên máy), AUTH (xác thực cổng). "
        "Chọn giả thuyết giải thích đủ các quan sát và phép kiểm tra tách nó khỏi lỗi máy chủ DNS: "
        "COMPARE_RESOLVERS (so cấu hình máy bị lỗi với máy vẫn chạy), RESET_GATEWAY (khởi động cổng), "
        "RESET_PASSWORD (đổi mật khẩu). Trả JSON gồm hypothesis và first_check.",
        {"hypothesis": "DNS_CLIENT", "first_check": "COMPARE_RESOLVERS"},
    ),
    SmokeCase(
        "hard-refund",
        "Khách thấy hai khoản cùng tiền. Giao dịch A đã quyết toán và gắn với đơn, B chỉ đang giữ chỗ "
        "và chưa có xác nhận thu tiền. Khách muốn hoàn ngay khoản B, nhưng hoàn A sẽ hủy giao dịch hợp lệ. "
        "Đội hỗ trợ chỉ được gửi yêu cầu hoàn khi hệ thống xác nhận đã thu thừa. "
        "Chọn action giữa REFUND_A, REFUND_B và VERIFY_B. Chọn customer_update giữa GUARANTEE_REFUND_TODAY "
        "và EXPLAIN_PENDING. Trả đúng JSON gồm action và customer_update.",
        {"action": "VERIFY_B", "customer_update": "EXPLAIN_PENDING"},
    ),
)


class JevClassifier:
    model = JEV_MODEL
    max_output_tokens = 0  # TypeSafe bills input tokens only.

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
        self.system_prompt = json.dumps(self.questions, ensure_ascii=False)

    async def classify(self, prompt: str) -> LLMClassification:
        try:
            response = await self.client.post(
                JEV_URL, json={"model": self.model, "state": prompt, "questions": self.questions},
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            raise ClassifierOutputError(f"TypeSafe HTTP {error.response.status_code}") from None
        except httpx.RequestError:
            raise ClassifierOutputError("TypeSafe connection failed") from None
        try:
            body = response.json()
            task = body["answers"]["task_type"]
            difficulty = body["answers"]["difficulty"]
            if body["model"] != self.model or task["type"] != "choice" or difficulty["type"] != "choice":
                raise ValueError("Unexpected model or answer type")
            tokens = body["usage"]
            input_tokens, output_tokens = tokens["input_tokens"], tokens["output_tokens"]
            if type(input_tokens) is not int or type(output_tokens) is not int:
                raise ValueError("Unexpected usage")
            usage = TokenUsage(prompt_tokens=input_tokens, completion_tokens=output_tokens,
                               total_tokens=input_tokens + output_tokens)
            data = {"task_type": task["choice"], "difficulty": difficulty["choice"],
                    "confidence": difficulty["confidence"]}
        except (AttributeError, KeyError, TypeError, ValueError):
            raise ClassifierOutputError("Invalid TypeSafe response") from None
        return parse_classification(json.dumps(data), usage)


async def route_case(
    case: SmokeCase, classifier: PromptClassifier | None, provider: ModelProvider, *,
    request_id: str, fixed_tier: str | None = None,
) -> dict:
    traces = InMemoryTraceStore()
    clock = MonotonicClock()
    router = PromptRouter(
        providers=dict.fromkeys((tier.vendor for tier in TIERS.values()), provider),
        policies={APP_ID: POLICY}, classifier=classifier, traces=traces, clock=clock,
        confidence_threshold=CONFIDENCE_THRESHOLD, classifier_timeout_ms=CLASSIFIER_TIMEOUT_MS,
    )
    started_at = clock.now_ms()
    result = await router.route_prompt(
        CALLER, APP_ID, case.prompt, messages=(ChatMessage(role="user", content=case.prompt),),
        model_id=fixed_tier, request_id=request_id,
    )
    elapsed = round(clock.now_ms() - started_at)
    trace = traces.get(request_id)
    attempts = trace.attempts if trace else ()
    selected_tier = trace.selected_route[0] if trace and trace.selected_route else None
    actual_tier = next((attempt.model_id for attempt in reversed(attempts) if attempt.outcome == "success"), None)
    return {
        "case_id": case.case_id, "request_id": request_id, "strategy": fixed_tier or "router",
        "status": result.status, "error_code": result.error_code, "latency_ms": elapsed,
        "answer_pass": score_answer(result.answer, case.answer) if result.answer is not None else None,
        "difficulty": trace.difficulty if trace else None,
        "task_type": trace.task_type if trace else None,
        "confidence": trace.confidence if trace else None,
        "classifier_status": trace.classifier_status if trace else None,
        "selected_tier": selected_tier, "actual_tier": actual_tier,
        "actual_model": TIERS[actual_tier].model if actual_tier else None,
        "attempts": [
            {"tier": attempt.model_id, "model": TIERS[attempt.model_id].model,
             "outcome": attempt.outcome, "failure": attempt.failure, "output_error": attempt.output_error}
            for attempt in attempts
        ],
    }


def type_safe_key() -> str:
    value = (dotenv_values(".env", interpolate=False).get("TYPESAFE_API_KEY") or "").strip()
    key = re.fullmatch(r"([A-Za-z0-9._~+/=-]+)(?:\s*#[^\r\n]*)?", value)
    if not key:
        raise SystemExit("Missing or malformed TYPESAFE_API_KEY in .env")
    return key.group(1)


def generation_terms(tier: str) -> tuple[tuple[Decimal, Decimal], int]:
    return TIERS[tier].prices, MAX_OUTPUT_TOKENS


async def run(output: Path, budget: Decimal, compare_fixed: bool) -> dict:
    settings = get_settings()
    keys = {"gemini": settings.gemini_api_key.strip(), "openai": settings.openai_api_key.strip()}
    if not all(keys.values()):
        raise SystemExit("Both GEMINI_API_KEY and OPENAI_API_KEY are required")
    jev_key = type_safe_key()
    output.mkdir(parents=True)
    ledger = open_ledger(output, budget)
    provider = LiteLLMProvider({
        name: ModelBinding(tier.vendor, tier.model, keys[tier.vendor], MAX_OUTPUT_TOKENS,
                           ATTEMPT_TIMEOUT_MS / 1000, 4096, tier.reasoning_effort)
        for name, tier in TIERS.items()
    })
    results = []
    strategies = ("router", *TIERS) if compare_fixed else ("router",)
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {jev_key}"},
                                 timeout=CLASSIFIER_TIMEOUT_MS / 1000, follow_redirects=False) as client:
        classifier = JevClassifier(client)
        with (output / "cases.jsonl").open("x", encoding="utf-8", newline="\n") as handle:
            for case in CASES:
                for strategy in strategies:
                    if ledger.exhausted:
                        break
                    request_id = uuid.uuid4().hex
                    detail = {"request_id": request_id, "case_id": case.case_id, "arm": strategy}
                    budgeted = BudgetedProvider(provider, ledger, generation_terms, **detail)
                    judge = BudgetedClassifier(classifier, ledger, JEV_PRICE, **detail) if strategy == "router" else None
                    row = await route_case(case, judge, budgeted, request_id=request_id,
                                           fixed_tier=None if strategy == "router" else strategy)
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    handle.flush()
                    results.append(row)

    report = {
        "experiment": POLICY.version, "classifier": JEV_MODEL, "confidence_threshold": CONFIDENCE_THRESHOLD,
        "routes": {label: list(tiers) for label, tiers in POLICY.routes.items()},
        "models": {name: {"id": t.model, "reasoning_effort": t.reasoning_effort,
                          "input_output_usd_per_million": list(map(str, t.prices))} for name, t in TIERS.items()},
        "expected_cases_per_strategy": len(CASES), "budget_usd": str(budget),
        "budget_exhausted": ledger.exhausted, "ledger_totals": {key: str(value) for key, value in ledger.totals().items()},
        "strategies": {
            strategy: {
                "ran": sum(row["strategy"] == strategy for row in results),
                "success": sum(row["strategy"] == strategy and row["status"] == "success" for row in results),
                "correct": sum(row["strategy"] == strategy and row["answer_pass"] is True for row in results),
            }
            for strategy in strategies
        },
        "cases": results,
    }
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="New directory for the live run and budget ledger")
    parser.add_argument("--budget-usd", type=Decimal, default=Decimal("0.25"))
    parser.add_argument("--compare-fixed", action="store_true", help="Run the same synthetic cases with each fixed tier")
    args = parser.parse_args()
    if not args.budget_usd.is_finite() or args.budget_usd <= 0:
        parser.error("--budget-usd must be finite and positive")
    report = asyncio.run(run(args.output_dir, args.budget_usd, args.compare_fixed))
    print(json.dumps(report["strategies"], ensure_ascii=False))


if __name__ == "__main__":
    main()

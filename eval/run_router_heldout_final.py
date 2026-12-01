"""Khóa Router v2 trước khi đánh giá held-out qua F01. Chỉ ghi metadata."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import uuid
from contextlib import AsyncExitStack
from decimal import Decimal
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from eval.fit_router_v2 import EMBED_PRICE
from eval.guarded import BudgetedClassifier, BudgetedProvider, BudgetExceededError, BudgetLedger, max_cost, usage_cost
from eval.outcomes import SCORED
from eval.pilot_data import Pilot, PilotCase
from eval.run_clean_benchmark import (
    CLASSIFIER_MODELS,
    CLASSIFIER_TIMEOUT_MS,
    DEV_MAX_OUTPUT_TOKENS,
    GENERATOR_TIMEOUT_MS,
    GENERATORS,
    JUDGE_MAX_TOKENS,
    JUDGE_MODEL,
    JUDGE_PRICE,
    JUDGE_SCHEMA,
    JUDGE_SYSTEM_PROMPT,
    RegressionEgress,
    RegressionProvider,
    _live_provider,
    _make_openai_client,
    _model_binding,
    _regression_safe_text,
    score_deterministic,
)
from eval.run_pilot import run_tool_case
from eval.run_router_comparison import BudgetedEmbeddings, require_egress_app
from src.config import get_settings
from src.models.f02 import ChatMessage
from src.models.observability import TokenUsage
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot
from src.services.active_gateway import ActiveRoutingSettings
from src.services.learned_router import MODEL_SCHEMA, LearnedRouterClassifier
from src.services.prompt_classifier import OpenAIPromptClassifier, load_classifier_prompt
from src.services.prompt_routing import PromptRouter

OUT = Path("eval/results/heldout-final")
ROOT = Path(__file__).resolve().parents[1]
STRATEGIES = ("fixed_cheap", "fixed_strong", "rules_only", "classifier_v1", "router_v2")
FALLBACK_THRESHOLD = .20


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def write_new(path: Path, value: dict) -> None:
    with path.open("x", encoding="utf-8") as file:
        file.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def candidate(model: Path) -> dict:
    blob = model.read_bytes()
    data = json.loads(blob)
    cheap, strong = data["cheap"], data["strong"]
    if (
        data["schema"] != MODEL_SCHEMA or data["kind"] not in ("knn", "logistic")
        or cheap == strong or cheap not in GENERATORS or strong not in GENERATORS
        or not 0 <= data["threshold"] <= 1
    ):
        raise ValueError("Artifact Router v2 không hợp lệ")
    LearnedRouterClassifier.from_file(model, client=object(), expected_sha256=sha(blob))
    return {"schema": MODEL_SCHEMA, "kind": data["kind"], "threshold": data["threshold"],
            "model_sha256": sha(blob), "cheap": cheap, "strong": strong,
            "generator_models": {key: GENERATORS[key].model for key in (cheap, strong)},
            "generator_prices": {key: [str(GENERATORS[key].price_in), str(GENERATORS[key].price_out)]
                                 for key in (cheap, strong)},
            "classifier_v1": CLASSIFIER_MODELS["gpt54_nano"].model,
            "classifier_prompt_sha256": sha(load_classifier_prompt("v1").encode()),
            "judge_config_sha256": sha(json.dumps({"model": JUDGE_MODEL, "prompt": JUDGE_SYSTEM_PROMPT,
                                                 "schema": JUDGE_SCHEMA}, sort_keys=True).encode()),
            "max_output_tokens": DEV_MAX_OUTPUT_TOKENS}


def load_sealed(path: Path, expected: str) -> list[dict]:
    if path.resolve().is_relative_to(ROOT) or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("Cần tệp niêm phong bên ngoài repo và SHA-256 hợp lệ")
    raw = path.read_bytes()
    if sha(raw) != expected:
        raise ValueError("SHA-256 test niêm phong không khớp")
    try:
        rows = [json.loads(line) for line in raw.decode("utf-8-sig").splitlines() if line.strip()]
        if not rows or len({row["case_id"] for row in rows}) != len(rows):
            raise ValueError
        for row in rows:
            if row["split"] not in ("test", "heldout", "held_out") or not row["prompt"].strip() or not row["app_id"]:
                raise ValueError
            grading = row["grading"]
            if grading in ("json", "tool") and not isinstance(row["answer"], dict):
                raise ValueError
            if grading == "reference" and not row["answer"].strip():
                raise ValueError
            if grading == "rubric" and (not 2 <= len(row["rubric"]) <= 4
                                        or not all(isinstance(item, str) and item.strip() for item in row["rubric"])):
                raise ValueError
            if grading == "tool":
                if not row["calls"] or row["domain"] not in ("it-helpdesk", "cskh"):
                    raise ValueError
                expected_db = ROOT / f"eval/datasets/routing_pilot/{row['domain']}/db.json"
                if (ROOT / row["db"]).resolve() != expected_db:
                    raise ValueError
                if Pilot(row["domain"]).app_id != row["app_id"]:
                    raise ValueError
            if grading not in ("json", "reference", "rubric", "tool"):
                raise ValueError
    except (ValueError, AttributeError, KeyError, TypeError, RecursionError):
        raise ValueError("Tệp test niêm phong sai schema") from None
    return rows


def claim(out: Path, digest: str, locked: dict, count: int) -> Path:
    run = out / digest
    run.mkdir(parents=True, exist_ok=False)  # Giữ khóa cả khi tiến trình dừng giữa chừng.
    write_new(run / "started.json", {"test_sha256": digest, "candidate": locked, "cases": count})
    return run


async def rubric_verdict(row: dict, answer: str, client, guard: RegressionEgress, ledger: BudgetLedger, detail: dict):
    criteria = "\n".join(_regression_safe_text(item) for item in row["rubric"])
    body = f"<question>\n{_regression_safe_text(row['prompt'])}\n</question>\n<response>\n{answer}\n</response>\n<criteria>\n{criteria}\n</criteria>"
    guard.check(JUDGE_SYSTEM_PROMPT, body)
    reservation = max_cost(len((JUDGE_SYSTEM_PROMPT + body).encode("utf-8")) + 512, JUDGE_MAX_TOKENS, JUDGE_PRICE)
    call = ledger.reserve(reservation, kind="judge", **detail)
    try:
        result = await client.chat.completions.create(
            model=JUDGE_MODEL, temperature=0, max_completion_tokens=JUDGE_MAX_TOKENS,
            messages=[{"role": "system", "content": JUDGE_SYSTEM_PROMPT}, {"role": "user", "content": body}],
            response_format={"type": "json_schema", "json_schema": {"name": "rubric_verdict", "strict": True,
                                                                    "schema": JUDGE_SCHEMA}},
        )
        if result.usage is not None:
            usage = TokenUsage(prompt_tokens=result.usage.prompt_tokens, completion_tokens=result.usage.completion_tokens,
                               total_tokens=result.usage.total_tokens)
            ledger.settle(call, usage_cost(usage, JUDGE_PRICE))
        flags = json.loads(result.choices[0].message.content)["criteria_passed"]
        if len(flags) == len(row["rubric"]) and all(isinstance(item, bool) for item in flags):
            return all(flags)
    except Exception:
        return None
    return None


def terms(model: str) -> tuple[tuple[Decimal, Decimal], int]:
    spec = GENERATORS[model]
    return (spec.price_in, spec.price_out), DEV_MAX_OUTPUT_TOKENS


class BoundProviders:
    def __init__(self, providers: dict) -> None:
        self.providers = providers

    async def invoke(self, model_id: str, payload: str):
        return await self.providers[model_id].invoke(model_id, payload)


async def evaluate(row: dict, index: int, strategy: str, locked: dict, learned: LearnedRouterClassifier | None,
                   ledger: BudgetLedger,
                   inner, client, last_call: dict[str, float]) -> dict:
    cheap, strong = locked["cheap"], locked["strong"]
    fixed = {"fixed_cheap": cheap, "fixed_strong": strong}.get(strategy)
    app = row["app_id"]
    detail = {"case_number": str(index), "strategy": strategy}
    guard = RegressionEgress(app)
    classifier = None
    if strategy == "classifier_v1":
        spec = CLASSIFIER_MODELS["gpt54_nano"].profile
        classifier = BudgetedClassifier(OpenAIPromptClassifier(
            client, locked["classifier_v1"], max_output_tokens=spec.max_output_tokens,
            reasoning_effort=spec.reasoning_effort, prompt_version="v1",
        ), ledger, (spec.input_price, spec.output_price), **detail)
    elif strategy == "router_v2":
        if learned is None:
            raise ValueError("Chưa nạp Router v2 đã khóa")
        embedding = SimpleNamespace(embeddings=BudgetedEmbeddings(client.embeddings.create, ledger, EMBED_PRICE, **detail))
        classifier = LearnedRouterClassifier(learned.estimator, learned.threshold, client=embedding,
                                             embedding_dimensions=learned.embedding_dimensions)
    routes = {d: (fixed,) if fixed else ((strong,) if d == "hard" else (cheap, strong))
              for d in ("easy", "medium", "hard")}
    models = tuple(ModelCandidate(key, "eval", True, GENERATOR_TIMEOUT_MS, 0) for key in (cheap, strong))
    policy = PolicySnapshot("heldout-final", app, models, routes, "hard",
                            2 * (GENERATOR_TIMEOUT_MS + 5000) + CLASSIFIER_TIMEOUT_MS, 0,
                            allow_external_egress=True, use_rubric_on_classifier_failure=strategy == "rules_only")
    provider = RegressionProvider(BudgetedProvider(inner, ledger, terms, **detail), guard, last_call)
    router = PromptRouter(providers={"eval": provider}, policies={app: policy}, classifier=classifier,
                          confidence_threshold=.60, classifier_timeout_ms=CLASSIFIER_TIMEOUT_MS,
                          response_filter=_regression_safe_text)
    traces = []
    prompt = _regression_safe_text(row["prompt"])
    started = monotonic()

    async def turn(messages: tuple[ChatMessage, ...]):
        # Giữ chọn model từ lượt đầu cho chuỗi tool. Các lượt sau vẫn đi qua F01.
        model_id = fixed or (traces[0].attempts[0].model_id if traces and traces[0].attempts else None)
        result = await router.route_prompt(CallerContext("heldout-eval", "ai_engineer", frozenset({app})), app, prompt,
                                           messages=messages, model_id=model_id, request_id=uuid.uuid4().hex)
        trace = router.traces.get(result.request_id)
        if trace is not None:
            traces.append(trace)
        return result.answer if result.status == "success" else None

    if row["grading"] == "tool":
        fixture = PilotCase(str(index), str(index), "fixture", "reasoning", "hard", prompt, row["answer"],
                            tuple(row["calls"]))
        verdict = (await run_tool_case(Pilot(row["domain"]), fixture, turn))["outcome"]
        scored = None if verdict == "provider_error" else verdict == "pass"
        response_ok = verdict != "provider_error"
    else:
        answer = await turn((ChatMessage(role="user", content=prompt),))
        response_ok = answer is not None
        scored = None
        if response_ok and row["grading"] == "rubric":
            scored = await rubric_verdict(row, answer, client, guard, ledger, detail)
        elif response_ok:
            scored = score_deterministic(row, answer)
    attempts = [attempt for trace in traces for attempt in trace.attempts]
    calls = [entry for entry in ledger.call_entries() if all(entry.get(k) == v for k, v in detail.items())]
    measured = [Decimal(entry["actual"]) for entry in calls if entry["kind"] != "judge" and entry["actual"] is not None]
    system_calls = [entry for entry in calls if entry["kind"] != "judge"]
    cost = str(sum(measured, Decimal(0))) if system_calls and len(system_calls) == len(measured) else None
    fallback = any(len(trace.attempts) > 1 or trace.classifier_status in ("error", "timeout", "low_confidence")
                   for trace in traces)
    return {"case_number": index, "strategy": strategy,
            "status": "correct" if scored is True else ("wrong" if scored is False else
                                                        "unscored" if response_ok else "provider_error"),
            "usd": cost, "latency_ms": round((monotonic() - started) * 1000),
            "selected_strong": bool(attempts and attempts[0].model_id == strong),
            "fallback": fallback, "egress_blocks": guard.violations,
            "attempt_errors": [attempt.error_code for attempt in attempts if attempt.error_code]}


def summarize_result(results: list[dict], count: int) -> dict:
    metrics = {}
    for strategy in STRATEGIES:
        rows = [row for row in results if row["strategy"] == strategy]
        cost_rows = [Decimal(row["usd"]) for row in rows if row["usd"] is not None]
        rate = sum(row["fallback"] for row in rows) / len(rows) if rows else None
        metrics[strategy] = {"completed": len(rows), "scored": sum(row["status"] in SCORED for row in rows),
                             "correct": sum(row["status"] == "correct" for row in rows),
                             "cost_cases": len(cost_rows), "cost_usd": str(sum(cost_rows, Decimal(0))),
                             "strong_share": sum(row["selected_strong"] for row in rows) / len(rows) if rows else None,
                             "fallback_share": rate, "fallback_above_20_percent": rate is not None and rate > FALLBACK_THRESHOLD}
    routed, strong = metrics["router_v2"], metrics["fixed_strong"]
    complete = count and all(row["scored"] == count == row["cost_cases"] for row in (routed, strong))
    metrics["g_core"] = (
        (routed["correct"] - strong["correct"]) * 20 >= -count
        and Decimal(routed["cost_usd"]) <= Decimal(".70") * Decimal(strong["cost_usd"])
    ) if complete else None
    fixed = {}
    for strategy in ("fixed_cheap", "fixed_strong"):
        fixed[strategy] = {row.get("case_number"): row for row in results if row["strategy"] == strategy}
    cheap_rows, strong_rows = fixed["fixed_cheap"], fixed["fixed_strong"]
    common = [(cheap_rows[i], strong_rows[i]) for i in cheap_rows.keys() & strong_rows.keys()
              if cheap_rows[i]["status"] in SCORED and strong_rows[i]["status"] in SCORED]
    oracle_costs = []
    for cheap, strong in common:
        correct_rows = [row for row in (cheap, strong) if row["status"] == "correct"]
        candidates = correct_rows or [cheap, strong]
        if all(row["usd"] is not None for row in candidates):
            oracle_costs.append(min(Decimal(row["usd"]) for row in candidates))
    metrics["oracle_pair"] = {
        "scored": len(common),
        "correct": sum(c["status"] == "correct" or s["status"] == "correct" for c, s in common),
        "cost_cases": len(oracle_costs), "cost_usd": str(sum(oracle_costs, Decimal(0))),
    }
    for name in ("rules_only", "classifier_v1", "router_v2"):
        p = metrics[name]["strong_share"]
        if p is not None and common:
            correct = sum((1 - p) * (c["status"] == "correct") + p * (s["status"] == "correct") for c, s in common)
            complete_cost = [(c, s) for c, s in common if c["usd"] is not None and s["usd"] is not None]
            cost = sum((1 - Decimal(str(p))) * Decimal(c["usd"]) + Decimal(str(p)) * Decimal(s["usd"])
                       for c, s in complete_cost)
            metrics[name]["random_same_strong_share"] = {"scored": len(common), "expected_correct": correct,
                                                         "cost_cases": len(complete_cost), "expected_cost_usd": str(cost)}
    names = (*STRATEGIES, "oracle_pair")
    eligible = {name: (Decimal(metrics[name]["cost_usd"]), metrics[name]["correct"]) for name in names
                if count and metrics[name]["scored"] == count == metrics[name]["cost_cases"]}
    for name in names:
        point = eligible.get(name)
        metrics[name]["pareto"] = None if point is None else not any(
            other != point and other[0] <= point[0] and other[1] >= point[1] for other in eligible.values()
        )
    return metrics


async def run(rows: list[dict], locked: dict, model: Path, target: Path, budget: Decimal) -> int:
    inner = BoundProviders({key: _live_provider(GENERATORS[key]) for key in (locked["cheap"], locked["strong"])})
    ledger = BudgetLedger(target / "budget_ledger.jsonl", budget)
    results, last_call = [], {}
    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(_make_openai_client(30))
        learned = LearnedRouterClassifier.from_file(model, client=client, expected_sha256=locked["model_sha256"])
        with (target / "progress.jsonl").open("x", encoding="utf-8") as progress:
            for index, row in enumerate(rows, start=1):
                for strategy in STRATEGIES:
                    if ledger.exhausted:
                        break
                    try:
                        result = await evaluate(row, index, strategy, locked, learned, ledger, inner, client, last_call)
                    except BudgetExceededError:
                        break
                    results.append(result)
                    progress.write(json.dumps(result, ensure_ascii=False) + "\n")
                    progress.flush()
                    os.fsync(progress.fileno())
                if ledger.exhausted:
                    break
    metrics = summarize_result(results, len(rows))
    write_new(target / "report.json", {"cases": len(rows), "metrics": metrics,
                                     "test_sha256": target.name, "candidate": locked,
                                     "ledger": {k: str(v) for k, v in ledger.totals().items()}})
    print(json.dumps({"g_core": metrics["g_core"], "cases": len(rows), "measurements": len(results)}))
    return int(len(results) != len(rows) * len(STRATEGIES) or metrics["g_core"] is None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--candidate-lock", required=True, type=Path)
    parser.add_argument("--lock", action="store_true")
    parser.add_argument("--sealed-test", type=Path)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--budget-usd", type=Decimal)
    args = parser.parse_args()
    try:
        current = candidate(args.model)
        if args.lock:
            if args.sealed_test or args.expected_sha256:
                parser.error("Khóa ứng viên trước khi nhận tập test")
            write_new(args.candidate_lock, current)
            return 0
        if not args.sealed_test or not args.expected_sha256:
            parser.error("Cần --sealed-test và --expected-sha256")
        if args.budget_usd is None or not args.budget_usd.is_finite() or args.budget_usd <= 0:
            parser.error("Cần --budget-usd hữu hạn và dương theo hạn mức đã duyệt")
        if current != json.loads(args.candidate_lock.read_bytes()):
            raise ValueError("Ứng viên khác khóa")
        digest = args.expected_sha256
        if re.fullmatch(r"[a-f0-9]{64}", digest) and (OUT / digest).exists():
            raise ValueError("SHA-256 test đã có một lượt bắt đầu")
        rows = load_sealed(args.sealed_test, digest)
        settings, config = get_settings(), ActiveRoutingSettings()
        for app in sorted({row["app_id"] for row in rows}):
            require_egress_app(app, settings, config)
        for key in (current["cheap"], current["strong"]):
            _model_binding(GENERATORS[key], DEV_MAX_OUTPUT_TOKENS)
        if not settings.openai_api_key.strip():
            raise ValueError("Thiếu cấu hình classifier")
        target = claim(OUT, digest, current, len(rows))
        return asyncio.run(run(rows, current, args.model, target, args.budget_usd))
    except (Exception, SystemExit) as error:
        if isinstance(error, SystemExit) and error.code == 2:
            return 2
        # Lỗi từ file, scoring hoặc provider có thể chứa nội dung. Không in chi tiết.
        print("Dừng held-out · kiểm tra khóa ứng viên, SHA-256, schema, quyền egress hoặc lượt đã bắt đầu.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

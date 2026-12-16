"""Khóa Router v2 trước khi đánh giá held-out qua F01. Chỉ ghi metadata."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import sys
import uuid
from contextlib import AsyncExitStack
from decimal import Decimal
from functools import partial
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from eval.calibrate_router_judge import V3_VERSIONS, approved_v3_calibration, judge_config_sha256
from eval.compare_router_families import (
    CHEAP,
    FAMILIES,
    FAMILY_SCHEMA,
    LLM_THRESHOLDS,
    STRONG,
    llm_classifier,
    llm_profile,
)
from eval.fit_router_v2 import EMBED_PRICE, KS, TAUS
from eval.guarded import BudgetedClassifier, BudgetedProvider, BudgetExceededError, BudgetLedger, max_cost, usage_cost
from eval.heldout_dispatch import (
    DailyQuotaError,
    PacedRouterClock,
    ProviderPacer,
    RateRetriesExhaustedError,
    SharedGeneration,
)
from eval.heldout_rate_preflight import GENERATION_MODE, probe_models
from eval.heldout_runs import PAIR2_SCHEMA, claim, run_attempt, void_main, write_new
from eval.judge_evidence import EVIDENCE_VERSIONS, evidence_flags
from eval.outcomes import SCORED, bootstrap_diff
from eval.pilot_data import Pilot, PilotCase
from eval.reference_scoring import REFERENCE_SCORER_V2
from eval.router_pair2 import MODELS as PAIR2_MODELS
from eval.router_pair2 import safe_candidate_metadata as safe_pair2_candidate_metadata
from eval.router_pair2_metrics import ROUTERS as PAIR2_ROUTERS
from eval.router_pair2_metrics import STRATEGIES as PAIR2_STRATEGIES
from eval.run_clean_benchmark import (
    CLASSIFIER_TIMEOUT_MS,
    DEV_MAX_OUTPUT_TOKENS,
    GENERATOR_TIMEOUT_MS,
    GENERATORS,
    JUDGE_MODEL,
    JUDGE_PRICE,
    RegressionClassifier,
    RegressionEgress,
    RegressionProvider,
    _live_provider,
    _make_openai_client,
    _model_binding,
    _regression_safe_text,
    judge_config,
    score_deterministic,
)
from eval.run_pilot import run_tool_case
from eval.run_router_comparison import BudgetedEmbeddings, require_egress_app
from src.core.config import get_settings
from src.gateway.active_gateway import ActiveRoutingSettings
from src.gateway.learned_router import LearnedRouterClassifier
from src.gateway.prompt_routing import PromptRouter, ProviderTimeoutError
from src.models.f02 import ChatMessage
from src.models.observability import TokenUsage
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot

OUT = Path("eval/results/heldout-final")
PUBLISHED = Path("eval/results/heldout-final-published")
ROOT = Path(__file__).resolve().parents[1]
STRATEGIES = ("fixed_cheap", "fixed_strong", "rules_only", "classifier_prod", *FAMILIES)
REPORT_SCHEMA = "p135-heldout-final-v3"
LOCK_SCHEMA = "p135-heldout-candidate-v3"
FALLBACK_THRESHOLD = .20


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def production_classifier() -> dict:
    return {**llm_profile("gpt54_nano"), "confidence_threshold": .70}


def valid_family_config(family: str, config: dict) -> bool:
    if not isinstance(config, dict):
        return False
    kind = config.get("kind")
    if family == "rules_best" and kind == "rules":
        return config.keys() == {"kind", "routes"} and valid_routes(config["routes"])
    if family == "llm_best" and kind == "llm":
        try:
            profile = llm_profile(config["classifier"])
        except (KeyError, ValueError):
            return False
        return (
            config.keys() == (profile.keys() | {"kind", "routes", "confidence_threshold"})
            and all(config[key] == val for key, val in profile.items())
            and type(config["confidence_threshold"]) in (int, float)
            and config["confidence_threshold"] in LLM_THRESHOLDS
            and valid_routes(config["routes"]) and config["routes"]["easy"] == CHEAP
        )
    if ((family, kind) in (("rules_best", "logistic"), ("embedding_best", "knn"))
            and config.keys() == {"kind", "threshold", "k"}):
        return (type(config["threshold"]) in (int, float) and config["threshold"] in TAUS
                and (config["k"] is None if kind == "logistic" else type(config["k"]) is int and config["k"] in KS))
    return False


def valid_routes(routes: dict) -> bool:
    return (isinstance(routes, dict) and routes.keys() == {"easy", "medium", "hard"}
            and routes["hard"] == STRONG and routes["easy"] in (CHEAP, STRONG) and routes["medium"] in (CHEAP, STRONG))


def candidate(families: Path, calibration: Path | None = None) -> dict:
    report = json.loads((families / "report.json").read_bytes())
    results = report["families"]
    if results.keys() != set(FAMILIES):
        raise ValueError("Thiếu một họ router trong báo cáo dev")
    pinned = {}
    for family in FAMILIES:
        selected = results[family]["selected"]
        if selected is None:
            raise ValueError(f"Chưa có ứng viên dev cho {family}")
        path = families / f"{family}.json"
        raw = path.read_bytes()
        data = json.loads(raw)
        digest = sha(raw)
        config = data["config"]
        if (digest != selected["sha256"] or config != selected["config"]
                or data["family"] != family or (data["cheap"], data["strong"]) != (CHEAP, STRONG)
                or not valid_family_config(family, config)):
            raise ValueError(f"SHA hoặc cấu hình dev sai cho {family}")
        if config["kind"] in ("logistic", "knn"):
            if data["kind"] != config["kind"] or data["threshold"] != config["threshold"]:
                raise ValueError(f"Estimator khác cấu hình đã chọn cho {family}")
            if config["kind"] == "knn" and data["parameters"]["k"] != config["k"]:
                raise ValueError("Số láng giềng không khớp kết quả dev")
            LearnedRouterClassifier.from_file(path, client=object(), expected_sha256=digest)
        elif data["schema"] != FAMILY_SCHEMA:
            raise ValueError("Sai schema họ router")
        pinned[family] = {"config": config, "sha256": digest}
    judge_version = calibration_sha = None
    if calibration is not None:
        calibration_sha, judge_version = approved_v3_calibration(calibration)
    if report["judge_version"] != judge_version:
        raise ValueError("Chế độ chấm phải khớp giữa dev và candidate")
    return {
        "schema": LOCK_SCHEMA, "families": pinned, "cheap": CHEAP, "strong": STRONG,
        "generator_models": {key: GENERATORS[key].model for key in (CHEAP, STRONG)},
        "generator_prices": {key: [str(GENERATORS[key].price_in), str(GENERATORS[key].price_out)]
                             for key in (CHEAP, STRONG)},
        "classifier_prod": production_classifier(), "judge_version": judge_version,
        "judge_config_sha256": judge_config_sha256(judge_version) if judge_version else None,
        "calibration_sha256": calibration_sha,
        "reference_scorer": REFERENCE_SCORER_V2, "max_output_tokens": DEV_MAX_OUTPUT_TOKENS,
    }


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


async def rubric_verdict(
    row: dict, answer: str, client, guard: RegressionEgress, ledger: BudgetLedger, detail: dict, *, version: str = "v1",
):
    system_prompt, schema, max_tokens = judge_config(version)
    safe_answer = _regression_safe_text(answer)
    criteria = "\n".join(f"{i}. {_regression_safe_text(item)}" for i, item in enumerate(row["rubric"], start=1))
    body = (f"<question>\n{_regression_safe_text(row['prompt'])}\n</question>\n\n"
            f"<response>\n{safe_answer}\n</response>\n\n<criteria>\n{criteria}\n</criteria>")
    guard.check(system_prompt, body)
    reservation = max_cost(len((system_prompt + body).encode("utf-8")) + 512, max_tokens, JUDGE_PRICE)
    call = ledger.reserve(reservation, kind="judge", **detail)
    try:
        result = await client.chat.completions.create(
            model=JUDGE_MODEL, temperature=0, max_completion_tokens=max_tokens,
            messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": body}],
            response_format={"type": "json_schema", "json_schema": {"name": "rubric_verdict", "strict": True,
                                                                    "schema": schema}},
        )
        if result.usage is not None:
            usage = TokenUsage(prompt_tokens=result.usage.prompt_tokens, completion_tokens=result.usage.completion_tokens,
                               total_tokens=result.usage.total_tokens)
            ledger.settle(call, usage_cost(usage, JUDGE_PRICE))
        content = result.choices[0].message.content
        flags = (
            evidence_flags(content, safe_answer, len(row["rubric"]), version=version, criteria_text=row["rubric"])
            if version in EVIDENCE_VERSIONS else json.loads(content)["criteria_passed"]
        )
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


class TimedDecisionRouter(PromptRouter):
    """Measure the F01 route decision, including the local rubric when used."""

    decision_ms: float | None = None

    async def _decide(self, prompt, policy, budget):
        started = monotonic()
        try:
            return await super()._decide(prompt, policy, budget)
        finally:
            self.decision_ms = (monotonic() - started) * 1000


def strategy_plan(strategy: str, locked: dict) -> tuple[str | None, dict, dict | None]:
    cheap, strong = locked["cheap"], locked["strong"]
    fixed = {"fixed_cheap": cheap, "fixed_strong": strong}.get(strategy)
    if fixed:
        return fixed, dict.fromkeys(("easy", "medium", "hard"), fixed), None
    default = {"easy": cheap, "medium": cheap, "hard": strong}
    if strategy == "rules_only":
        return None, default, None
    if strategy == "classifier_prod":
        return None, default, {"kind": "llm", **locked["classifier_prod"]}
    config = locked["families"][strategy]["config"]
    return None, config.get("routes", default), config


async def evaluate(row: dict, index: int, strategy: str, locked: dict, learned: LearnedRouterClassifier | None,
                   ledger: BudgetLedger,
                   inner, client, last_call: dict[str, float], *,
                   pair2_terms=None, pacer: ProviderPacer | None = None, shared: SharedGeneration | None = None) -> dict:
    cheap, strong = locked["cheap"], locked["strong"]
    fixed, mapping, config = strategy_plan(strategy, locked)
    app = row["app_id"]
    detail = {"case_number": str(index), "strategy": strategy}
    guard = RegressionEgress(app)
    classifier = None
    confidence, classifier_timeout = .60, CLASSIFIER_TIMEOUT_MS
    terminal: list[Exception] = []
    generation_samples = []

    async def dispatch(provider, callback, timeout_ms):
        if terminal:
            raise terminal[0]
        if pacer is None:
            return await callback()
        return await pacer.call(provider, strategy, callback, timeout_ms=timeout_ms, terminal=terminal)

    kind = config["kind"] if config else None
    if kind == "llm":
        confidence, classifier_timeout = config["confidence_threshold"], config["timeout_ms"]
        budgeted = BudgetedClassifier(llm_classifier(client, config), ledger, tuple(map(Decimal, config["prices"])),
                                       **detail)
        async def classify(prompt):
            return await dispatch("openai", partial(budgeted.classify, prompt), config["timeout_ms"])

        classifier = RegressionClassifier(SimpleNamespace(model=budgeted.model, classify=classify), guard)
    elif kind in ("logistic", "knn"):
        if learned is None:
            raise ValueError("Chưa nạp estimator đã khóa")
        if kind == "knn":
            budgeted_embedding = BudgetedEmbeddings(client.embeddings.create, ledger, EMBED_PRICE, **detail)

            async def embed(**options):
                return await dispatch("openai", partial(budgeted_embedding.create, **options), CLASSIFIER_TIMEOUT_MS)

            embedding = SimpleNamespace(embeddings=SimpleNamespace(create=embed))
            learned = LearnedRouterClassifier(learned.estimator, learned.threshold, client=embedding,
                                              embedding_dimensions=learned.embedding_dimensions)
        classifier = RegressionClassifier(learned, guard)
    routes = {level: (model, strong) if model == cheap and not fixed and pair2_terms is None else (model,)
              for level, model in mapping.items()}

    models = tuple(ModelCandidate(key, "eval", True, GENERATOR_TIMEOUT_MS, 0) for key in (cheap, strong))
    policy = PolicySnapshot("heldout-final", app, models, routes, "hard",
                            2 * (GENERATOR_TIMEOUT_MS + 5000) + CLASSIFIER_TIMEOUT_MS, 0,
                            allow_external_egress=True, use_rubric_on_classifier_failure=kind in (None, "rules"))
    budgeted_provider = BudgetedProvider(inner, ledger, pair2_terms or terms, **detail)

    async def paced_generation(model, payload):
        guard.check(*(message["content"] for message in json.loads(payload)["messages"]))

        async def call():
            try:
                return await dispatch(GENERATORS[model].vendor, partial(budgeted_provider.invoke, model, payload),
                                      GENERATOR_TIMEOUT_MS)
            except RateRetriesExhaustedError:
                # Kết thúc thử lại của một model sinh. F01 vẫn quyết định fallback theo tuyến đã khóa.
                if shared is not None and isinstance(terminal[-1], RateRetriesExhaustedError):
                    terminal.pop()
                raise

        if terminal:
            raise terminal[0]
        if shared is not None:
            sample, reused = await shared.get(index, model, payload, call)
            generation_samples.append((model, sample, reused))
            return sample.replay()
        try:
            return await call()
        except TimeoutError:
            raise ProviderTimeoutError from None

    provider = (SimpleNamespace(invoke=paced_generation) if pacer
                else RegressionProvider(budgeted_provider, guard, last_call))
    router_type = TimedDecisionRouter if pair2_terms is not None else PromptRouter
    router = router_type(providers={"eval": provider}, policies={app: policy}, classifier=classifier,
                         confidence_threshold=confidence, classifier_timeout_ms=classifier_timeout,
                         response_filter=_regression_safe_text, clock=PacedRouterClock() if pacer else None)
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
            if locked["judge_version"]:
                scored = await rubric_verdict(row, answer, client, guard, ledger, detail, version=locked["judge_version"])
        elif response_ok:
            scored = score_deterministic(row, answer, reference_v2=True)
    elapsed_ms = (monotonic() - started) * 1000
    if terminal and isinstance(terminal[0], (BudgetExceededError, DailyQuotaError)):
        raise terminal[0]
    if terminal:
        scored, response_ok = None, False
    attempts = [attempt for trace in traces for attempt in trace.attempts]
    calls = [entry for entry in ledger.call_entries() if all(entry.get(k) == v for k, v in detail.items())]
    measured = [Decimal(entry["actual"]) for entry in calls if entry["kind"] != "judge" and entry["actual"] is not None]
    system_calls = [entry for entry in calls if entry["kind"] != "judge"]
    cost = str(sum(measured, Decimal(0))) if system_calls and len(system_calls) == len(measured) else None
    fallback = any(len(trace.attempts) > 1 or trace.classifier_status in ("error", "timeout", "low_confidence")
                   for trace in traces)
    generation_dispatched = (bool(generation_samples) if shared is not None
                             else pacer is None or any(entry["kind"] == "generation" for entry in calls))
    result = {"case_number": index, "strategy": strategy, "automatic": row["grading"] != "rubric",
            "status": "correct" if scored is True else ("wrong" if scored is False else
                                                        "unscored" if response_ok else "provider_error"),
            "usd": cost, "latency_ms": round((monotonic() - started) * 1000),
            "selected_strong": bool(generation_dispatched and attempts and attempts[0].model_id == strong),
            "fallback": fallback and generation_dispatched, "egress_blocks": guard.violations,
            "attempt_errors": [attempt.error_code for attempt in attempts if attempt.error_code]}
    if pair2_terms is not None:
        successful_attempts = [attempt for attempt in attempts if attempt.outcome == "success"] if response_ok else []
        generation = None if any(attempt.usage is None for attempt in successful_attempts) else sum(
            (usage_cost(attempt.usage, pair2_terms(attempt.model_id)[0]) for attempt in successful_attempts), Decimal(0)
        )
        router_cost = Decimal(0)
        if kind in ("llm", "knn") and traces and traces[0].classifier_status in ("success", "low_confidence"):
            price = tuple(map(Decimal, config["prices"])) if kind == "llm" else (EMBED_PRICE, Decimal(0))
            router_usage = traces[0].classifier_usage
            router_cost = usage_cost(router_usage, price) if router_usage is not None else None
        total = generation + router_cost if generation is not None and router_cost is not None else None
        pending = [Decimal(entry["amount"]) for entry in system_calls if entry["actual"] is None]
        result.update(
            usd=str(total) if total is not None else None,
            router_usd=str(router_cost) if router_cost is not None else None,
            latency_ms=round(elapsed_ms, 3),
            router_ms=(round(router.decision_ms, 3) if router.decision_ms is not None else None) if not fixed else 0,
            unsettled_calls=len(pending),
            pending_usd=str(sum(pending, Decimal(0))),
            error_retry_usd=str(sum(measured, Decimal(0)) - total) if total is not None else None,
        )
        if shared is not None:
            generation_costs = [
                usage_cost(sample.usage, pair2_terms(model)[0]) if sample.usage is not None
                else Decimal(0) if sample.error and sample.error[2].get("status_code") in (429, 503)
                else None for model, sample, _ in generation_samples
            ]
            router_entries = [entry for entry in system_calls if entry["kind"] != "generation"]
            router_cost = (sum((Decimal(entry["actual"]) for entry in router_entries), Decimal(0))
                           if all(entry["actual"] is not None for entry in router_entries) else None)
            generation_cost = sum(generation_costs, Decimal(0)) if None not in generation_costs else None
            own_generation_cost = sum(
                (fee for (_, _, reused), fee in zip(generation_samples, generation_costs, strict=True)
                 if not reused and fee is not None), Decimal(0),
            )
            actual_generation_cost = sum(
                (Decimal(entry["actual"]) for entry in system_calls
                 if entry["kind"] == "generation" and entry["actual"] is not None), Decimal(0),
            )
            router_ms = router.decision_ms if not fixed else 0
            result.update(
                generation_reuses=sum(reused for _, _, reused in generation_samples),
                usd=str(generation_cost + router_cost) if generation_cost is not None and router_cost is not None else None,
                router_usd=str(router_cost) if router_cost is not None else None,
                router_ms=round(router_ms, 3) if router_ms is not None else None,
                latency_ms=round((router_ms or 0) + sum(sample.latency_ms for _, sample, _ in generation_samples), 3),
                error_retry_usd=str(actual_generation_cost - own_generation_cost),
            )
    return result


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
    strong_metrics = metrics["fixed_strong"]
    for strategy in STRATEGIES:
        routed = metrics[strategy]
        complete = count and all(row["scored"] == count == row["cost_cases"] for row in (routed, strong_metrics))
        routed["g_core"] = (
            (routed["correct"] - strong_metrics["correct"]) * 20 >= -count
            and Decimal(routed["cost_usd"]) <= Decimal(".70") * Decimal(strong_metrics["cost_usd"])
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
    for name in STRATEGIES[2:]:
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
    for strategy in STRATEGIES:
        chosen = {row["case_number"]: row for row in results if row["strategy"] == strategy}
        for baseline, reference in (("vs_fixed_cheap", cheap_rows), ("vs_fixed_strong", strong_rows)):
            paired = [i for i in sorted(reference.keys() & chosen.keys())
                      if reference[i]["status"] in SCORED and chosen[i]["status"] in SCORED]
            actual = [int(chosen[i]["status"] == "correct") for i in paired]
            control = [int(reference[i]["status"] == "correct") for i in paired]
            metrics[strategy][baseline] = {
                "pairs": len(paired), "expected_pairs": count,
                "delta": (sum(actual) - sum(control)) / len(paired) if paired else None,
                "bootstrap_95": list(bootstrap_diff(actual, control)),
            }
    return metrics


METRIC_KEYS = frozenset((
    *STRATEGIES, "g_core", "oracle_pair", "vs_fixed_cheap", "vs_fixed_strong", "completed", "scored", "correct",
    "cost_cases", "cost_usd", "strong_share", "fallback_share", "fallback_above_20_percent",
    "random_same_strong_share", "expected_correct", "expected_cost_usd", "pareto", "pairs", "expected_pairs",
    "delta", "bootstrap_95",
))
LEDGER_KEYS = frozenset(("billed_usd", "reserved_usd", "total_usd", "known_usd", "pending_usd",
                         "committed_usd", "pending_calls", "calls", "settled_usd", "remaining_usd"))
DECIMAL_TEXT = re.compile(r"-?(?:[0-9]+(?:\.[0-9]+)?)(?:[eE][+-]?[0-9]+)?")


def numeric_aggregate(value, keys: frozenset[str]) -> bool:
    if isinstance(value, dict):
        return value.keys() <= keys and all(numeric_aggregate(item, keys) for item in value.values())
    if isinstance(value, list):
        return len(value) == 2 and all(numeric_aggregate(item, keys) for item in value)
    if value is None or type(value) in (bool, int):
        return True
    if type(value) is float:
        return math.isfinite(value)
    return isinstance(value, str) and DECIMAL_TEXT.fullmatch(value) is not None


def safe_candidate_metadata(lock: dict) -> bool:
    if not isinstance(lock, dict) or lock.keys() != {
        "schema", "families", "cheap", "strong", "generator_models", "generator_prices",
        "classifier_prod", "judge_version", "judge_config_sha256", "calibration_sha256",
        "reference_scorer", "max_output_tokens",
    }:
        return False
    judge = lock["judge_version"]
    if judge is None:
        judge_ok = lock["judge_config_sha256"] is None and lock["calibration_sha256"] is None
    else:
        judge_ok = (judge in V3_VERSIONS
                    and lock["judge_config_sha256"] == judge_config_sha256(judge)
                    and isinstance(lock["calibration_sha256"], str)
                    and re.fullmatch(r"[a-f0-9]{64}", lock["calibration_sha256"]) is not None)
    return (
        lock["schema"] == LOCK_SCHEMA and (lock["cheap"], lock["strong"]) == (CHEAP, STRONG)
        and isinstance(lock["families"], dict) and lock["families"].keys() == set(FAMILIES)
        and all(isinstance(item, dict) and item.keys() == {"config", "sha256"}
                and isinstance(item["sha256"], str) and re.fullmatch(r"[a-f0-9]{64}", item["sha256"])
                and valid_family_config(family, item["config"]) for family, item in lock["families"].items())
        and lock["generator_models"] == {key: GENERATORS[key].model for key in (CHEAP, STRONG)}
        and lock["generator_prices"] == {key: [str(GENERATORS[key].price_in), str(GENERATORS[key].price_out)]
                                         for key in (CHEAP, STRONG)}
        and lock["reference_scorer"] == REFERENCE_SCORER_V2 and judge_ok
        and lock["classifier_prod"] == production_classifier() and lock["max_output_tokens"] == DEV_MAX_OUTPUT_TOKENS
    )


PAIR2_METRICS = frozenset((
    "correct", "cases", "accuracy_pct", "cost_usd", "cost_cases", "old_cost_usd", "cost_pct_strong",
    "router_cost_usd", "router_cost_cases", "latency", "router_latency", "strong_share_pct", "g_core",
    "cohort_g_core", "bootstrap_vs_strong", "bootstrap_vs_random_same_share", "delta_vs_random_same_share",
    "beats_random_same_share",
))
PAIR2_LATENCY = frozenset(("p50_ms", "p95_ms", "coverage"))
PAIR2_REPORT_FIELDS = frozenset((
    "schema", "test_sha256", "automatic_cases", "finish_status", "measurements", "provider_errors",
    "generation_mode", "provider_calls_by_model", "generation_reuses_by_strategy", "attempt",
    "candidate_lock_sha256", "metrics", "candidate", "ledger", "overhead",
))


def unique_report_fields(items: list[tuple[str, object]]) -> dict:
    # Publication preserves bytes. Reject duplicate keys that json.loads would otherwise discard.
    fields = dict(items)
    if len(fields) != len(items):
        raise ValueError("Báo cáo có trường JSON trùng tên")
    return fields


def safe_pair2_metrics(metrics: dict, cases: int) -> bool:
    names = {*PAIR2_STRATEGIES, "random_50", "oracle", *(f"random_same_share/{name}" for name in PAIR2_ROUTERS)}
    if not isinstance(metrics, dict) or metrics.keys() != names:
        return False
    for row in metrics.values():
        if not isinstance(row, dict) or row.keys() != PAIR2_METRICS or row["cases"] != cases:
            return False
        for key in ("latency", "router_latency"):
            if not isinstance(row[key], dict) or row[key].keys() != PAIR2_LATENCY:
                return False
        if not numeric_aggregate(row, PAIR2_METRICS | PAIR2_LATENCY):
            return False
    return True


def safe_pair2_report(report: dict, digest: str) -> bool:
    attempt = report.get("attempt")
    if type(attempt) is not int or attempt not in (1, 2):
        return False
    fields = PAIR2_REPORT_FIELDS | ({"void_record"} if attempt == 2 else set())
    cases = report.get("automatic_cases")
    if (report.keys() != fields or type(cases) is not int or cases <= 0
            or report["finish_status"] != "completed" or report["generation_mode"] != GENERATION_MODE
            or type(report["measurements"]) is not int or report["measurements"] != cases * len(PAIR2_STRATEGIES)
            or type(report["provider_errors"]) is not int or not 0 <= report["provider_errors"] <= report["measurements"]
            or not isinstance(lock_sha := report["candidate_lock_sha256"], str)
            or re.fullmatch(r"[a-f0-9]{64}", lock_sha) is None
            or (attempt == 2 and report["void_record"] != f"eval/results/heldout-final-void/{digest}-1/VOID.json")
            or not safe_pair2_candidate_metadata(report["candidate"])):
        return False
    models = set(PAIR2_MODELS) | {model.model for model in probe_models(report["candidate"])}
    vendors = {arm.vendor for arm in PAIR2_MODELS.values()}
    reuses = report["generation_reuses_by_strategy"]
    calls = report["provider_calls_by_model"]
    overhead = report["overhead"]
    if (not isinstance(reuses, dict) or reuses.keys() != set(PAIR2_STRATEGIES)
            or not isinstance(calls, dict) or not calls.keys() <= models
            or any(type(count) is not int or count < 0 for count in (*reuses.values(), *calls.values()))
            or not isinstance(overhead, dict)
            or overhead.keys() != {"retry_counts", "pause_s", "error_retry_usd", "pending_usd"}):
        return False
    retry_counts, pause = overhead["retry_counts"], overhead["pause_s"]
    return (
        isinstance(retry_counts, dict) and retry_counts.keys() == set(PAIR2_STRATEGIES)
        and all(isinstance(row, dict) and row.keys() == vendors
                and all(type(count) is int and count >= 0 for count in row.values()) for row in retry_counts.values())
        and isinstance(pause, dict) and pause.keys() == vendors
        and all(type(value) in (int, float) and math.isfinite(value) and value > 0 for value in pause.values())
        and all(isinstance(overhead[key], str) and DECIMAL_TEXT.fullmatch(overhead[key])
                for key in ("error_retry_usd", "pending_usd"))
        and isinstance(report["ledger"], dict) and numeric_aggregate(report["ledger"], LEDGER_KEYS)
        and safe_pair2_metrics(report["metrics"], cases)
    )


def publish_report(digest: str, source: Path = OUT, destination: Path = PUBLISHED) -> Path:
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("SHA-256 test không hợp lệ")
    origin = source / digest / "report.json"
    if not origin.resolve().is_relative_to(source.resolve()):
        raise ValueError("Báo cáo nằm ngoài thư mục lượt chạy")
    raw = origin.read_bytes()
    report = json.loads(raw, object_pairs_hook=unique_report_fields)
    if not isinstance(report, dict) or report.get("test_sha256") != digest:
        raise ValueError("Báo cáo không đúng schema tổng hợp")
    if report.get("schema") == PAIR2_SCHEMA:
        valid = safe_pair2_report(report, digest)
    else:
        valid = (
            report.keys() == {"schema", "test_sha256", "cases", "automatic_cases", "metrics", "automatic_metrics",
                              "candidate", "ledger"} and report["schema"] == REPORT_SCHEMA
            and type(report["cases"]) is int and type(report["automatic_cases"]) is int
            and 0 <= report["automatic_cases"] <= report["cases"]
            and numeric_aggregate(report["metrics"], METRIC_KEYS)
            and numeric_aggregate(report["automatic_metrics"], METRIC_KEYS)
            and numeric_aggregate(report["ledger"], LEDGER_KEYS)
            and safe_candidate_metadata(report["candidate"])
        )
    if not valid:
        raise ValueError("Báo cáo chứa dữ liệu ngoài whitelist tổng hợp")
    path = destination / digest / "report.json"
    if not path.resolve().is_relative_to(destination.resolve()):
        raise ValueError("Thư mục công bố không hợp lệ")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_bytes() == raw:
        return path
    with path.open("xb") as output:
        output.write(raw)
    return path


def publish_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Công bố duy nhất report.json tổng hợp đã lọc")
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    try:
        print(publish_report(args.sha256))
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print("Không thể công bố báo cáo tổng hợp của SHA đã chọn.")
        return 1


async def run(rows: list[dict], locked: dict, families: Path, target: Path, budget: Decimal) -> int:
    inner = BoundProviders({key: _live_provider(GENERATORS[key]) for key in (locked["cheap"], locked["strong"])})
    ledger = BudgetLedger(target / "budget_ledger.jsonl", budget)
    results, last_call = [], {}
    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(_make_openai_client(30))
        estimators = {
            name: LearnedRouterClassifier.from_file(families / f"{name}.json", client=client,
                                                    expected_sha256=family["sha256"])
            for name, family in locked["families"].items() if family["config"]["kind"] in ("logistic", "knn")
        }
        with (target / "progress.jsonl").open("x", encoding="utf-8") as progress:
            for index, row in enumerate(rows, start=1):
                if row["grading"] == "rubric" and locked["judge_version"] is None:
                    continue
                for strategy in STRATEGIES:
                    if ledger.exhausted:
                        break
                    try:
                        result = await evaluate(row, index, strategy, locked, estimators.get(strategy), ledger, inner, client, last_call)
                    except BudgetExceededError:
                        break
                    results.append(result)
                    progress.write(json.dumps(result, ensure_ascii=False) + "\n")
                    progress.flush()
                    os.fsync(progress.fileno())
                if ledger.exhausted:
                    break
    metrics = summarize_result(results, len(rows))
    auto_count = sum(row["grading"] != "rubric" for row in rows)
    automatic = summarize_result([row for row in results if row["automatic"]], auto_count)
    write_new(target / "report.json", {"schema": REPORT_SCHEMA, "cases": len(rows), "metrics": metrics,
                                     "automatic_cases": auto_count, "automatic_metrics": automatic,
                                     "test_sha256": target.name, "candidate": locked,
                                     "ledger": {k: str(v) for k, v in ledger.totals().items()}})
    print(json.dumps({
        "g_core": {name: metrics[name]["g_core"] for name in STRATEGIES},
        "g_core_automatic": {name: automatic[name]["g_core"] for name in STRATEGIES},
        "cases": len(rows), "measurements": len(results),
    }))
    expected = len(rows) if locked["judge_version"] else auto_count
    cohort = metrics if locked["judge_version"] else automatic
    return int(len(results) != expected * len(STRATEGIES) or not expected
               or any(cohort[name]["g_core"] is None for name in STRATEGIES))


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] == ["publish"]:
        return publish_main(arguments[1:])
    if arguments[:1] == ["void"]:
        return void_main(arguments[1:], OUT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--families", required=True, type=Path)
    parser.add_argument("--candidate-lock", required=True, type=Path)
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--lock", action="store_true")
    parser.add_argument("--sealed-test", type=Path)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--budget-usd", type=Decimal)
    args = parser.parse_args(arguments)
    try:
        current = candidate(args.families, args.calibration)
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
        run_attempt(OUT, digest)
        rows = load_sealed(args.sealed_test, digest)
        settings, config = get_settings(), ActiveRoutingSettings()
        for app in sorted({row["app_id"] for row in rows}):
            require_egress_app(app, settings, config)
        for key in (current["cheap"], current["strong"]):
            _model_binding(GENERATORS[key], DEV_MAX_OUTPUT_TOKENS)
        if not settings.openai_api_key.strip():
            raise ValueError("Thiếu cấu hình classifier")
        target = claim(OUT, digest, current, len(rows))
        return asyncio.run(run(rows, current, args.families, target, args.budget_usd))
    except (Exception, SystemExit) as error:
        if isinstance(error, SystemExit) and error.code == 2:
            return 2
        # Lỗi từ file, scoring hoặc provider có thể chứa nội dung. Không in chi tiết.
        print("Dừng held-out · kiểm tra khóa ứng viên, calibration, SHA-256, schema, quyền egress hoặc lượt đã bắt đầu.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

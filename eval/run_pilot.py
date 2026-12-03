"""Offline smoke of both pilot apps, F01 routing strategies and real local JSON tools."""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
from collections import Counter
from collections.abc import Awaitable, Callable
from math import ceil
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from eval.pilot_data import TOOL_PROMPT, Pilot, PilotCase, catalog, score_answer
from eval.routing_suite import CombinedScorer, RoutingSuite, SupplementalCase, combined_catalog
from src.models.f02 import ChatMessage
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot, ProviderCompletion
from src.services.applications import AppStore
from src.services.prompt_classifier import LLMClassification
from src.services.prompt_routing import PromptRouter, ProviderTimeoutError

STRATEGIES = ("fixed-cheap", "fixed-strong", "rules-only", "llm-router")
TOOL_PROTOCOL = 'Để gọi tool, trả một JSON dạng {"name":"tên_tool","arguments":{"record_id":"mã hồ sơ"}}.'
MAX_TOOL_TURNS = 4
Turn = Callable[[tuple[ChatMessage, ...]], Awaitable[str | None]]


async def run_tool_case(pilot: Pilot, case: PilotCase, turn: Turn) -> dict:
    messages = (
        ChatMessage(role="system", content=f"{TOOL_PROMPT} {TOOL_PROTOCOL}"),
        ChatMessage(role="user", content=case.prompt),
    )
    observed = []
    for _ in range(MAX_TOOL_TURNS):
        reply = await turn(messages)
        if reply is None:
            return {"outcome": "provider_error", "tool_calls": observed}
        try:
            candidate = json.loads(reply)
        except json.JSONDecodeError:
            candidate = None
        if not isinstance(candidate, dict) or set(candidate) != {"name", "arguments"}:
            outcome = "pass" if score_answer(reply, case.answer) else "wrong_answer"
            if observed != list(case.calls):
                outcome = "tool_mismatch"
            return {"outcome": outcome, "tool_calls": observed}
        observed.append(candidate)
        try:
            if not isinstance(candidate["arguments"], dict) or not isinstance(candidate["name"], str):
                raise ValueError("Invalid tool request")
            result = pilot.call_tool(candidate["name"], candidate["arguments"])
        except ValueError:
            return {"outcome": "tool_invalid", "tool_calls": observed}
        messages += (
            ChatMessage(role="assistant", content=reply),
            ChatMessage(role="user", content="Kết quả tool: " + json.dumps(result, ensure_ascii=False)),
        )
    return {"outcome": "tool_limit", "tool_calls": observed}


class _ScriptedProvider:
    def __init__(self, case: PilotCase, simulate_timeout: bool) -> None:
        self.case = case
        self.calls = 0
        self.simulate_timeout = simulate_timeout

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        if self.simulate_timeout:
            self.simulate_timeout = False
            raise ProviderTimeoutError("Scripted pilot timeout")
        if isinstance(self.case, SupplementalCase):
            return ProviderCompletion(self.case.fixture_response())
        messages = json.loads(payload)["messages"]
        index = self.calls
        self.calls += 1
        if index < len(self.case.calls):
            answer = self.case.calls[index]
        elif self.case.calls:
            result = {}
            for message in messages:
                if message["role"] == "user" and message["content"].startswith("Kết quả tool: "):
                    result.update(json.loads(message["content"].removeprefix("Kết quả tool: ")))
            answer = {key: result[key] for key in self.case.answer}
        else:
            answer = self.case.answer
        return ProviderCompletion(json.dumps(answer, ensure_ascii=False))


class _ScriptedClassifier:
    def __init__(self, case: PilotCase, model: str) -> None:
        self.case = case
        self.model = model

    async def classify(self, _prompt: str) -> LLMClassification:
        return LLMClassification(self.case.task_type, self.case.difficulty, 0.95, None)


def _sample(cases: tuple[PilotCase, ...], text_count: int, tool_count: int) -> list[PilotCase]:
    text = [case for case in cases if not case.calls]
    tool = [case for case in cases if case.calls]
    missing = next(case for case in tool if case.answer.get("found") is False)
    multiple = next(case for case in tool if len(case.calls) > 1)
    ordered_tool = [missing, multiple, *(case for case in tool if case not in (missing, multiple))]
    return [*text[:text_count], *ordered_tool[:tool_count]]


async def _smoke_case(pilot, case, config, policy, caller, strategy, *, simulate_timeout):
    scripted = _ScriptedProvider(case, simulate_timeout)
    classifier = _ScriptedClassifier(case, config["classifier"]) if strategy == "llm-router" else None
    router = PromptRouter(providers={"pilot_stub": scripted}, policies={policy.app_id: policy}, classifier=classifier)
    selected_model = {"fixed-cheap": config["fixed_cheap"], "fixed-strong": config["fixed_strong"]}.get(strategy)
    traces = []

    async def turn(messages: tuple[ChatMessage, ...]) -> str | None:
        nonlocal selected_model
        result = await router.route_prompt(caller, policy.app_id, case.prompt, messages=messages,
                                           temperature=0, model_id=selected_model)
        trace = router.traces.get(result.request_id)
        if trace is not None:
            traces.append(trace)
        if result.status == "success":
            selected_model = trace.attempts[-1].model_id
        return result.answer

    started = perf_counter()
    if case.calls:
        verdict = await run_tool_case(pilot, case, turn)
    else:
        reply = await turn((ChatMessage(role="user", content=case.prompt),))
        if reply is None:
            outcome = "provider_error"
        else:
            passed = CombinedScorer().verdict(case.case_id, case.answer, reply)
            outcome = {True: "pass", False: "wrong_answer", None: "pending_review"}[passed]
        verdict = {"outcome": outcome, "tool_calls": []}
    return {
        **verdict, "case_id": case.case_id, "application_id": policy.app_id, "topic": case.topic,
        "dataset_source": "attached" if isinstance(case, SupplementalCase) else "pilot",
        "strategy": strategy, "model": selected_model,
        "classifier_status": traces[0].classifier_status if traces else None,
        "fallback_used": any(trace.fallback_used for trace in traces),
        "request_ids": [trace.request_id for trace in traces],
        "attempts": [{"model_id": item.model_id, "outcome": item.outcome}
                     for trace in traces for item in trace.attempts],
        "local_latency_ms": round((perf_counter() - started) * 1000, 3),
    }


async def run_smoke(split: str, text_count: int, tool_count: int, *, supplement: RoutingSuite | None = None) -> tuple[dict, list[dict]]:
    config = combined_catalog() if supplement is not None else catalog()
    store = AppStore()
    cheap, strong = config["fixed_cheap"], config["fixed_strong"]
    rows, applications = [], []
    apps = dict(config["apps"])
    if supplement is not None:
        apps["sales"] = {"name": "Sales (Offline Eval)", "description": "Bộ câu Sales đi kèm dữ liệu bổ sung."}
    for domain, app in apps.items():
        pilot = Pilot(domain) if domain in config["apps"] else None
        owner = store.add_user(f"{domain}@example.test", secrets.token_hex(16), "ai_engineer")
        created = store.create_app(owner, app["name"], app["description"])
        applications.append({"domain": domain, "application_id": created.id, "name": created.name})
        policy = PolicySnapshot(
            "pilot_smoke_v1", created.id,
            tuple(ModelCandidate(model, "pilot_stub", True, 1000, 0) for model in (cheap, strong)),
            {"easy": (cheap, strong), "medium": (cheap, strong), "hard": (strong, cheap)}, "hard", 4000, 0,
        )
        caller = CallerContext(owner.id, "ai_engineer", frozenset({created.id}))
        cases = _sample(pilot.cases(split), text_count, tool_count) if pilot else []
        if supplement is not None:
            cases.extend(supplement.supplemental(domain, split))
        for index, case in enumerate(cases):
            for strategy in STRATEGIES:
                rows.append(await _smoke_case(pilot, case, config, policy, caller, strategy,
                                              simulate_timeout=index == 0 and strategy in {"rules-only", "llm-router"}))
    results = []
    for app in applications:
        for strategy in STRATEGIES:
            group = [row for row in rows if row["application_id"] == app["application_id"] and row["strategy"] == strategy]
            outcomes = Counter(row["outcome"] for row in group)
            latencies = sorted(row["local_latency_ms"] for row in group)
            graded = outcomes["pass"] + outcomes["wrong_answer"]
            evaluated = len(group) - outcomes["pending_review"]
            results.append({
                "domain": app["domain"], "strategy": strategy, "total_cases": len(group), "outcomes": outcomes,
                "pass_rate": outcomes["pass"] / evaluated if evaluated else None, "graded_cases": graded,
                "total_cost_usd": None, "provider_p95_ms": None,
                "fallback_cases": sum(row["fallback_used"] for row in group),
                "local_p50_ms": latencies[ceil(0.50 * len(group)) - 1],
                "local_p95_ms": latencies[ceil(0.95 * len(group)) - 1],
            })
    return {
        "source": "offline_smoke", "dataset_version": config["version"], "split": split,
        "applications": applications, "results": results,
        "models": {"fixed-cheap": cheap, "fixed-strong": strong, "classifier": config["classifier"]},
    }, rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--text-cases", type=int, default=3)
    parser.add_argument("--tool-cases", type=int, default=2)
    parser.add_argument("--output-dir", type=Path, default=Path("eval/results/f05-pilot"))
    args = parser.parse_args()
    sizes = (96, 64) if args.split == "dev" else (24, 16)
    if not (0 <= args.text_cases <= sizes[0] and 0 <= args.tool_cases <= sizes[1]
            and args.text_cases + args.tool_cases > 0):
        parser.error(f"Choose up to {sizes[0]} text and {sizes[1]} tool cases, with at least one case")
    report, rows = asyncio.run(run_smoke(args.split, args.text_cases, args.tool_cases))
    report["run_id"] = f"pilot_{uuid4().hex}"
    directory = args.output_dir / report["run_id"]
    directory.mkdir(parents=True)
    for name, payload in (("report.json", report), ("cases.json", rows)):
        (directory / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(directory / "report.json")
    return int(any(row["outcome"] != "pass" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())

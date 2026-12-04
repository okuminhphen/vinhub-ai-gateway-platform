"""Budgeted, opt-in live execution of the frozen G3 held-out benchmark."""

import argparse
import asyncio
import json
import os
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from openai import AsyncOpenAI

from eval.guarded import BudgetedClassifier, BudgetedProvider, open_ledger
from eval.pilot_data import score_answer
from eval.run_benchmark_g3 import B3_STRATEGIES, NEW_HELDOUT, OUTPUT, file_sha, read_rows, rules_arm, sha, write_json
from src.config import get_settings
from src.db import is_postgres, open_postgres
from src.models.f02 import ChatMessage
from src.models.routing import CallerContext
from src.services.active_gateway import (
    ActivePolicyGateway,
    ActiveRoutingSettings,
    classifier_reasoning_effort,
    resolve_classifier_api_key,
)
from src.services.evaluation_live import parse_external_egress_apps
from src.services.local_catalog import OPENAI_BASE_URL
from src.services.observability import InMemoryTraceStore as GatewayTraceStore
from src.services.postgres_policy_store import read_active_snapshot
from src.services.prompt_classifier import OpenAIPromptClassifier
from src.services.prompt_routing import InMemoryTraceStore, MonotonicClock, PromptRouter


def validate_scope(config, targets):
    allowed = parse_external_egress_apps(config.external_egress_app_ids)
    missing = [domain for domain, (app, _) in targets.items() if app not in allowed]
    if missing:
        raise ValueError("External egress is disabled for " + ", ".join(missing))


def read_prices(path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    prices = {}
    for name, rates in raw.items():
        pair = tuple(Decimal(str(rates[direction])) for direction in ("input", "output"))
        if any(not price.is_finite() or price <= 0 for price in pair):
            raise ValueError(f"Positive finite rates are required for {name}")
        prices[name] = pair
    return prices


def routing_plan(routing, strategy, prompt, pick, cheap, strong):
    policy = routing.policy
    if strategy == "router_current":
        return policy, None
    if strategy == "fixed_cheap":
        return policy, cheap
    if strategy == "fixed_strong":
        return policy, strong
    first = rules_arm(prompt, cheap, strong) if strategy == "rules_only" else (cheap if pick == "cheap" else strong)
    route = (cheap, strong) if first == cheap else (strong,)
    return replace(policy, routes=dict.fromkeys(policy.routes, route), task_routes={},
                   classifier_cost_units=0, use_rubric_on_classifier_failure=False), None


async def execute_case(gateway, config, record, case, strategy, pick, ids, model_names, prices, ledger, classifier):
    app = record.snapshot.application_id
    message = ChatMessage(role="user", content=case["prompt"])
    routing = gateway.bind_snapshot(record, app, [message], datetime.now(UTC))
    policy, explicit = routing_plan(routing, strategy, message.content, pick, *ids)
    request_id = "g3_" + uuid.uuid4().hex
    detail = {"case_id": case["case_id"], "strategy": strategy, "request_id": request_id}

    def terms(model):
        return prices[model_names[model]], config.max_output_tokens

    providers = {key: BudgetedProvider(provider, ledger, terms, **detail)
                 for key, provider in routing.providers.items()}
    budget_classifier = None
    if strategy == "router_current":
        policy = replace(policy, classifier_cost_units=config.classifier_reservation)
        budget_classifier = BudgetedClassifier(classifier, ledger, prices[config.classifier_model], **detail)
    traces = InMemoryTraceStore()
    clock = MonotonicClock()
    router = PromptRouter(providers=providers, policies={app: policy}, traces=traces, clock=clock,
                          classifier=budget_classifier, classifier_timeout_ms=config.classifier_timeout_ms,
                          confidence_threshold=config.confidence_threshold)
    started = clock.now_ms()
    result = await router.route_prompt(CallerContext("eval_g3", "ai_engineer", frozenset({app})), app, message.content,
                                       messages=(message,), temperature=0, model_id=explicit,
                                       request_id=request_id, started_ms=started)
    latency = round(clock.now_ms() - started)
    trace = traces.get(request_id)
    entries = [entry for entry in ledger.call_entries() if entry.get("request_id") == request_id]
    complete = all(entry["actual"] is not None for entry in entries)
    cost = str(sum((Decimal(entry["actual"]) for entry in entries), Decimal(0))) if complete else None
    reasons = []
    attempts = trace.attempts if trace else ()
    if trace and strategy == "router_current" and attempts and trace.classifier_status in (
        "low_confidence", "error", "timeout", "skipped",
    ):
        reasons.append("classifier_" + trace.classifier_status)
    if trace and trace.fallback_used:
        reasons.append("generator_error")
    answer = result.answer
    return {
        **detail, "outcome": ("not_run" if ledger.exhausted and not entries else result.status),
        "answer_pass": score_answer(answer, case["answer"]) if answer is not None else None,
        "response_sha256": sha(answer.encode()) if answer is not None else None,
        "cost_usd": cost if entries or result.status == "success" else None,
        "first_model": model_names[attempts[0].model_id] if attempts else None,
        "final_model": model_names[attempts[-1].model_id] if attempts and answer is not None else None,
        "model_attempts": [model_names[attempt.model_id] for attempt in attempts],
        "latency_ms": latency, "fallback_reasons": reasons, "error_code": result.error_code,
    }


def preflight(args, settings, config):
    if settings.app_env != "development" or not is_postgres(settings.database_url):
        raise ValueError("Use the development environment with PostgreSQL")
    targets = {"it-helpdesk": (args.it_app, args.it_policy), "cskh": (args.cskh_app, args.cskh_policy)}
    validate_scope(config, targets)
    with open_postgres(settings.database_url) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        if not conn.execute("SELECT 1 FROM users WHERE id=%s AND role='platform_admin'", (args.actor_id,)).fetchone():
            raise ValueError("An existing Platform Admin actor is required")

    lock_path = args.benchmark / "b3-router-lock.json"
    manifest = json.loads((args.benchmark / "b3-heldout-manifest.json").read_text(encoding="utf-8"))
    if manifest["dataset_sha256"] != file_sha(NEW_HELDOUT) or manifest["router_lock_sha256"] != file_sha(lock_path):
        raise ValueError("Dataset or router differs from the frozen B3 manifest")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    cases = read_rows(NEW_HELDOUT)
    if len(cases) != 60 or sorted(cases) != manifest["cases"]:
        raise ValueError("Expected exactly the 60 frozen B3 cases")
    prices = read_prices(args.prices)
    key = resolve_classifier_api_key(settings, config) if config.classifier_model else ""
    if not key or config.classifier_model not in prices:
        raise ValueError("Current classifier credentials and its verified price are required")
    gateway = ActivePolicyGateway(settings, config, GatewayTraceStore())
    bound = {}
    for domain, (app, version) in targets.items():
        record = read_active_snapshot(settings.database_url, app)
        if not record or record.version != version or record.snapshot.application_id != app:
            raise ValueError(f"{domain} requires the exact app-scoped active snapshot {version}")
        names = {model.id: model.model_name for model in record.snapshot.models}
        required = list(lock["models"].values())
        if any(list(names.values()).count(name) != 1 for name in required) or set(names.values()) - prices.keys():
            raise ValueError(f"{domain} needs both model bindings and verified prices for every candidate")
        ids = tuple(next(i for i, name in names.items() if name == lock["models"][tier]) for tier in ("cheap", "strong"))
        for case in cases.values():
            if case["domain"] == domain:
                routing = gateway.bind_snapshot(record, app, [ChatMessage(role="user", content=case["prompt"])],
                                                datetime.now(UTC))
                if {model.model_id for model in routing.policy.models} != set(names):
                    raise ValueError(f"{domain} has a stale or ineligible catalog binding for {case['case_id']}")
        bound[domain] = (record, ids, names)
    return gateway, key, prices, bound, cases, manifest


async def run(args, directory, setup, config, settings):
    gateway, key, prices, bound, cases, manifest = setup
    binding = {
        "dataset_sha256": manifest["dataset_sha256"], "router_lock_sha256": manifest["router_lock_sha256"],
        "runner_sha256": file_sha(Path(__file__)), "prices_sha256": file_sha(args.prices),
        "routing_fingerprint": config.fingerprint(classifier_available=True, environment=settings.app_env),
        "classifier": config.classifier_model, "classifier_prompt": config.classifier_prompt_version,
        "budget_usd": str(args.budget_usd),
        "rates_per_million": {model: list(map(str, pair)) for model, pair in prices.items()},
        "apps": {domain: {"id": record.snapshot.application_id, "policy": record.version,
                          "policy_hash": record.snapshot.config_hash, "models": names}
                 for domain, (record, _, names) in bound.items()},
    }
    locked = directory / "run-manifest.json"
    if locked.exists() and json.loads(locked.read_text(encoding="utf-8")) != binding:
        raise ValueError("Resume requires identical run configuration")
    write_json(locked, binding)
    observations = directory / "observations.jsonl"
    ledger = open_ledger(directory, args.budget_usd)
    saved = [json.loads(line) for line in observations.read_text(encoding="utf-8").splitlines()] if observations.exists() else []
    finished = {(row["case_id"], row["strategy"]) for row in saved if row["outcome"] != "not_run"}
    unresolved = {(entry["case_id"], entry["strategy"]) for entry in ledger.call_entries()} - finished
    if unresolved:
        raise ValueError("A prior dispatch has no recorded outcome. Reconcile its ledger before resuming.")
    async with AsyncOpenAI(api_key=key, base_url=OPENAI_BASE_URL, max_retries=0,
                           timeout=config.classifier_timeout_ms / 1000) as client:
        classifier = OpenAIPromptClassifier(
            client, config.classifier_model, max_output_tokens=config.classifier_max_output,
            reasoning_effort=classifier_reasoning_effort(config.classifier_model),
            prompt_version=config.classifier_prompt_version,
        )
        with observations.open("a", encoding="utf-8") as output:
            for case in cases.values():
                record, ids, names = bound[case["domain"]]
                pick = manifest["offline_picks"][case["case_id"]]["tier"]
                for arm in B3_STRATEGIES:
                    if (case["case_id"], arm) in finished:
                        continue
                    row = await execute_case(gateway, config, record, case, arm, pick, ids, names, prices, ledger, classifier)
                    if row["outcome"] != "not_run":
                        output.write(json.dumps(row) + "\n")
                        output.flush()
                        os.fsync(output.fileno())
                    if ledger.exhausted:
                        print("B3 stopped at budget limit:", observations)
                        return
    print("B3 complete:", observations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("it-app", "it-policy", "cskh-app", "cskh-policy", "actor-id"):
        parser.add_argument("--" + flag, required=True)
    parser.add_argument("--budget-usd", type=Decimal, required=True)
    parser.add_argument("--prices", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, default=OUTPUT)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()
    if not args.budget_usd.is_finite() or args.budget_usd <= 0:
        parser.error("Budget must be positive and finite")
    settings, config = get_settings(), ActiveRoutingSettings()
    try:
        setup = preflight(args, settings, config)
        if args.preflight_only:
            print("Verified frozen dataset, egress, bindings and prices. No provider calls.")
            return
        args.run_dir.mkdir(parents=True, exist_ok=True)
        lock = args.run_dir / "live-run.lock"
        lock.touch(exist_ok=False)
        try:
            asyncio.run(run(args, args.run_dir, setup, config, settings))
        finally:
            lock.unlink(missing_ok=True)
    except (ValueError, FileExistsError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

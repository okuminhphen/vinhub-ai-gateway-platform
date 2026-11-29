"""F05 routing benchmark CLI. Supports explicit offline fixture mode and isolated live provider mode."""

import argparse
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

GROQ_CLASSIFIER_MODEL = "qwen/qwen3.8-27b"


def _run_live(args) -> int:
    from contextlib import AsyncExitStack, asynccontextmanager
    from dataclasses import replace
    from hashlib import sha256

    from httpx import AsyncClient
    from openai import AsyncOpenAI, omit

    from eval.pilot_data import Pilot, PilotScorer, catalog
    from eval.routing_suite import (
        RUBRIC_VERSION,
        CombinedScorer,
        RoutingSuite,
        combined_catalog,
        read_jsonl,
        review_queue,
        scoped_candidate,
    )
    from src.config import get_settings
    from src.db import is_postgres, migrate
    from src.models.evaluation import (
        BaselineSnapshot,
        CandidateSnapshot,
        DatasetVersion,
        EvaluationCase,
        ExecutionSettings,
        Message,
        ModelBinding,
        Predicate,
        RubricDimension,
        RubricVersion,
        RunRequest,
    )
    from src.models.observability import ModelPrice as ObsModelPrice
    from src.models.routing import DIFFICULTIES, ModelCandidate, PolicySnapshot
    from src.services.active_gateway import ActiveRoutingSettings, _catalog_bindings
    from src.services.catalog import CatalogService, catalog_revision
    from src.services.evaluation_live import (
        IsolatedGatewayExecutor,
        classifier_model_identifier,
        parse_external_egress_apps,
        publish_benchmark_quality,
    )
    from src.services.evaluation_repository import InMemoryEvaluationRepository
    from src.services.evaluation_runner import EvaluationRunner
    from src.services.evaluation_scoring import RuleScorer
    from src.services.litellm_provider import GROQ_ENDPOINT, LiteLLMProvider, official_vendor
    from src.services.litellm_provider import ModelBinding as ProviderModelBinding
    from src.services.live_demo import GeminiDemoProvider, LiveDemoSettings, OpenAIDemoProvider
    from src.services.local_catalog import (
        GEMINI_PROVIDER_ID,
        OPENAI_BASE_URL,
        PROVIDER_ID,
        load_demo_catalog,
        openai_model_names,
    )
    from src.services.policy import PolicyService
    from src.services.postgres_applications import PostgresApplicationStore
    from src.services.postgres_observability import PostgresQualityStore, load_postgres_prices
    from src.services.postgres_policy_store import policy_transaction, read_active_snapshot, read_candidate_snapshot
    from src.services.prompt_classifier import (
        OpenAIPromptClassifier,
        classifier_reasoning_effort,
        load_classifier_prompt,
    )
    from src.services.provider_credentials import managed_reference, resolve_provider_key

    settings = get_settings()
    groq_classifier = args.classifier_provider == "groq"
    if groq_classifier and not settings.groq_api_key.strip():
        print("Set GROQ_API_KEY to run the Groq classifier arm", file=sys.stderr)
        return 2
    live_config = LiveDemoSettings()
    if args.pilot_domain and (live_config.enabled or not args.app_id):
        print("Pilot requires --app-id and LIVE_DEMO_ENABLED=false", file=sys.stderr)
        return 2
    pilot = Pilot(args.pilot_domain) if args.pilot_domain else None
    pilot_models = combined_catalog() if args.pilot_dataset == "combined" else catalog()
    if not is_postgres(settings.database_url):
        print("Live mode requires a PostgreSQL DATABASE_URL", file=sys.stderr)
        return 2
    migrate(settings.database_url)
    prices = list(load_postgres_prices(settings.database_url))
    credentials = {
        "openai": settings.openai_api_key.strip(),
        "gemini": settings.gemini_api_key.strip(),
        "groq": settings.groq_api_key.strip(),
    }
    classifier_model_id: str | None = None
    allowed_egress_apps: frozenset[str] = frozenset()
    benchmark_output_cap = 256

    if live_config.enabled:
        include_gemini = bool(credentials["gemini"])
        policy, _ = load_demo_catalog(settings.database_url, live_config, include_gemini=include_gemini)
        app_id = args.app_id or policy.app_id
        allowed_egress_apps = frozenset({live_config.app_id}) if live_config.egress_confirmed else frozenset()
        timeout = live_config.provider_timeout_ms(include_gemini) / 1000
        model_name_map = openai_model_names(policy, live_config)
        if live_config.classifier_model and credentials["openai"]:
            classifier_model_id = classifier_model_identifier(live_config.classifier_model)
            active_defaults = ActiveRoutingSettings()
            prices.append(
                ObsModelPrice(
                    model_id=classifier_model_id,
                    effective_from=datetime(2020, 1, 1, tzinfo=UTC),
                    input_usd_per_million=active_defaults.classifier_price_in,
                    output_usd_per_million=active_defaults.classifier_price_out,
                )
            )

        @asynccontextmanager
        async def runtime_factory():
            async with AsyncExitStack() as stack:
                openai_client = AsyncOpenAI(
                    api_key=settings.openai_api_key, base_url=OPENAI_BASE_URL, max_retries=0, timeout=timeout,
                )
                stack.push_async_callback(openai_client.close)
                providers = {PROVIDER_ID: OpenAIDemoProvider(live_config, openai_client, model_name_map)}
                if include_gemini:
                    gemini_client = AsyncClient(headers={"x-goog-api-key": credentials["gemini"]}, timeout=timeout)
                    stack.push_async_callback(gemini_client.aclose)
                    providers[GEMINI_PROVIDER_ID] = GeminiDemoProvider(live_config, gemini_client)
                classifier = None
                if live_config.classifier_model and credentials["openai"]:
                    reasoning = live_config.classifier_model.startswith(("gpt-5", "o"))
                    classifier = OpenAIPromptClassifier(
                        openai_client,
                        live_config.classifier_model,
                        max_output_tokens=512 if reasoning else 64,
                        reasoning_effort=(
                            classifier_reasoning_effort(live_config.classifier_model) if reasoning else None
                        ),
                    )
                yield providers, classifier

        request_timeout_ms = live_config.request_timeout_ms
        confidence_threshold = live_config.confidence_threshold
        classifier_timeout_ms = live_config.classifier_timeout_ms
    else:
        if not args.app_id:
            print("Live mode without LIVE_DEMO_ENABLED requires --app-id with an active F03 policy", file=sys.stderr)
            return 2
        app_id = args.app_id
        if pilot:
            registered = PostgresApplicationStore(settings.database_url).get_app(app_id)
            if registered is None or registered.name != pilot.app["name"] or registered.status != "active":
                print("The F02 application does not match the selected pilot domain", file=sys.stderr)
                return 2
        active_cfg = ActiveRoutingSettings()
        allowed_egress_apps = parse_external_egress_apps(active_cfg.external_egress_app_ids)
        allow_egress = app_id in allowed_egress_apps
        if pilot and not allow_egress:
            print("The F02 pilot application has no configured external egress", file=sys.stderr)
            return 2
        if args.pilot_dataset == "combined":
            record = scoped_candidate(read_candidate_snapshot(settings.database_url, args.policy_id, args.policy_version), app_id)
            if record is None:
                print("No matching saved F03 candidate for this exact application and version", file=sys.stderr)
                return 2
            with policy_transaction(settings.database_url) as store:
                service = PolicyService(store, CatalogService.for_store(store))
                validation = service.check_snapshot(record.snapshot)
            if not validation.valid:
                codes = ", ".join(sorted({issue.code for issue in validation.issues}))
                print(f"F03 candidate failed validation ({codes})", file=sys.stderr)
                return 2
        else:
            record = read_active_snapshot(settings.database_url, app_id)
        if record is None:
            print(f"No active F03 policy found for application {app_id}", file=sys.stderr)
            return 2
        if pilot and record.version != args.policy_version:
            print("The active F03 policy version does not match --policy-version", file=sys.stderr)
            return 2
        snapshot = record.snapshot
        pinned = {model.id: model for model in snapshot.models}
        request_timeout_ms = min(snapshot.constraints.max_latency_ms or active_cfg.request_timeout_ms, active_cfg.request_timeout_ms)
        attempt_ms = min(active_cfg.attempt_timeout_ms, max(1, request_timeout_ms * 2 // 5))
        candidates, bindings_map = [], {}
        for provider, model in _catalog_bindings(settings.database_url, list(pinned)):
            selected = pinned[model.id]
            vendor = official_vendor(provider.base_url, provider.secret_ref, selected.model_name)
            if vendor is None or not model.enabled or provider.status != "active":
                continue
            if (managed_reference(provider.secret_ref)
                    and selected.catalog_revision != catalog_revision(provider, model, prices=selected.prices)):
                continue
            key = resolve_provider_key(provider, settings)
            if not key:
                continue
            max_out = min(int(model.capabilities.get("max_output_tokens", active_cfg.default_output_tokens)), active_cfg.max_output_tokens)
            candidates.append(ModelCandidate(model.id, provider.id, True, attempt_ms, 1.0))
            bindings_map[model.id] = ProviderModelBinding(
                vendor=vendor,
                model_name=selected.model_name,
                api_key=key,
                max_output_tokens=max_out,
                timeout_seconds=attempt_ms / 1000,
                max_input_tokens=active_cfg.max_input_tokens,
            )
        if not candidates:
            print("No active catalog models with valid server-side credentials", file=sys.stderr)
            return 2
        if pilot:
            benchmark_output_cap = min(benchmark_output_cap, *(binding.max_output_tokens for binding in bindings_map.values()))
            bindings_map = {model_id: replace(binding, max_output_tokens=benchmark_output_cap)
                            for model_id, binding in bindings_map.items()}
        classifier_model = active_cfg.classifier_model
        classifier_key = credentials["openai"]
        classifier_base_url = OPENAI_BASE_URL
        classifier_max_output = active_cfg.classifier_max_output
        classifier_reasoning = classifier_reasoning_effort(classifier_model) if classifier_max_output == 512 else None
        price_in, price_out = active_cfg.classifier_price_in, active_cfg.classifier_price_out
        if groq_classifier:
            classifier_model = GROQ_CLASSIFIER_MODEL
            classifier_key = credentials["groq"]
            classifier_base_url = GROQ_ENDPOINT
            classifier_max_output = 64
            classifier_reasoning = "none"
            # Groq published list prices in USD per million tokens.
            price_in, price_out = Decimal("0.80"), Decimal("4.00")
        use_llm_classifier = args.router_mode != "rules" and bool(allow_egress and classifier_model and classifier_key)
        if args.router_mode == "llm" and not use_llm_classifier:
            print("The LLM arm requires a configured classifier, provider credential and app egress", file=sys.stderr)
            return 2
        if pilot and args.router_mode == "llm" and not groq_classifier and classifier_model != pilot_models["classifier"]:
            print("The active classifier does not match the pilot catalog", file=sys.stderr)
            return 2
        if use_llm_classifier:
            classifier_model_id = classifier_model_identifier(classifier_model)
            prices.append(
                ObsModelPrice(
                    model_id=classifier_model_id,
                    effective_from=datetime(2020, 1, 1, tzinfo=UTC),
                    input_usd_per_million=price_in,
                    output_usd_per_million=price_out,
                )
            )
        global_fallback = snapshot.global_fallback_models if snapshot.on_exhausted == "global_fallback" else ()
        task_routes = {
            (rule.task_type, rule.difficulty): tuple(
                mid for mid in (rule.primary_model, *rule.fallback_models, *global_fallback) if mid in bindings_map
            )
            for rule in snapshot.rules
        }
        defaults = {difficulty: task_routes.pop(("default", difficulty), ()) for difficulty in DIFFICULTIES}
        policy = PolicySnapshot(
            version=record.version,
            app_id=app_id,
            models=tuple(candidates),
            routes=defaults,
            task_routes=task_routes,
            uncertain_difficulty=snapshot.uncertain_difficulty,
            max_latency_ms=request_timeout_ms,
            max_cost_units=100.0,
            allow_external_egress=allow_egress,
            classifier_cost_units=0.0,
            use_rubric_on_classifier_failure=not use_llm_classifier,
            # Hồi quy phải fallback đúng như policy ứng viên sẽ chạy trên Gateway (F01-07).
            fallback_on=frozenset(snapshot.fallback_on),
        )
        adapter = LiteLLMProvider(bindings_map)
        provider_map = {c.provider_id: adapter for c in candidates}

        @asynccontextmanager
        async def runtime_factory():
            async with AsyncExitStack() as stack:
                classifier = None
                if use_llm_classifier:
                    classifier_client = AsyncOpenAI(
                        api_key=classifier_key,
                        base_url=classifier_base_url,
                        max_retries=0,
                        timeout=active_cfg.classifier_timeout_ms / 1000,
                        default_headers={"OpenAI-Organization": omit, "OpenAI-Project": omit} if groq_classifier else None,
                    )
                    stack.push_async_callback(classifier_client.close)
                    classifier = OpenAIPromptClassifier(
                        classifier_client,
                        classifier_model,
                        max_output_tokens=classifier_max_output,
                        reasoning_effort=classifier_reasoning,
                        prompt_version=args.classifier_prompt_version,
                    )
                yield provider_map, classifier

        confidence_threshold = active_cfg.confidence_threshold
        classifier_timeout_ms = active_cfg.classifier_timeout_ms

    model_ids = tuple(candidate.model_id for candidate in policy.models)
    baseline_id = args.baseline_model_id if args.baseline_model_id in model_ids else model_ids[-1]
    baseline_role = None
    if pilot:
        by_name = {binding.model_name: model_id for model_id, binding in bindings_map.items()}
        if not {pilot_models["fixed_cheap"], pilot_models["fixed_strong"]} <= by_name.keys():
            print("Both pilot baseline models must be bound in the isolated F03 policy", file=sys.stderr)
            return 2
        expected_ids = {by_name[name] for name in (pilot_models["fixed_cheap"], pilot_models["fixed_strong"])}
        baseline_id = by_name.get(args.baseline_model_id, args.baseline_model_id)
        if baseline_id not in expected_ids:
            print("Pilot baseline must match one of the two planned model IDs", file=sys.stderr)
            return 2
        baseline_role = "fixed-cheap" if baseline_id == by_name[pilot_models["fixed_cheap"]] else "fixed-strong"

    cases = (
        EvaluationCase(
            case_id="live_easy_conv",
            lineage_group="live_easy_01",
            application_id=app_id,
            messages=(Message(role="user", content="Convert 3 hours to minutes: 3. Reply with the number only."),),
            predicates=(Predicate(kind="contains", value="180"),),
            task_type="conversion",
            difficulty="easy",
        ),
        EvaluationCase(
            case_id="live_easy_math",
            lineage_group="live_easy_02",
            application_id=app_id,
            messages=(Message(role="user", content="Calculate 15 * 4: 60? Reply with the number only."),),
            predicates=(Predicate(kind="contains", value="60"),),
            task_type="conversion",
            difficulty="easy",
        ),
        EvaluationCase(
            case_id="live_med_extract",
            lineage_group="live_med_01",
            application_id=app_id,
            messages=(Message(role="user", content="Sort these names alphabetically and then count them: Lan, Minh, An. Include the count."),),
            predicates=(Predicate(kind="contains", value="an"), Predicate(kind="contains", value="3")),
            task_type="extraction",
            difficulty="medium",
        ),
        EvaluationCase(
            case_id="live_hard_compare",
            lineage_group="live_hard_01",
            application_id=app_id,
            messages=(Message(role="user", content="Compare PostgreSQL and Redis for transactional billing vs caching, evaluate trade-offs and recommend when to use each in 3 concise bullets."),),
            predicates=(Predicate(kind="contains", value="postgresql"), Predicate(kind="contains", value="redis")),
            task_type="reasoning",
            difficulty="hard",
        ),
    )
    now = datetime.now(UTC)
    dataset = DatasetVersion(
        dataset_id=args.dataset_id,
        version=args.dataset_version,
        kind="development",
        owner_id="live_eval_admin",
        source_ref="p135_live_benchmark_v1",
        license_ref="internal_synthetic",
        cases=cases,
        status="draft",
        created_at=now,
    )
    scorer = RuleScorer()
    scorer_version = "rule_fixture_v1"
    if args.pilot_dataset == "combined":
        dataset = DatasetVersion.model_validate(RoutingSuite().payload(args.pilot_domain, "dev", app_id, args.pilot_limit))
        reviews = tuple(read_jsonl(args.rubric_reviews)) if args.rubric_reviews else ()
        scorer = CombinedScorer(reviews)
        scorer_version = RUBRIC_VERSION
    elif pilot:
        dataset = DatasetVersion.model_validate(pilot.f05_payload("dev", app_id, args.pilot_limit))
        scorer = PilotScorer()
        scorer_version = "pilot_json_v1"
    rubric = RubricVersion(
        version=args.rubric_version,
        status="draft",
        scorer_type="rule",
        scorer_version=scorer_version,
        dimensions=(RubricDimension(name="accuracy", minimum=0.0, maximum=1.0, weight=Decimal(1), normalization="linear"),),
    )
    quality_store = PostgresQualityStore(settings.database_url)
    binding_pairs = {mid: quality_store.current_binding(mid) for mid in model_ids}
    bindings = tuple(
        ModelBinding(
            model_id=mid,
            revision=binding_pairs[mid][0],
            configuration_hash=binding_pairs[mid][1],
        )
        for mid in model_ids
    )
    candidate_bindings = bindings
    classifier_config = {}
    if classifier_model_id:
        version = args.classifier_prompt_version
        prompt_hash = sha256(load_classifier_prompt(version).encode()).hexdigest()
        candidate_bindings = (*bindings, ModelBinding(
            model_id=classifier_model_id, revision=f"classifier_{version}", configuration_hash=prompt_hash,
        ))
        classifier_config = {
            "classifier_prompt_version": version,
            "classifier_prompt_sha256": prompt_hash,
        }
    baseline = BaselineSnapshot(
        baseline_model_id=baseline_id,
        scope=(app_id,),
        model_revisions=tuple(b for b in bindings if b.model_id == baseline_id),
        effective_config={"strategy": "fixed_model", "model_id": baseline_id,
                          **({"pilot_role": baseline_role} if baseline_role else {})},
    )
    candidate = CandidateSnapshot(
        policy_id=args.policy_id,
        policy_version=policy.version,
        scope=(app_id,),
        model_revisions=candidate_bindings,
        effective_config={
            "strategy": "intelligent_router", "policy_version": policy.version,
            **classifier_config,
            **({"router_mode": args.router_mode, "classifier_model_id": classifier_model_id,
                "classifier_provider": args.classifier_provider if classifier_model_id else None,
                "confidence_threshold": confidence_threshold, "classifier_timeout_ms": classifier_timeout_ms} if pilot else {}),
            **({"f03_config_hash": record.snapshot.config_hash} if args.pilot_dataset == "combined" else {}),
        },
    )

    repo = InMemoryEvaluationRepository(clock=lambda: datetime.now(UTC))
    repo.put_dataset(dataset)
    repo.publish_dataset(dataset.dataset_id, dataset.version)
    repo.put_config("rubric", rubric.version, rubric)
    repo.approve_config("rubric", rubric.version)

    executor = IsolatedGatewayExecutor(
        policy,
        classifier_model_id=classifier_model_id,
        allowed_external_egress_apps=allowed_egress_apps,
        runtime_factory=runtime_factory,
        confidence_threshold=confidence_threshold,
        classifier_timeout_ms=classifier_timeout_ms,
        latency_source="gateway",
    )
    runner = EvaluationRunner(
        repo,
        executor,
        scorer,
        baseline=baseline,
        candidate=candidate,
        rubric=rubric,
        prices=tuple(prices),
        scope=(app_id,),
        clock=lambda: datetime.now(UTC),
        profile="live_v1",
        settings=ExecutionSettings(temperature=0, max_output_tokens=benchmark_output_cap, timeout_ms=request_timeout_ms),
        execution_mode="live",
    )
    run = runner.submit(
        RunRequest(
            kind="benchmark",
            dataset_id=dataset.dataset_id,
            dataset_version=dataset.version,
            baseline_model_id=baseline_id,
            policy_id=args.policy_id,
            policy_version=policy.version,
            rubric_version=rubric.version,
            execution_profile="live_v1",
            repetitions=args.repetitions,
        ),
        actor_id="live_eval_admin",
    )
    runner.work(run.run_id)
    completed = repo.run(run.run_id)
    if completed.status != "completed" or completed.report is None:
        print("Live benchmark failed", file=sys.stderr)
        return 2

    published = []
    if args.publish_quality:
        grant_id = quality_store.grant_report_share(completed.report.report_id, app_id, granted_by=run.actor_id)
        published = publish_benchmark_quality(
            quality_store, completed.report, repo.results(run.run_id), application_id=app_id, grant_id=grant_id,
        )

    output = args.output_dir / run.run_id
    output.mkdir(parents=True, exist_ok=False)
    (output / "report.json").write_text(completed.report.model_dump_json(indent=2), encoding="utf-8")
    rows = [row.model_dump(mode="json") for row in repo.results(run.run_id)]
    (output / "cases.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.pilot_dataset == "combined":
        queue = review_queue(dataset.cases, rows)
        (output / "rubric_review.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in queue), encoding="utf-8"
        )
    print(
        json.dumps(
            {
                "run_id": run.run_id,
                "mode": "live",
                "status": completed.status,
                "report_path": str(output / "report.json"),
                "published_quality": [item.model_dump(mode="json") for item in published],
                "results": completed.report.model_dump(mode="json")["results"],
            },
            ensure_ascii=True,
            indent=2,
        )
    )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="F05 paired routing benchmark")
    parser.add_argument("--mode", choices=["fixture", "live"], required=True)
    parser.add_argument("--kind", choices=["benchmark", "regression"], required=True)
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--dataset-version", required=True)
    parser.add_argument("--baseline-model-id", required=True)
    parser.add_argument("--policy-id", default="policy_001")
    parser.add_argument("--policy-version", required=True)
    parser.add_argument("--rubric-version", required=True)
    parser.add_argument("--criteria-version")
    parser.add_argument("--strict", action="store_true", help="Exit 1 unless the regression gate passes")
    parser.add_argument("--fixture-scenario", choices=["pass", "fail", "insufficient_data"], default="pass")
    parser.add_argument("--execution-profile", default="fixture_v1")
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--app-id", help="Application ID scope for live mode")
    parser.add_argument("--pilot-domain", choices=("it-helpdesk", "cskh"), help="Use the versioned text cases for this pilot app")
    parser.add_argument("--pilot-limit", type=int, help="Number of development text cases to run")
    parser.add_argument("--pilot-dataset", choices=("pilot", "combined"), default="pilot")
    parser.add_argument("--rubric-reviews", type=Path, help="Reviewed rubric verdicts for exact response/rubric hashes")
    parser.add_argument("--router-mode", choices=("auto", "rules", "llm"), default="auto")
    parser.add_argument("--classifier-provider", choices=("openai", "groq"), default="openai",
                        help="Use Groq Qwen for the combined live LLM arm")
    parser.add_argument("--classifier-prompt-version", choices=("v1", "v2", "v3"), default="v1",
                        help="Select the classifier prompt to test with Groq Qwen")
    parser.add_argument("--publish-quality", action="store_true", help="Publish per-model quality scores to F04 PostgreSQL")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.classifier_provider == "groq" and (
        args.mode != "live" or args.pilot_dataset != "combined" or args.router_mode != "llm"
    ):
        parser.error("--classifier-provider groq requires --mode live --pilot-dataset combined --router-mode llm")
    if args.classifier_prompt_version != "v1" and args.classifier_provider != "groq":
        parser.error(f"--classifier-prompt-version {args.classifier_prompt_version} requires --classifier-provider groq")
    if args.strict and args.kind != "regression":
        parser.error("--strict requires --kind regression")
    if args.pilot_domain and (args.mode != "live" or args.kind != "benchmark" or args.router_mode == "auto"
                              or args.publish_quality):
        parser.error("Pilot live runs require --kind benchmark and --router-mode rules|llm with quality publication disabled")
    if args.pilot_domain:
        from eval.pilot_data import Pilot
        from eval.routing_suite import RUBRIC_VERSION, VERSION

        pilot = Pilot(args.pilot_domain)
        version, rubric = (VERSION, RUBRIC_VERSION) if args.pilot_dataset == "combined" else (pilot.version, "pilot_json_v1")
        if (args.dataset_id, args.dataset_version, args.rubric_version) != (pilot.app_id, f"dev_{version}", rubric):
            parser.error("Dataset ID, dataset version and rubric version must match the selected pilot")
    if args.pilot_dataset == "combined" and (not args.pilot_domain or args.policy_id == "policy_001"):
        parser.error("The combined dataset requires --pilot-domain and the saved candidate --policy-id")
    if args.rubric_reviews and args.pilot_dataset != "combined":
        parser.error("--rubric-reviews requires the combined pilot dataset")
    max_cases = 131 if args.pilot_dataset == "combined" else 96
    if args.pilot_limit is not None and (not args.pilot_domain or not 1 <= args.pilot_limit <= max_cases):
        parser.error(f"--pilot-limit requires --pilot-domain and a value between 1 and {max_cases}")
    if not args.pilot_domain and args.router_mode != "auto":
        parser.error("--router-mode requires --pilot-domain")
    if args.mode == "live":
        return _run_live(args)
    # Import the offline dependency graph only after parsing, keeping --help side-effect free.
    from pydantic import ValidationError

    from src.models.evaluation import RunRequest
    from src.services.evaluation_repository import EvaluationValidationError
    from src.services.observability_access import NotFoundError
    from tests.fixtures.f05.runtime import build_runtime

    try:
        runtime = build_runtime(scenario=args.fixture_scenario)
        body = {
            key: value
            for key, value in vars(args).items()
            if key not in {"mode", "output_dir", "strict", "fixture_scenario", "app_id", "publish_quality",
                           "pilot_domain", "pilot_limit", "router_mode", "pilot_dataset", "rubric_reviews",
                           "classifier_provider", "classifier_prompt_version"}
        }
        run = runtime.runner.submit(RunRequest.model_validate(body), actor_id="fixture_admin")
        runtime.runner.work(run.run_id)
        completed = runtime.repository.run(run.run_id)
        if completed.status != "completed":
            print("Fixture benchmark failed", file=sys.stderr)
            return 2
        output = args.output_dir / run.run_id
        output.mkdir(parents=True, exist_ok=False)
        (output / "report.json").write_text(completed.report.model_dump_json(indent=2), encoding="utf-8")
        exclude = {"response"} if completed.dataset.kind == "held_out" else set()
        rows = [row.model_dump(mode="json", exclude=exclude) for row in runtime.repository.results(run.run_id)]
        (output / "cases.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"run_id": run.run_id, "status": completed.status, "report_path": str(output / "report.json"),
                          "results": completed.report.model_dump(mode="json")["results"],
                          "regression": completed.report.regression.model_dump(mode="json") if completed.report.regression else None},
                         ensure_ascii=True, indent=2))
        return int(args.strict and completed.report.regression.status != "pass")
    except (ValidationError, EvaluationValidationError, NotFoundError, OSError):
        print("Unable to run fixture benchmark or write artifacts", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

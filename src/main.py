import os
from contextlib import AsyncExitStack, asynccontextmanager
from importlib import import_module

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from httpx import AsyncClient
from openai import AsyncOpenAI
from psycopg import Error, OperationalError

from src.api.admin_guardrail import router as guardrail_router
from src.api.admin_policy import policy_error_handler
from src.api.admin_policy import router as policy_router
from src.api.errors import error_response, install_error_handlers
from src.api.evaluations import EvaluationSources
from src.api.evaluations import app_router as evaluation_app_router
from src.api.evaluations import router as evaluations_router
from src.api.f02_audit import router as f02_audit_router
from src.api.f02_routes import router as f02_router
from src.api.gateway import router as gateway_router
from src.api.internal_gateway import router as internal_gateway_router
from src.api.observability import ObservabilitySources
from src.api.observability import router as observability_router
from src.api.policy_optimization import router as policy_optimization_router
from src.api.routing_experiments import router as routing_experiments_router
from src.api.security import (
    CORS_ALLOW_HEADERS,
    CORS_ALLOW_METHODS,
    CORS_EXPOSE_HEADERS,
    SecurityHeadersMiddleware,
    parse_cors_origins,
    validate_cors_origins,
)
from src.api.trace_simulation import admin_router as trace_simulation_admin_router
from src.api.trace_simulation import router as trace_simulation_router
from src.config import get_settings, log_gateway_public_base_url_status
from src.db import close_pool, is_postgres, migrate, open_pool, open_postgres
from src.services.active_gateway import (
    ActivePolicyGateway,
    ActiveRoutingSettings,
    classifier_reasoning_effort,
    resolve_classifier_api_key,
)
from src.services.applications import bootstrap_env_users
from src.services.evaluation_datasets import DatasetService
from src.services.evaluation_runner import EvaluationRunner
from src.services.evaluation_scoring import RuleScorer
from src.services.internal_auth import TokenSigner, require_production_keys
from src.services.langfuse_telemetry import LangfuseTelemetryExporter
from src.services.live_demo import (
    FaultInjectingProvider,
    GeminiDemoProvider,
    LiveDemoSettings,
    OpenAIDemoProvider,
    validate_demo,
)
from src.services.live_evaluation import LiveEvaluationResolver
from src.services.live_gateway import LocalDemoGateway
from src.services.local_catalog import (
    GEMINI_PROVIDER_ID,
    OPENAI_BASE_URL,
    PROVIDER_ID,
    load_demo_catalog,
    openai_model_names,
)
from src.services.metrics_cache import MetricsCache
from src.services.policy_store import PolicyError
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_evaluation_repository import PostgresEvaluationRepository
from src.services.postgres_observability import (
    PostgresAlertMonitor,
    PostgresQualityStore,
    PostgresTraceStore,
    PostgresVersionedPricing,
)
from src.services.prompt_classifier import OpenAIPromptClassifier
from src.services.rate_limit import create_rate_limiter
from src.services.response_cache import RedisCacheStore, make_redis_response_cache
from src.services.runtime_drift import report_startup_drift
from src.services.smart_routing import DynamicModelRegistry, IrtRouter, IrtRouterClient
from src.services.smart_routing.irt_router import IrtRouterError
from src.services.trace_pipeline import TracePipeline


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Bật pool PostgreSQL trước khi dựng các dịch vụ và đóng sau khi chúng dừng."""
    settings = get_settings()
    pooled = is_postgres(settings.database_url) and settings.database_pool_max_size > 0
    if pooled:
        await run_in_threadpool(
            open_pool, settings.database_url,
            min_size=settings.database_pool_min_size, max_size=settings.database_pool_max_size,
            timeout=settings.database_pool_timeout_seconds,
        )
    try:
        async with _services(app):
            yield
    finally:
        if pooled:
            await run_in_threadpool(close_pool, settings.database_url)


@asynccontextmanager
async def _services(app: FastAPI):
    settings = get_settings()
    postgres = is_postgres(settings.database_url)
    if not postgres and not settings.database_url.startswith("sqlite:///"):
        raise RuntimeError("G1 persistence expects a PostgreSQL DATABASE_URL")
    if settings.app_env == "production":
        if not postgres:
            raise RuntimeError("Production requires a PostgreSQL DATABASE_URL")
        if len(settings.auth_secret) < 32 or settings.auth_secret == "change-me-to-a-long-random-string":
            raise RuntimeError("Production requires a private AUTH_SECRET of at least 32 characters")
        require_production_keys(settings)
        validate_cors_origins(parse_cors_origins(settings.cors_origins), settings.app_env)
    log_gateway_public_base_url_status(settings)
    installed_observability = False
    live_config = LiveDemoSettings()
    if live_config.enabled:
        validate_demo(settings, live_config)
    if postgres:
        try:
            await run_in_threadpool(migrate, settings.database_url)
        except Error:
            raise RuntimeError("Could not initialize the G1 PostgreSQL schema") from None
        applications = PostgresApplicationStore(settings.database_url)
        await run_in_threadpool(bootstrap_env_users, applications, settings)
        app.state.application_store = applications
        pg_traces = PostgresTraceStore(settings.database_url)
        pg_pricing = PostgresVersionedPricing(settings.database_url, use_recorded_cost=True)
        pg_alerts = PostgresAlertMonitor(settings.database_url, pg_traces, pg_pricing)
        pg_quality = PostgresQualityStore(settings.database_url)
        if getattr(app.state, "observability_sources", None) is None:
            app.state.observability_sources = ObservabilitySources(
                pg_traces,
                pg_pricing,
                pg_traces.application_exists,
                quality=pg_quality.list_active,
                alerts=pg_alerts,
                provider_lookup=pg_traces.providers_for_models,
                retired_applications=pg_traces.retired_applications,
                metrics_cache=MetricsCache(settings) if settings.redis_url and settings.observability_metrics_cache_ttl_s else None,
            )
            installed_observability = True
    async with AsyncExitStack() as resources:
        if postgres:
            if installed_observability and app.state.observability_sources.metrics_cache:
                resources.callback(app.state.observability_sources.metrics_cache.db.close)
            resources.callback(delattr, app.state, "application_store")
        telemetry = LangfuseTelemetryExporter.from_settings()
        resources.callback(telemetry.close)

        async def close_login_guard() -> None:
            guard = getattr(app.state, "login_guard", None)
            if guard is not None:
                del app.state.login_guard
                await guard.aclose()

        resources.push_async_callback(close_login_guard)
        if getattr(app.state, "gateway_rate_limiter", None) is None:
            rate_limiter = create_rate_limiter(
                settings.gateway_rate_limit_per_minute, settings.redis_url, environment=settings.app_env,
            )
            app.state.gateway_rate_limiter = rate_limiter

            async def close_rate_limiter() -> None:
                if getattr(app.state, "gateway_rate_limiter", None) is rate_limiter:
                    del app.state.gateway_rate_limiter
                await rate_limiter.aclose()

            resources.push_async_callback(close_rate_limiter)
        try:
            if live_config.enabled:
                gemini_key = settings.gemini_api_key.strip()
                include_gemini = bool(gemini_key)
                policy, pricing = await run_in_threadpool(
                    load_demo_catalog, settings.database_url, live_config, include_gemini=include_gemini,
                )
                timeout = live_config.provider_timeout_ms(include_gemini) / 1000
                openai_client = AsyncOpenAI(
                    api_key=settings.openai_api_key, base_url=OPENAI_BASE_URL,
                    max_retries=0, timeout=timeout,
                )
                resources.push_async_callback(openai_client.close)
                providers: dict = {
                    PROVIDER_ID: OpenAIDemoProvider(live_config, openai_client, openai_model_names(policy, live_config))
                }
                if include_gemini:
                    gemini_client = AsyncClient(headers={"x-goog-api-key": gemini_key}, timeout=timeout)
                    resources.push_async_callback(gemini_client.aclose)
                    providers[GEMINI_PROVIDER_ID] = GeminiDemoProvider(live_config, gemini_client)
                if live_config.fault_injection:
                    providers = {pid: FaultInjectingProvider(p, live_config.fault_delay_ms) for pid, p in providers.items()}
                classifier = None
                if live_config.classifier_model:
                    classifier_client = AsyncOpenAI(
                        api_key=settings.openai_api_key, base_url=OPENAI_BASE_URL,
                        max_retries=0, timeout=live_config.classifier_timeout_ms / 1000,
                    )
                    resources.push_async_callback(classifier_client.close)
                    effort = classifier_reasoning_effort(live_config.classifier_model)
                    classifier = OpenAIPromptClassifier(
                        classifier_client, live_config.classifier_model,
                        max_output_tokens=64 if live_config.classifier_model.startswith("gpt-5.4") else (512 if effort else 64),
                        reasoning_effort=effort,
                    )
                app.state.gateway = LocalDemoGateway(
                    live_config, {policy.app_id: policy}, providers, pg_traces, pricing,
                    classifier=classifier,
                    confidence_threshold=live_config.confidence_threshold,
                    classifier_timeout_ms=live_config.classifier_timeout_ms,
                    telemetry=telemetry,
                )
                resources.callback(delattr, app.state, "gateway")
                app.state.observability_sources = ObservabilitySources(
                    pg_traces,
                    pg_pricing,
                    pg_traces.application_exists,
                    quality=pg_quality.list_active,
                    alerts=pg_alerts,
                    provider_lookup=pg_traces.providers_for_models,
                    retired_applications=pg_traces.retired_applications,
                )
                installed_observability = True
            elif postgres and getattr(app.state, "gateway", None) is None:
                active_config = ActiveRoutingSettings()
                if active_config.external_egress_app_ids.strip():
                    await run_in_threadpool(import_module, "litellm")
                classifier = None
                classifier_key = (
                    await run_in_threadpool(resolve_classifier_api_key, settings, active_config)
                    if active_config.external_egress_app_ids.strip() and active_config.classifier_model
                    else ""
                )
                if classifier_key:
                    classifier_client = AsyncOpenAI(
                        api_key=classifier_key, base_url=OPENAI_BASE_URL, max_retries=0,
                        timeout=active_config.classifier_timeout_ms / 1000,
                    )
                    resources.push_async_callback(classifier_client.close)
                    classifier = OpenAIPromptClassifier(
                        classifier_client, active_config.classifier_model,
                        max_output_tokens=active_config.classifier_max_output,
                        reasoning_effort=classifier_reasoning_effort(active_config.classifier_model),
                        prompt_version=active_config.classifier_prompt_version,
                        detect_injection=active_config.classifier_detect_injection,
                    )
                cache = None
                if active_config.response_cache_key and active_config.response_cache_redis_url:
                    cache = make_redis_response_cache(
                        active_config.response_cache_redis_url.get_secret_value(),
                        active_config.response_cache_key.get_secret_value(),
                        active_config.response_cache_timeout_ms, settings.app_env,
                    )
                    if cache is not None and isinstance(cache.store, RedisCacheStore):
                        resources.push_async_callback(cache.store.close)
                # Router IRT v3: bộ chọn model cho request model="auto" (thay Jev).
                irt_client = IrtRouterClient(
                    settings.router_url, timeout_s=settings.router_timeout_ms / 1000, mode=settings.router_mode,
                    catalog_ttl_s=settings.router_catalog_ttl_s, signer=TokenSigner.from_settings(settings),
                )
                resources.push_async_callback(irt_client.aclose)
                app.state.irt_router_client = irt_client
                smart_router = IrtRouter(
                    DynamicModelRegistry.for_postgres(settings.database_url), irt_client,
                    default_model=settings.router_default_model,
                )
                active_gateway = ActivePolicyGateway(
                    settings, active_config, pg_traces, classifier=classifier, telemetry=telemetry,
                    response_cache=cache, smart_router=smart_router,
                )
                if active_gateway.policy_cache:
                    applications.policy_cache = active_gateway.policy_cache
                    resources.callback(active_gateway.policy_cache.close)
                if settings.trace_async_enabled:
                    pipeline = TracePipeline(pg_traces, settings, telemetry)
                    active_gateway.trace_pipeline = pipeline
                    pipeline.worker.start()
                    resources.push_async_callback(pipeline.close)
                app.state.gateway = active_gateway
                if settings.f03_runtime_drift_mode == "warn":
                    await run_in_threadpool(
                        report_startup_drift, settings.database_url, active_gateway.routing_fingerprint,
                    )

                def remove_active_gateway() -> None:
                    if getattr(app.state, "gateway", None) is active_gateway:
                        del app.state.gateway
                    if getattr(app.state, "irt_router_client", None) is irt_client:
                        del app.state.irt_router_client

                resources.callback(remove_active_gateway)
                if getattr(app.state, "evaluation_sources", None) is None:
                    eval_repo = PostgresEvaluationRepository(settings.database_url)
                    live_resolver = LiveEvaluationResolver(
                        settings, active_config, classifier_available=classifier is not None,
                    )
                    eval_runner = EvaluationRunner.for_live(eval_repo, live_resolver, RuleScorer())
                    eval_sources = EvaluationSources(
                        datasets=DatasetService(eval_repo),
                        runner=eval_runner,
                        auto_work=True,
                    )
                    app.state.evaluation_sources = eval_sources

                    def remove_evaluation_sources() -> None:
                        if getattr(app.state, "evaluation_sources", None) is eval_sources:
                            del app.state.evaluation_sources

                    resources.callback(remove_evaluation_sources)
            print(f"Starting {settings.app_name} in {settings.app_env} mode")
            yield
        finally:
            if installed_observability:
                del app.state.observability_sources
            print("Shutting down...")


settings = get_settings()
app = FastAPI(
    title=f"{settings.app_name} API",
    description="AI Gateway định tuyến đa mô hình và quản lý ứng dụng, policy, trace.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(SecurityHeadersMiddleware)
# Dashboard gửi access token qua header Authorization, không dùng cookie, nên không bật credentials.
app.add_middleware(
    CORSMiddleware,
    allow_origins=parse_cors_origins(settings.cors_origins),
    allow_credentials=False,
    allow_methods=CORS_ALLOW_METHODS,
    allow_headers=CORS_ALLOW_HEADERS,
    expose_headers=CORS_EXPOSE_HEADERS,
)

install_error_handlers(app)
app.include_router(f02_router, prefix="/api/v1")
app.include_router(f02_audit_router, prefix="/api/v1")
app.include_router(policy_router, prefix="/api/v1")
app.include_router(guardrail_router, prefix="/api/v1")
app.include_router(policy_optimization_router, prefix="/api/v1")
app.include_router(routing_experiments_router, prefix="/api/v1")
app.add_exception_handler(PolicyError, policy_error_handler)
app.include_router(observability_router, prefix="/api/v1")
app.include_router(trace_simulation_router, prefix="/api/v1")
app.include_router(trace_simulation_admin_router, prefix="/api/v1")
app.include_router(evaluations_router, prefix="/api/v1")
app.include_router(evaluation_app_router, prefix="/api/v1")
app.include_router(gateway_router)
app.include_router(internal_gateway_router)


@app.exception_handler(OperationalError)
async def database_unavailable(_request: Request, _error: OperationalError):
    return error_response(503, "SERVICE_UNAVAILABLE", "The database is unavailable")


def _resolve_commit_sha() -> str | None:
    sha = (os.getenv("APP_COMMIT_SHA") or os.getenv("GIT_SHA") or "").strip()
    return sha or None


@app.get("/health")
async def health(request: Request):
    payload: dict[str, object] = {
        "status": "ok",
        "env": settings.app_env,
        "router_configured": getattr(request.app.state, "irt_router_client", None) is not None,
    }
    commit_sha = _resolve_commit_sha()
    if commit_sha:
        payload["commit_sha"] = commit_sha
    return payload


@app.get("/health/router")
async def health_router(request: Request):
    irt_client = getattr(request.app.state, "irt_router_client", None)
    if irt_client is None:
        return JSONResponse(status_code=503, content={"status": "unconfigured"})
    try:
        info = await irt_client.health()
    except IrtRouterError as exc:
        reason = exc.args[0] if exc.args else type(exc).__name__
        return JSONResponse(status_code=503, content={"status": "unavailable", "reason": reason})
    return {
        "status": "ok",
        "models_count": len(info.get("order_cheap_to_expensive") or []),
        "disabled_models": info.get("disabled_models") or [],
    }


def _database_ready() -> bool:
    database_url = get_settings().database_url
    if not is_postgres(database_url):
        return True
    try:
        with open_postgres(database_url) as conn:
            conn.execute("SELECT 1")
    except Error:
        return False
    return True


@app.get("/ready")
async def ready():
    """Bản backend này có phục vụ được request không. Load balancer dùng để bỏ qua bản mất PostgreSQL."""
    if await run_in_threadpool(_database_ready):
        return {"status": "ready"}
    return error_response(503, "SERVICE_UNAVAILABLE", "The database is unavailable")

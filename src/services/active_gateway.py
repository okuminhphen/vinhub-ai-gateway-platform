"""Resolve the approved F03 policy once and bind dispatch to that snapshot."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from functools import cache
from hashlib import sha256
from time import monotonic
from typing import Annotated, Literal, cast, get_args

from psycopg import Error as DatabaseError
from pydantic import AwareDatetime, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.config import Settings
from src.db import is_postgres, open_postgres
from src.models.f02 import CallerContext, ChatMessage, CompletionOptions
from src.models.guardrail import GuardrailPolicySnapshot
from src.models.internal_gateway import (
    GatewayConfig,
    GatewayLimits,
    GatewayModel,
    GatewayPrice,
    GatewayResponseCache,
    GatewaySafetyRules,
    GatewayVendor,
)
from src.models.observability import ModelPrice as TracePrice
from src.models.policy import Model, ModelSnapshot, PolicyConstraints, PolicyVersion, Provider
from src.models.policy import PolicySnapshot as F03PolicySnapshot
from src.models.routing import DIFFICULTIES, ModelCandidate, PolicySnapshot
from src.models.routing_experiments import ExperimentManifest
from src.services.catalog import catalog_revision, catalog_revision_matches
from src.services.gateway import Gateway, RequestRouting
from src.services.guardrail_engine import evaluate_app_input
from src.services.langfuse_telemetry import TelemetryExporter
from src.services.litellm_provider import (
    OPENAI_LUNA_MODEL,
    LiteLLMProvider,
    ModelBinding,
    Vendor,
    input_token_bound,
    message_bytes,
    official_vendor,
    options_bytes,
)
from src.services.observability import TraceStore, VersionedPricing, classifier_model_identifier
from src.services.playground import RoutingError
from src.services.policy_cache import Approved, PolicyCache
from src.services.policy_store import PolicyError
from src.services.postgres_policy_store import (
    read_active_guardrail_snapshots,
    read_active_snapshot,
    read_candidate_in_transaction,
    read_playground_preview,
)
from src.services.postgres_routing_experiments import active_experiment, assign, reserve, stop
from src.services.prompt_classifier import ClassifierPromptVersion, PromptClassifier, load_classifier_prompt
from src.services.prompt_routing import ProviderCircuitBreaker, RequestPII, mask_message, mask_options
from src.services.provider_credentials import resolve_provider_key
from src.services.response_cache import MAX_ENTRIES_PER_APP, MAX_ENTRY_BYTES, RULES_VERSION, ResponseCache
from src.services.safety_rules import gateway_rules_fingerprint, safety_rules_fingerprint
from src.services.smart_routing.irt_router import IrtRouter
from src.services.smart_routing.metadata_resolver import ModelMetadataResolver
from src.services.smart_routing.router import SmartRouter

_PRICE_SCALE = Decimal(1_000_000)
# Integer nanodollars keep budget comparisons exact, with reservations rounded upward.
_COST_SCALE = Decimal(1_000_000_000)
Price = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
logger = logging.getLogger(__name__)
# Workers can start trials independently. Recheck a negative lookup after at most one second.
_EXPERIMENT_MISS_TTL_SECONDS = 1.0


def classifier_reasoning_effort(model: str) -> str | None:
    """Return provider reasoning_effort matching the classifier model family."""
    if model == OPENAI_LUNA_MODEL or model.startswith("gpt-5.4"):
        return "none"
    if model.startswith(("gpt-5", "o")):
        return "minimal"
    return None


@cache
def _classifier_input_overhead(version: ClassifierPromptVersion) -> int:
    # Reserve the classifier template, delimiters and response schema.
    return len(load_classifier_prompt(version).encode("utf-8")) + 512


class ActiveRoutingSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="F01_", env_file=".env", env_file_encoding="utf-8", extra="ignore")

    response_cache_key: SecretStr | None = None
    response_cache_redis_url: SecretStr | None = None
    response_cache_timeout_ms: int = Field(default=50, ge=5, le=500)
    circuit_failures: int = Field(default=5, ge=1)
    circuit_open_seconds: int = Field(default=30, ge=1)
    external_egress_app_ids: str = ""
    fault_injection_app_ids: str = ""
    response_pii_filter: Literal["off", "mask", "block"] = "mask"
    response_pii_filter_overrides: str = ""
    playground_preview_version: str = ""
    playground_preview_until: AwareDatetime | None = None
    max_input_tokens: int = Field(default=32768, ge=128, le=131072)
    default_output_tokens: int = Field(default=256, ge=1, le=2048)
    max_output_tokens: int = Field(default=2048, ge=1, le=8192)
    # Router IRT chọn model suy luận (gpt-6.2-sol, gemini-4-*) cho câu khó; chúng thường cần hơn 10 giây.
    attempt_timeout_ms: int = Field(default=25000, ge=1, le=60000)
    request_timeout_ms: int = Field(default=60000, ge=1, le=120000)
    max_cost_usd: Decimal = Field(default=Decimal("0.10"), gt=0, le=10, allow_inf_nan=False)
    classifier_model: str = "gpt-4o-mini"
    classifier_provider_id: str = ""
    classifier_prompt_version: ClassifierPromptVersion = "v1"
    classifier_detect_injection: bool = False
    generator_reasoning_effort: str | None = None
    classifier_timeout_ms: int = Field(default=4000, gt=0, le=5000)
    confidence_threshold: float = Field(default=0.6, ge=0, le=1)
    classifier_price_in: Price = Decimal("0.15")
    classifier_price_out: Price = Decimal("0.60")

    @field_validator("response_pii_filter_overrides")
    @classmethod
    def check_pii_overrides(cls, value: str) -> str:
        parsed = {}
        for override in value.split(",") if value.strip() else ():
            app_id, _, mode = (part.strip() for part in override.partition(":"))
            if not app_id or mode not in {"off", "mask", "block"} or app_id in parsed:
                raise ValueError("Use comma-separated application_id:off|mask|block with unique application IDs")
            parsed[app_id] = mode
        return ",".join(f"{app_id}:{mode}" for app_id, mode in sorted(parsed.items()))

    def pii_mode_for(self, app_id: str) -> Literal["off", "mask", "block"]:
        overrides = dict(item.split(":", 1) for item in self.response_pii_filter_overrides.split(",") if item)
        return cast(Literal["off", "mask", "block"], overrides.get(app_id, self.response_pii_filter))

    @model_validator(mode="after")
    def require_prices_for_alternate_classifier(self):
        required = {"classifier_price_in", "classifier_price_out"}
        if self.classifier_model not in ("", "gpt-4o-mini") and not required <= self.model_fields_set:
            raise ValueError("Configure both classifier prices when changing its model")
        return self

    @property
    def classifier_max_output(self) -> int:
        if self.classifier_model.startswith("gpt-5.4"):
            return 64
        return 512 if self.classifier_model.startswith(("gpt-5", "o")) else 64

    @property
    def classifier_reservation(self) -> int:
        return self.classifier_reservation_for(self.max_input_tokens)

    def classifier_reservation_for(self, input_bound: int) -> int:
        classifier_input = input_bound + _classifier_input_overhead(self.classifier_prompt_version)
        maximum = classifier_input * self.classifier_price_in + self.classifier_max_output * self.classifier_price_out
        return _reserve(maximum / _PRICE_SCALE)

    def fingerprint(self, *, classifier_available: bool, environment: str) -> str:
        exclude = {
            "playground_preview_version", "playground_preview_until",
            "response_cache_key", "response_cache_redis_url", "response_cache_timeout_ms",
        }
        if not self.fault_injection_app_ids.strip():
            exclude.add("fault_injection_app_ids")
        if self.response_pii_filter == "mask":
            exclude.add("response_pii_filter")
        if not self.response_pii_filter_overrides:
            exclude.add("response_pii_filter_overrides")
        if not self.classifier_provider_id:
            exclude.add("classifier_provider_id")
        if not self.classifier_detect_injection:
            exclude.add("classifier_detect_injection")
        if self.generator_reasoning_effort is None:
            exclude.add("generator_reasoning_effort")
        payload = {
            "f01": self.model_dump(mode="json", exclude=exclude),
            "environment": environment,
            "classifier_available": classifier_available,
            "classifier_prompt": load_classifier_prompt(self.classifier_prompt_version) if classifier_available else None,
            "safety_rules": safety_rules_fingerprint(),
        }
        if self.response_cache_key and self.response_cache_redis_url:
            payload["response_cache"] = {
                "rules_version": RULES_VERSION,
                "timeout_ms": self.response_cache_timeout_ms,
                "max_entry_bytes": MAX_ENTRY_BYTES,
                "max_entries_per_app": MAX_ENTRIES_PER_APP,
            }
        return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def resolve_classifier_api_key(settings: Settings, config: ActiveRoutingSettings) -> str:
    """Resolve the classifier OpenAI key from settings or the pinned catalog provider."""
    if not config.classifier_provider_id:
        return settings.openai_api_key.strip()
    with open_postgres(settings.database_url) as connection:
        row = connection.execute(
            "SELECT * FROM providers WHERE id = %s",
            (config.classifier_provider_id,),
        ).fetchone()
    if row is None:
        return ""
    provider = Provider.model_validate(row)
    if provider.status != "active" or official_vendor(provider.base_url, provider.secret_ref, "gpt-4o-mini") != "openai":
        return ""
    return resolve_provider_key(provider, settings)


def _reserve(usd: Decimal) -> int:
    return int((usd * _COST_SCALE).to_integral_value(rounding=ROUND_CEILING))


def _catalog_bindings(url: str, model_ids: list[str], *, conn=None) -> list[tuple[Provider, Model]]:
    """Read the current model and provider metadata with a single statement."""
    with (nullcontext(conn) if conn is not None else open_postgres(url)) as connection:
        models = connection.execute("""
            SELECT models.*, to_jsonb(providers) AS provider FROM models
            JOIN providers ON providers.id = models.provider_id
            WHERE models.id = ANY(%s)
        """, (model_ids,)).fetchall()
    return [
        (Provider.model_validate(row["provider"]), Model.model_validate({**row, "prices": []}))
        for row in models
    ]


def _trace_prices(model: ModelSnapshot):
    for index, price in enumerate(model.prices):
        if price.price_in is None or price.price_out is None:
            continue
        yield TracePrice(
            id=price.id, model_id=model.id, effective_from=price.effective_from,
            effective_to=model.prices[index + 1].effective_from if index + 1 < len(model.prices) else None,
            input_usd_per_million=price.price_in, output_usd_per_million=price.price_out,
        )


def _callable_model(
    snapshot: F03PolicySnapshot, pinned: Mapping[str, ModelSnapshot], provider: Provider, model: Model, at: datetime,
) -> tuple[ModelSnapshot, Vendor] | None:
    """Giá và hãng của model nếu policy và catalog cho phép gọi. Chưa xét key, độ dài và ngân sách của request."""
    selected = pinned.get(model.id)
    if snapshot.smart_routing is not None:
        # Dynamic Jev policies resolve eligible models from the live catalog so metadata refreshes
        # (display_name/description) never drop models due to stale pinned catalog_revision.
        active_price = next(
            (p for p in reversed(model.prices) if p.effective_from <= at),
            model.prices[-1] if model.prices else None,
        )
        selected = ModelSnapshot(
            id=model.id,
            provider_id=model.provider_id,
            provider_kind=provider.kind,
            model_name=model.model_name,
            price_in=active_price.price_in if active_price else None,
            price_out=active_price.price_out if active_price else None,
            context_limit=model.context_limit,
            catalog_revision=catalog_revision(provider, model),
            prices=tuple(
                {"id": p.id, "price_in": p.price_in, "price_out": p.price_out, "effective_from": p.effective_from}
                for p in model.prices
            ),
        )
    if selected is None:
        return None
    vendor = official_vendor(provider.base_url, provider.secret_ref, selected.model_name)
    if (selected.provider_kind != "external" or selected.provider_id != provider.id
            or provider.status != "active" or not model.enabled
            or not model.supports_chat or vendor is None
            or not catalog_revision_matches(selected.catalog_revision, provider, model, prices=selected.prices)):
        return None
    return selected, vendor


def _output_token_limit(model: Model, settings: ActiveRoutingSettings) -> int | None:
    configured = model.capabilities.get("max_output_tokens", settings.default_output_tokens)
    if type(configured) is not int or configured <= 0:
        return None
    return min(configured, settings.max_output_tokens)


def _token_plan(
    model: Model, pinned: ModelSnapshot, settings: ActiveRoutingSettings,
    input_bound: int, cost_limit: Decimal, at: datetime, deadline: datetime, *, max_output_tokens: int | None = None,
) -> tuple[int, int] | None:
    current = pinned.price_at(at)
    if current is None:
        return None
    prices = [current, *(price for price in pinned.prices if at < price.effective_from <= deadline)]
    if any(price.price_in is None or price.price_out is None for price in prices):
        return None

    max_output = _output_token_limit(model, settings)
    if max_output is None:
        return None
    if max_output_tokens is not None:
        max_output = min(max_output, max_output_tokens)
    if model.context_limit is not None:
        max_output = min(max_output, model.context_limit - input_bound)

    input_cost = max(price.price_in for price in prices) * input_bound
    output_rate = max(price.price_out for price in prices)
    remaining = cost_limit * _PRICE_SCALE - input_cost
    if remaining < 0:
        return None
    if output_rate:
        max_output = min(max_output, int(remaining // output_rate))
    if max_output <= 0:
        return None
    return max_output, _reserve((input_cost + max_output * output_rate) / _PRICE_SCALE)


class ActivePolicyGateway(Gateway):
    def __init__(
        self, settings: Settings, config: ActiveRoutingSettings, traces: TraceStore,
        *, classifier: PromptClassifier | None = None, telemetry: TelemetryExporter | None = None,
        response_cache: ResponseCache | None = None,
        smart_router: IrtRouter | SmartRouter | None = None,
    ):
        super().__init__(
            {}, {}, traces, VersionedPricing((), use_recorded_cost=True), classifier=classifier,
            confidence_threshold=config.confidence_threshold, classifier_timeout_ms=config.classifier_timeout_ms,
            telemetry=telemetry, response_cache=response_cache,
            classifier_model_id=classifier_model_identifier(config.classifier_model) if classifier else None,
            smart_router=smart_router,
        )
        self.circuit_breaker = ProviderCircuitBreaker(
            lambda: self.clock.now_ms(), failures=config.circuit_failures, open_seconds=config.circuit_open_seconds,
        )
        self.fault_injection_app_ids = frozenset(
            app_id.strip() for app_id in config.fault_injection_app_ids.split(",") if app_id.strip()
        )
        self._database_url = settings.database_url
        self._config = config
        self._settings = settings
        self.policy_cache = PolicyCache(settings) if settings.policy_cache_ttl_s else None
        self._experiment_misses: dict[str, float] = {}
        self._experiment_gates: dict[str, tuple[tuple, datetime]] = {}
        self._live_experiment_apps = frozenset(
            item.strip() for item in settings.f05_routing_experiment_live_apps.split(",") if item.strip()
        )
        self._egress_apps = {value.strip() for value in config.external_egress_app_ids.split(",") if value.strip()}
        self.routing_fingerprint = config.fingerprint(
            classifier_available=classifier is not None, environment=settings.app_env,
        )

    async def _resolve(
        self, caller: CallerContext, messages: list[ChatMessage], at: datetime, *, max_output_tokens: int | None = None,
        options: CompletionOptions | None = None,
    ) -> RequestRouting:
        return await asyncio.to_thread(
            self._bind_request, caller.application_id, messages, at,
            local_playground=caller.source == "dashboard" and caller.local_playground,
            max_output_tokens=max_output_tokens, options=options,
        )

    def _read_snapshot(self, app_id: str):
        return read_active_snapshot(self._database_url, app_id)

    def _read_catalog(self, model_ids: list[str]) -> list[tuple[Provider, Model]]:
        return _catalog_bindings(self._database_url, model_ids)

    def _smart_catalog(self, connection=None):
        with (nullcontext(connection) if connection is not None else open_postgres(self._database_url)) as conn:
            rows = conn.execute("""
                SELECT models.*, to_jsonb(providers) AS provider,
                    COALESCE(
                        (SELECT jsonb_agg(to_jsonb(mp) ORDER BY mp.effective_from, mp.id)
                         FROM model_prices mp WHERE mp.model_id = models.id),
                        '[]'::jsonb
                    ) AS prices_json
                FROM models
                JOIN providers ON providers.id = models.provider_id
                WHERE models.enabled = true AND providers.status = 'active'
            """).fetchall()
        return [
            (
                Provider.model_validate(r["provider"]),
                Model.model_validate({**r, "prices": r["prices_json"]}),
            )
            for r in rows
        ]

    def _approved(self, app_id):
        url = self._database_url
        with open_postgres(url) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            record = read_active_snapshot(url, app_id, connection=conn)
            if not record:
                return None
            guards = tuple(v.snapshot for v in read_active_guardrail_snapshots(url, app_id, connection=conn))
            snapshot = record.snapshot
            catalog = (self._smart_catalog(conn) if snapshot.smart_routing is not None
                       else _catalog_bindings(url, [m.id for m in snapshot.models], conn=conn))
            egress = app_id in self._egress_apps or conn.execute(
                "SELECT allow_external_egress FROM applications WHERE id=%s AND status='active'", (app_id,)
            ).fetchone()["allow_external_egress"]
        return Approved(policy=record, activation=record.activation_id, guards=guards,
                        catalog=catalog, egress=egress, loaded=datetime.now().timestamp())

    def _bind_request(
        self, app_id: str, messages: list[ChatMessage], at: datetime, *, local_playground: bool = False,
        max_output_tokens: int | None = None, options: CompletionOptions | None = None,
    ) -> RequestRouting:
        config = self._config
        record = None
        if (self._settings.app_env == "development" and local_playground and app_id
                and config.playground_preview_version and config.playground_preview_until
                and at < config.playground_preview_until):
            record = read_playground_preview(self._database_url, app_id, config.playground_preview_version)
        preview = record is not None
        approved = None
        if self.policy_cache and not preview and is_postgres(self._database_url):
            approved = self.policy_cache.get(app_id, lambda: self._approved(app_id))
            record = approved.policy if approved else None
        else:
            record = record or self._read_snapshot(app_id)
        if record is None:
            raise RoutingError(503, "NO_ROUTE", "No active routing policy for this application")
        guardrails = approved.guards if approved else self._guardrails_for(app_id)
        routing = self.bind_snapshot(
            record, app_id, messages, at, max_output_tokens=max_output_tokens, guardrails=guardrails, approved=approved,
            options=options,
        )
        app_scoped = record.snapshot.application_id == app_id or record.snapshot.scope == "shared"
        return replace(
            routing, cache_policy=record.snapshot if app_scoped else None,
            activation_id=approved.activation if approved else record.activation_id, preview=preview,
            guardrails=guardrails,
        )

    def _guardrails_for(self, app_id: str):
        if not is_postgres(self._database_url) or not app_id:
            return ()
        try:
            return tuple(version.snapshot for version in read_active_guardrail_snapshots(self._database_url, app_id))
        except DatabaseError as exc:
            raise RoutingError(503, "SERVICE_UNAVAILABLE", "Guardrail policies are unavailable") from exc

    def advice_plan(self, record: PolicyVersion, app_id: str, at: datetime) -> PolicySnapshot:
        routing = self.plan_snapshot(record, app_id, at)
        return self._with_guardrail_egress(replace(routing, guardrails=self._guardrails_for(app_id))).policy

    async def _experiment_routing(
        self, routing: RequestRouting, caller: CallerContext, messages: list[ChatMessage],
        created_at: datetime, request_id: str,
    ) -> RequestRouting:
        app_id = routing.policy.app_id
        if not is_postgres(self._database_url) or (
            app_id not in self._live_experiment_apps and self._settings.app_env != "test"
        ):
            return routing
        if self._experiment_misses.get(app_id, 0) > monotonic():
            return routing
        try:
            return await asyncio.to_thread(self._bind_experiment, routing, caller, messages, created_at, request_id)
        except DatabaseError as exc:
            logger.warning("f05 experiment_lookup_failed app_id=%s error=%s", app_id, type(exc).__name__)
            return routing

    def _bind_experiment(
        self, active: RequestRouting, caller: CallerContext, messages: list[ChatMessage],
        at: datetime, request_id: str,
    ) -> RequestRouting:
        app_id = active.policy.app_id
        with open_postgres(self._database_url) as conn:
            row = active_experiment(conn, app_id)
            if row is None:
                self._experiment_misses[app_id] = monotonic() + _EXPERIMENT_MISS_TTL_SECONDS
                self._experiment_gates.pop(app_id, None)
                return active
            manifest = ExperimentManifest.model_validate(row["manifest"])
            if ((manifest.a.version, manifest.a.config_hash) != (active.policy.version, active.config_hash)
                    or manifest.runtime_fingerprint != self.routing_fingerprint):
                stop(conn, row, "runtime_or_active_changed")
                return active
            if manifest.ends_at <= at:
                stop(conn, row, "ended", completed=True)
                return active
            if row["evidence_expiry"] <= at:
                stop(conn, row, "evidence_expired")
                return active
            if manifest.mode == "live":
                if app_id not in self._live_experiment_apps:
                    stop(conn, row, "live_opt_in_removed")
                    return active
                if caller.source != "gateway_key" or not caller.key_id:
                    return active
                if manifest.eligible_key_ids and caller.key_id not in manifest.eligible_key_ids:
                    return active
                unit = request_id if manifest.assignment_unit == "request" else caller.key_id
            elif self._settings.app_env == "test":
                unit = request_id
            else:
                return active
            arm, _ = assign(row["id"], unit, manifest.share_bps)
            candidate_routing = None
            reservation = None
            if arm == "B":
                record = read_candidate_in_transaction(conn, manifest.b.policy_id, manifest.b.version)
                if record and record.snapshot.config_hash == manifest.b.config_hash:
                    try:
                        if manifest.mode == "live" and manifest.held_out_run_id is not None:
                            self._check_experiment_gate(conn, row, record, manifest, at)
                        candidate_routing = self.bind_snapshot(
                            record, app_id, messages, at, max_output_tokens=active.requested_output_tokens,
                            guardrails=active.guardrails, options=active.options,
                        )
                        bound = {model.model_id for model in candidate_routing.policy.models}
                        pinned = {model.id for model in record.snapshot.models}
                        usable = (
                            bool(bound) and pinned <= bound if candidate_routing.smart_routing is not None else bound == pinned
                        )
                        if usable:
                            reservation = Decimal(candidate_routing.policy.max_cost_units) / _COST_SCALE
                    except (PolicyError, RoutingError):
                        candidate_routing = None
            attribution = reserve(conn, row, manifest, request_id, unit, reservation, at)
            routing = candidate_routing if attribution.served_arm == "B" else active
            if attribution.mismatch_reason == "duplicate_request":
                raise RoutingError(409, "REQUEST_CONFLICT", "Experiment request ID was already assigned")
            return replace(routing, experiment=attribution, guardrails=active.guardrails)

    def _check_experiment_gate(self, conn, row: dict, candidate: PolicyVersion, manifest: ExperimentManifest,
                               at: datetime) -> None:
        from src.services.routing_experiments import verify_production_gate

        # The row versions keep cached verification from masking revocation or changed approvals.
        stamp = conn.execute("""
            SELECT r.xmin::text AS evidence_revision, a.xmin::text AS approval_revision
            FROM f05_regression_records r JOIN f05_regression_approvals a USING (policy_version)
            WHERE r.run_id = %s AND r.policy_version = %s AND r.retain_until > statement_timestamp()
            FOR SHARE OF r, a
        """, (manifest.held_out_run_id, candidate.version)).fetchone()
        if stamp is None:
            raise PolicyError(409, "EVIDENCE_MISSING", "No approved held-out evidence.")
        key = (row["id"], manifest.held_out_run_id, self.routing_fingerprint,
               stamp["evidence_revision"], stamp["approval_revision"])
        cached = self._experiment_gates.get(row["application_id"])
        if cached and cached[0] == key and at < cached[1]:
            return
        report = verify_production_gate(conn, candidate, manifest.held_out_run_id, self.routing_fingerprint, at)
        self._experiment_gates[row["application_id"]] = (key, min(row["evidence_expiry"], report.valid_until))

    def app_allows_egress(self, app_id: str) -> bool:
        return self._app_allows_egress(app_id)

    def _app_allows_egress(self, app_id: str) -> bool:
        if app_id in self._egress_apps:
            return True
        if not is_postgres(self._database_url):
            return False
        try:
            with open_postgres(self._database_url) as connection:
                row = connection.execute(
                    "SELECT allow_external_egress FROM applications WHERE id = %s AND status = 'active'",
                    (app_id,),
                ).fetchone()
        except Exception as exc:  # noqa: BLE001 — fail-closed if schema predates migration 016 or DB unavailable
            logger.warning("f01 app_egress_lookup_failed app_id=%s error=%s", app_id, type(exc).__name__)
            return False
        return bool(row and row["allow_external_egress"])

    def _input_ceiling(self, constraints: PolicyConstraints) -> int:
        server_ceiling = self._config.max_input_tokens
        policy_ceiling = constraints.max_input_tokens
        return server_ceiling if policy_ceiling is None else min(server_ceiling, policy_ceiling)

    def _limits(self, constraints: PolicyConstraints) -> GatewayLimits:
        config = self._config
        request_ms = min(constraints.max_latency_ms or config.request_timeout_ms, config.request_timeout_ms)
        cost_limit = config.max_cost_usd
        if constraints.max_cost_per_request_usd is not None:
            cost_limit = min(cost_limit, constraints.max_cost_per_request_usd)
        return GatewayLimits(
            max_input_tokens=self._input_ceiling(constraints),
            request_timeout_ms=request_ms,
            # Reserve time for classification and a possible second provider attempt.
            attempt_timeout_ms=min(config.attempt_timeout_ms, max(1, request_ms * 2 // 5)),
            max_cost_usd=cost_limit,
        )

    def gateway_config(self, app_id: str) -> GatewayConfig | None:
        """Gói cấu hình cho Gateway Go: mọi thứ của policy và catalog không phụ thuộc nội dung request."""
        cache = self.policy_cache
        # Đọc mã trước khi nạp: nếu cấu hình đổi đúng lúc này, Go thấy mã cũ và hỏi lại thay vì giữ gói cũ.
        version = cache.generation() if cache else None
        approved = cache.get(app_id, lambda: self._approved(app_id)) if cache else self._approved(app_id)
        if approved is None:
            return None
        snapshot = approved.policy.snapshot
        models = self._gateway_models(snapshot, approved)
        limits = self._limits(snapshot.constraints)
        response_cache = None
        if snapshot.response_cache.enabled:
            timeout = limits.attempt_timeout_ms if snapshot.smart_routing and isinstance(self.smart_router, IrtRouter) else None
            response_cache = GatewayResponseCache(
                ready=self.response_cache is not None and (snapshot.application_id == app_id or snapshot.scope == "shared"),
                ttl_seconds=snapshot.response_cache.ttl_seconds,
                fingerprint=self._cache_fingerprint(approved.guards, None),
                auto_fingerprint=self._cache_fingerprint(approved.guards, timeout),
            )
        unsupported = {
            "legacy_policy": snapshot.smart_routing is None,
            "routing_experiment": app_id in self._live_experiment_apps,
            "custom_regex": any(
                guard.content_filter.enabled and guard.content_filter.blocked_regexes for guard in approved.guards
            ),
            "unsupported_vendor": models is None,
            "response_cache": snapshot.response_cache.enabled,
            "fault_injection": app_id in self.fault_injection_app_ids,
            "trace_pipeline": self.trace_pipeline is None,
        }
        return GatewayConfig(
            application_id=app_id,
            loaded_at=datetime.fromtimestamp(approved.loaded, UTC),
            cache_version_key=cache.channel if version else None,
            cache_version=version.decode() if version else None,
            unsupported=tuple(reason for reason, applies in unsupported.items() if applies),
            policy_version=approved.policy.version,
            config_hash=snapshot.config_hash,
            activation_id=approved.activation,
            response_cache=response_cache,
            runtime_fingerprint=self.routing_fingerprint,
            safety_rules=GatewaySafetyRules(**gateway_rules_fingerprint()),
            allow_external_egress=approved.egress,
            limits=limits,
            objective=snapshot.smart_routing,
            fallback_on=snapshot.fallback_on,
            injection_action=snapshot.injection_action,
            response_pii_filter=self._config.pii_mode_for(app_id),
            guardrails=approved.guards,
            models=models or (),
        )

    def _gateway_models(self, snapshot: F03PolicySnapshot, approved: Approved) -> tuple[GatewayModel, ...] | None:
        """None khi app được phép gọi hãng mà Go chưa hỗ trợ."""
        objective = snapshot.smart_routing
        if objective is None:
            return ()
        resolver, at = ModelMetadataResolver(), datetime.now(UTC)
        callable_app = approved.egress and snapshot.constraints.quality_floor is None
        models = []
        for provider, model in approved.catalog:
            match = _callable_model(snapshot, {}, provider, model, at) if callable_app else None
            output_limit = _output_token_limit(model, self._config)
            vendor = match[1] if match and output_limit and resolve_provider_key(provider, self._settings) else None
            if vendor is not None and vendor not in get_args(GatewayVendor):
                if ((not objective.allowed_model_ids or model.id in objective.allowed_model_ids)
                        and (not objective.allowed_provider_ids or provider.id in objective.allowed_provider_ids)):
                    return None
                vendor = None
            reference = resolver.resolve_profile(model.model_copy(update={"prices": []}), provider, at=at).pricing
            models.append(GatewayModel(
                id=model.id, model_name=model.model_name, provider_id=provider.id, external=provider.kind == "external",
                vendor=vendor, secret_ref=provider.secret_ref if vendor else None,
                context_limit=model.context_limit, output_token_limit=output_limit,
                capabilities=resolver.resolve_profile(model, provider, at=at).capabilities,
                prices=tuple(
                    GatewayPrice(id=p.id, price_in=p.price_in, price_out=p.price_out, effective_from=p.effective_from)
                    for p in model.prices
                ),
                reference_price_in=reference.input_per_million_tokens,
                reference_price_out=reference.output_per_million_tokens,
            ))
        return tuple(models)

    def bind_snapshot(
        self, record: PolicyVersion, app_id: str, messages: list[ChatMessage], at: datetime,
        *, max_output_tokens: int | None = None,
        guardrails: tuple[GuardrailPolicySnapshot, ...] = (), approved: Approved | None = None,
        options: CompletionOptions | None = None,
    ) -> RequestRouting:
        if record.snapshot.application_id not in (None, app_id):
            raise RoutingError(503, "NO_ROUTE", "Routing policy does not match the application")
        # Bound raw, guardrail-sanitized, and RequestPII-masked payloads since replacement markers can grow short text.
        sanitized = evaluate_app_input(guardrails, messages).sanitized_messages if guardrails else messages
        pii_raw = RequestPII()
        pii_sanitized = RequestPII()
        input_bound = input_token_bound([
            max(
                (
                    candidate.wire() for candidate in (
                        message, mask_message(pii_raw, message)[0],
                        sanitized_msg, mask_message(pii_sanitized, sanitized_msg)[0],
                    )
                ),
                key=message_bytes,
            )
            for message, sanitized_msg in zip(messages, sanitized, strict=True)
        ], max(
            (options.body(), mask_options(pii_raw, options)[0].body()), key=options_bytes,
        ) if options is not None else None)
        ceiling = self._input_ceiling(record.snapshot.constraints)
        if input_bound > ceiling:
            raise RoutingError(
                400, "INPUT_TOO_LARGE",
                f"The input is estimated at {input_bound} bytes including framing, exceeding the application's "
                f"limit of {ceiling} bytes. This is a conservative byte-based estimate.",
            )
        routing = self.plan_snapshot(
            record, app_id, at, input_bound=input_bound, max_output_tokens=max_output_tokens, approved=approved,
        )
        return replace(routing, options=options) if options is not None else routing

    def plan_snapshot(
        self, record: PolicyVersion, app_id: str, at: datetime, *, input_bound: int | None = None,
        max_output_tokens: int | None = None, approved: Approved | None = None,
    ) -> RequestRouting:
        """Build dispatch bindings without calling providers. Default to the effective input ceiling."""
        snapshot = record.snapshot
        if snapshot.application_id not in (None, app_id):
            raise RoutingError(503, "NO_ROUTE", "Routing policy does not match the application")
        config = self._config
        constraints = snapshot.constraints
        limits = self._limits(constraints)
        if input_bound is None:
            input_bound = limits.max_input_tokens
        request_ms, attempt_ms = limits.request_timeout_ms, limits.attempt_timeout_ms
        cost_limit = limits.max_cost_usd
        allow_egress = approved.egress if approved else self._app_allows_egress(app_id)
        pinned = {model.id: model for model in snapshot.models}
        models, bindings, prices = [], {}, []
        if allow_egress and constraints.quality_floor is None and (pinned or snapshot.smart_routing is not None):
            deadline = at + timedelta(milliseconds=request_ms)
            if approved:
                catalog_pairs = approved.catalog
            elif snapshot.smart_routing is not None and is_postgres(self._database_url):
                catalog_pairs = self._smart_catalog()
            else:
                catalog_pairs = self._read_catalog(list(pinned))
            for provider, model in catalog_pairs:
                match = _callable_model(snapshot, pinned, provider, model, at)
                if match is None:
                    continue
                selected, vendor = match
                plan = _token_plan(
                    model, selected, config, input_bound, cost_limit, at, deadline, max_output_tokens=max_output_tokens,
                )
                if plan is None:
                    continue
                key = resolve_provider_key(provider, self._settings)
                if not key:
                    continue
                cap, cost = plan
                models.append(ModelCandidate(model.id, provider.id, True, attempt_ms, cost))
                bindings[model.id] = ModelBinding(
                    vendor=vendor, model_name=selected.model_name, api_key=key,
                    max_output_tokens=cap, timeout_seconds=attempt_ms / 1000, max_input_tokens=input_bound,
                    reasoning_effort=(
                        config.generator_reasoning_effort
                        if (vendor == "openai" and config.generator_reasoning_effort is not None
                            and selected.model_name.startswith(("gpt-5", "o")))
                        else None
                    ),
                )
                prices.extend(_trace_prices(selected))
        if self.classifier_model_id:
            # Giá classifier lấy từ F01_CLASSIFIER_PRICE_*, giống bảng giá F05 dùng cho lượt gọi phụ.
            prices.append(TracePrice(
                model_id=self.classifier_model_id, effective_from=at,
                input_usd_per_million=config.classifier_price_in, output_usd_per_million=config.classifier_price_out,
            ))

        global_fallback = snapshot.global_fallback_models if snapshot.on_exhausted == "global_fallback" else ()
        task_routes = {
            (rule.task_type, rule.difficulty): tuple(
                model_id for model_id in (rule.primary_model, *rule.fallback_models, *global_fallback)
                if model_id in bindings
            )
            for rule in snapshot.rules
        }
        defaults = {difficulty: task_routes.pop(("default", difficulty), ()) for difficulty in DIFFICULTIES}
        uses_jev = snapshot.smart_routing is not None and self.smart_router is not None
        classifier_cost = config.classifier_reservation_for(input_bound) if self.classifier is not None and not uses_jev else 0
        policy = PolicySnapshot(
            version=record.version, app_id=app_id, models=tuple(models), routes=defaults,
            task_routes=task_routes, uncertain_difficulty=snapshot.uncertain_difficulty,
            max_latency_ms=request_ms, max_cost_units=int(cost_limit * _COST_SCALE), allow_external_egress=allow_egress,
            classifier_cost_units=classifier_cost, use_rubric_on_classifier_failure=False,
            fallback_on=frozenset(snapshot.fallback_on), injection_action=snapshot.injection_action,
            numbered_pii=True, response_pii_filter=config.pii_mode_for(app_id),
        )
        adapter = LiteLLMProvider(bindings)
        return RequestRouting(
            policy, {model.provider_id: adapter for model in models}, VersionedPricing(prices), policy_name=snapshot.name,
            catalog=approved.catalog if approved else None,
            smart_routing=snapshot.smart_routing, config_hash=snapshot.config_hash,
            requested_output_tokens=max_output_tokens, attempt_timeout_ms=attempt_ms,
        )

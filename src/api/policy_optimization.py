"""Management endpoints for one application's policy advisor."""

from collections.abc import Callable
from contextlib import contextmanager
from logging import getLogger
from time import perf_counter
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from src.api.admin_policy import AdminDep, ReadableAppsDep, ServicesDep, policy_error_handler
from src.api.errors import ApiError, error_response
from src.config import get_settings
from src.db import is_postgres, open_postgres
from src.models.observability import Identifier
from src.models.policy import Actor, PolicySnapshot
from src.models.policy_optimization import (
    ChatInput,
    ChatTurn,
    Decision,
    DecisionInput,
    Preference,
    PreferenceInput,
    PreferenceOverrides,
    Preferences,
    Proposal,
    ProposalStatus,
)
from src.services.activation import ActivationService
from src.services.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.services.catalog import CatalogService
from src.services.guardrail_advisor import MINIMUM_SAMPLES, prepare_guardrail_draft, read_guardrail_metrics
from src.services.llm import get_llm
from src.services.policy import PolicyService
from src.services.policy_chat import SCHEMAS, ChatResult, advisor_model_options, run_policy_chat
from src.services.policy_optimization import PolicyAdvisor
from src.services.policy_store import PolicyError, not_found
from src.services.postgres_policy_optimization import OptimizationStore
from src.services.postgres_policy_store import PostgresPolicyStore, policy_transaction, read_active_guardrail_snapshots
from src.services.prompt_routing import redact_pii

logger = getLogger(__name__)


class AdvisorRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handle = super().get_route_handler()

        async def route(request: Request) -> Response:
            try:
                response = await handle(request)
            except RequestValidationError:
                response = error_response(422, "SCHEMA_VALIDATION_ERROR", "Invalid request parameters.")
            except PolicyError as exc:
                response = policy_error_handler(request, exc)
            except ApiError as exc:
                response = error_response(exc.status, exc.code, exc.message, exc.details, exc.request_id)
                response.headers.update(exc.headers)
            response.headers["Cache-Control"] = "no-store"
            return response

        return route


router = APIRouter(prefix="/admin/applications/{application_id}", tags=["Policy Advisor"], route_class=AdvisorRoute)
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]


def app_scope(application_id: str, readable: frozenset[str]) -> str:
    if application_id not in readable:
        raise not_found("application")
    url = get_settings().database_url
    if not is_postgres(url):
        raise PolicyError(503, "SERVICE_UNAVAILABLE", "Policy Advisor requires PostgreSQL.")
    return url


def request_advisor(store: OptimizationStore, policies, activation, request: Request) -> PolicyAdvisor:
    gateway = getattr(request.app.state, "gateway", None)
    sources = getattr(request.app.state, "observability_sources", None)
    return PolicyAdvisor(store, policies, activation, sources.store if sources else None,
                         gateway if isinstance(gateway, ActivePolicyGateway) else None)


@contextmanager
def advisor_transaction(url: str, app_id: str, request: Request, *, write: bool = False):
    with policy_transaction(url, write=write) as db:
        exists = db.conn.execute("SELECT 1 FROM applications WHERE id = %s AND status = 'active'", (app_id,)).fetchone()
        if exists is None:
            raise not_found("application")
        store = OptimizationStore(db.conn, app_id)
        policies = PolicyService(db, CatalogService.for_store(db))
        yield request_advisor(store, policies, ActivationService(db, policies), request)


@router.get("/policy-preferences")
def read_preferences(application_id: Identifier, _actor: AdminDep, readable: ReadableAppsDep) -> Preference:
    with open_postgres(app_scope(application_id, readable)) as conn:
        return OptimizationStore(conn, application_id).preference()


@router.patch("/policy-preferences")
def update_preferences(
    application_id: Identifier, body: PreferenceInput, actor: AdminDep, readable: ReadableAppsDep,
) -> Preference:
    with open_postgres(app_scope(application_id, readable)) as conn:
        return OptimizationStore(conn, application_id).save_preference(
            actor.id, body.expected_version, Preferences(**body.model_dump(exclude={"expected_version", "confirmed"})),
        )


@router.get("/policy-proposals")
def list_proposals(
    application_id: Identifier, request: Request, _actor: AdminDep, readable: ReadableAppsDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 20, cursor: Identifier | None = None,
    status: ProposalStatus | None = None,
) -> dict:
    with advisor_transaction(app_scope(application_id, readable), application_id, request) as advisor:
        rows = advisor.store.proposals(limit + 1, cursor, None if status == "stale" else status)
        items = [_current(advisor, row) for row in rows[:limit]]
        return {
            "items": [item for item in items if status is None or item.status == status],
            "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
        }


def _current(advisor: PolicyAdvisor, proposal: Proposal) -> Proposal:
    if proposal.status == "pending_review" and advisor.is_stale(proposal):
        return proposal.model_copy(update={"status": "stale"})
    return proposal


@router.get("/policy-proposals/{proposal_id}")
def read_proposal(
    application_id: Identifier, proposal_id: Identifier, request: Request, _actor: AdminDep, readable: ReadableAppsDep,
) -> Proposal:
    with advisor_transaction(app_scope(application_id, readable), application_id, request) as advisor:
        return _current(advisor, advisor.store.proposal(proposal_id))


@router.post("/policy-proposals/{proposal_id}/decision", response_model=Decision)
def decide_proposal(
    application_id: Identifier, proposal_id: Identifier, body: DecisionInput, key: Key,
    actor: AdminDep, readable: ReadableAppsDep, svc: ServicesDep, request: Request,
) -> Decision | Response:
    app_scope(application_id, readable)
    if not isinstance(svc.store, PostgresPolicyStore):
        raise PolicyError(503, "SERVICE_UNAVAILABLE", "Policy Advisor requires PostgreSQL.")
    advisor = request_advisor(OptimizationStore(svc.store.conn, application_id), svc.policies, svc.activation, request)
    try:
        return advisor.decision(actor, proposal_id, body, key)
    except PolicyError as exc:
        if exc.code != "PROPOSAL_STALE":
            raise
        # Returning the conflict lets the F03 transaction commit the stale marker.
        return policy_error_handler(request, exc)


@router.get("/policy-chat/{session_id}")
def read_chat(application_id: Identifier, session_id: Identifier, actor: AdminDep, readable: ReadableAppsDep) -> dict:
    with open_postgres(app_scope(application_id, readable)) as conn:
        return OptimizationStore(conn, application_id).chat(actor.id, session_id)


@router.delete("/policy-chat/{session_id}", status_code=204)
def delete_chat(
    application_id: Identifier, session_id: Identifier, actor: AdminDep, readable: ReadableAppsDep,
) -> Response:
    with open_postgres(app_scope(application_id, readable)) as conn:
        OptimizationStore(conn, application_id).delete_chat(actor.id, session_id)
    return Response(status_code=204)


def _tool_handlers(request: Request, url: str, app_id: str, actor: Actor, previous: str | None, message: str) -> dict:
    allowed_traces = {}

    def context(model_ref: str | None = None) -> dict:
        with advisor_transaction(url, app_id, request) as advisor:
            return advisor.context(model_ref, message=message)

    def explain() -> dict:
        with advisor_transaction(url, app_id, request) as advisor:
            if not previous:
                data = advisor.context()
                return {"smart_routing": data.get("smart_routing", {})}
            proposal = _current(advisor, advisor.store.proposal(previous))
            return {"previous_proposal": {
                "mode": proposal.mode, "status": proposal.status, "evidence": proposal.evidence,
            }}

    def guardrails() -> dict:
        policies = []
        for version in read_active_guardrail_snapshots(url, app_id):
            snapshot = version.snapshot
            protections = [
                label for enabled, label in (
                    (snapshot.pii.enabled, "Che PII"),
                    (snapshot.prompt_injection.enabled, "Kiểm tra prompt injection"),
                    (not snapshot.egress.allow_external_providers, "Chặn gửi ra provider ngoài"),
                    (snapshot.content_filter.enabled, "Lọc nội dung"),
                    (snapshot.output_guard.enabled, "Kiểm tra đầu ra"),
                ) if enabled
            ]
            policies.append({
                "name": redact_pii(snapshot.name), "version": version.version, "protections": protections,
            })
        return {"policies": policies}

    def guardrail_metrics() -> dict:
        with open_postgres(url) as conn:
            return read_guardrail_metrics(conn, app_id)

    def prepare_guardrail() -> dict:
        evidence = guardrail_metrics()
        if evidence["sample_count"] < MINIMUM_SAMPLES:
            return {**evidence, "reason": "insufficient_samples"}
        if not (evidence["pii_masked_requests"] or evidence["injection_blocks"]):
            return {**evidence, "reason": "no_supported_signal"}
        with policy_transaction(url, write=True) as db:
            return prepare_guardrail_draft(db, actor, app_id, evidence)

    def metrics(**filters) -> dict:
        with advisor_transaction(url, app_id, request) as advisor:
            data, rows = advisor.metrics(**filters)
        allowed_traces.update({row.id: row for row in rows[:5]})
        return {**data, "filters": filters}

    def trace(request_id: str) -> dict:
        row = allowed_traces.get(request_id)
        if row is None:
            return {"error": "trace_not_in_turn"}
        return row.model_dump(mode="json", include={
            "id", "status", "classification", "routing", "attempts", "latency_ms", "estimated_cost_usd", "error_code",
        })

    def prepare(mode, preferences) -> dict:
        overrides = PreferenceOverrides.model_validate(preferences) if preferences else None
        with advisor_transaction(url, app_id, request) as advisor:
            proposal, evidence = advisor.prepare(mode, overrides=overrides)
        if proposal:
            with advisor_transaction(url, app_id, request, write=True) as advisor:
                proposal, evidence = advisor.persist_prepared(proposal)
        if proposal:
            return {"proposal_id": proposal.id, "mode": mode, "diff": proposal.diff,
                    "eligible": proposal.eligible, "evidence": proposal.evidence}
        return {"mode": mode, **{key: evidence[key] for key in ("reason", "sample_count", "minimum_samples") if key in evidence}}

    return {"read_policy_context": context, "read_routing_metrics": metrics,
            "read_trace_metadata": trace, "prepare_policy_proposal": prepare,
            "read_guardrail_context": guardrails, "read_guardrail_metrics": guardrail_metrics,
            "prepare_guardrail_proposal": prepare_guardrail, "explain_policy_recommendation": explain}


def _chat_model(request: Request, app_id: str):
    override = getattr(request.app.state, "policy_advisor_model", None)
    if override is not None and get_settings().app_env == "test":
        return override
    gateway = getattr(request.app.state, "gateway", None)
    settings = get_settings()
    if not (isinstance(gateway, ActivePolicyGateway) and gateway.app_allows_egress(app_id)
            and settings.openai_api_key):
        return None
    options = advisor_model_options(settings.model_classify)
    return get_llm("classify", timeout=8, max_retries=0, **options).bind_tools(list(SCHEMAS.values()))


@router.post("/policy-chat")
def post_chat(
    application_id: Identifier, request: Request, body: ChatInput, key: Key, actor: AdminDep, readable: ReadableAppsDep,
) -> ChatTurn:
    started = perf_counter()
    url = app_scope(application_id, readable)
    digest = PolicySnapshot.compute_hash(body.model_dump(mode="json"))
    sanitized = redact_pii(body.message)
    session_id = body.session_id or f"chat_{uuid4().hex}"
    with open_postgres(url) as conn:
        store = OptimizationStore(conn, application_id)
        store.lock()
        replay = store.replay_turn(actor.id, key, digest)
        if replay is not None and "resume_session" not in replay:
            return ChatTurn.model_validate(replay)
        if replay is not None:
            session_id = replay["resume_session"]
        elif body.session_id is None:
            store.open_chat(actor.id, session_id)
        session = store.chat(actor.id, session_id, lock=True)
        claimed_at = store.claim_turn(actor.id, session_id, key, digest)

    try:
        model = _chat_model(request, application_id)
        previous = next((entry["proposal_id"] for entry in reversed(session["messages"]) if entry.get("proposal_id")), None)
        handlers = _tool_handlers(request, url, application_id, actor, previous, sanitized)
        result = run_policy_chat(model, session["messages"], sanitized, handlers) if model else (
            ChatResult("Mô hình hỗ trợ đang không khả dụng cho ứng dụng này.", "model_unavailable", [], "model_unavailable")
        )
        model_id = get_settings().model_classify
        # F01 prices describe one classifier model. Use catalog rates when Advisor is on another model.
        routing = ActiveRoutingSettings()
        classifier_price = (
            (routing.classifier_price_in, routing.classifier_price_out) if routing.classifier_model == model_id else None
        )
        with open_postgres(url) as conn:
            cost = OptimizationStore(conn, application_id).record_model_calls(
                actor.id, session_id, key, claimed_at, model_id, result.calls, classifier_price,
            )

        proposal_id = result.proposal_id
        if proposal_id is None and result.outcome == "answered" and "explain_policy_recommendation" in result.tools:
            proposal_id = previous
        if proposal_id:
            with advisor_transaction(url, application_id, request) as advisor:
                proposal = _current(advisor, advisor.store.proposal(proposal_id))
                if proposal.status == "stale":
                    proposal_id = None
                    result.answer = "Policy hoặc cấu hình vừa đổi. Hãy gửi lại câu hỏi để kiểm tra phiên bản mới."
                    result.outcome = "blocked"
                    result.reason = "proposal_context_changed"
        turn = ChatTurn(session_id=session_id, answer=result.answer, status=result.status,
                        tools=result.tools, proposal_id=proposal_id, outcome=result.outcome, reason=result.reason,
                        latency_ms=round((perf_counter() - started) * 1000), cost_usd=cost)
        with open_postgres(url) as conn:
            OptimizationStore(conn, application_id).finish_turn(
                actor.id, session_id, key, claimed_at, sanitized, turn.model_dump(mode="json"),
            )
        return turn

    except Exception as exc:
        try:
            with open_postgres(url) as conn:
                OptimizationStore(conn, application_id).release_turn(actor.id, session_id, key, claimed_at)
        except Exception as cleanup_error:
            logger.warning("policy_chat_claim_release_failed error=%s", type(cleanup_error).__name__)
        if isinstance(exc, (PolicyError, ApiError)):
            raise
        logger.warning("policy_chat_turn_failed error=%s", type(exc).__name__)
        raise PolicyError(503, "CHAT_UNAVAILABLE", "Trợ lý chưa thể hoàn tất lượt chat. Vui lòng thử lại.") from None

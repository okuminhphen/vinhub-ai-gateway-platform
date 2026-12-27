"""Run the opted-in app optimizer without calling an LLM or provider."""

import argparse
import json
from datetime import UTC, datetime
from uuid import uuid4

from src.config import get_settings
from src.db import is_postgres, migrate, open_postgres
from src.services.activation import ActivationService
from src.services.active_gateway import ActivePolicyGateway, ActiveRoutingSettings, resolve_classifier_api_key
from src.services.catalog import CatalogService
from src.services.policy import PolicyService
from src.services.policy_optimization import PolicyAdvisor, reference
from src.services.postgres_observability import PostgresTraceStore
from src.services.postgres_policy_optimization import OptimizationStore
from src.services.postgres_policy_store import policy_transaction


class _ClassifierReservation:
    model = ""


def analyze(
    url: str, gateway: ActivePolicyGateway, *, now: datetime | None = None, application_id: str | None = None,
    irt_mode: str | None = None,
) -> dict:
    period = (now or datetime.now(UTC)).astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    traces = PostgresTraceStore(url)
    with open_postgres(url) as conn:
        conn.execute("DELETE FROM f05_policy_chat_sessions WHERE expires_at <= statement_timestamp()")
        rows = conn.execute("""
            SELECT a.id FROM applications a JOIN LATERAL (
                SELECT settings FROM f05_app_preferences WHERE application_id = a.id ORDER BY version DESC LIMIT 1
            ) p ON true
            WHERE a.status = 'active' AND coalesce((p.settings->>'scheduled')::boolean, false)
                AND (%s::text IS NULL OR a.id = %s)
            ORDER BY a.id
        """, (application_id, application_id)).fetchall()
    results = {}
    for row in rows:
        app_id, owner = row["id"], uuid4().hex
        with open_postgres(url) as conn:
            if not OptimizationStore(conn, app_id).claim_analysis(period, owner):
                continue
        try:
            with policy_transaction(url) as db:
                store = OptimizationStore(db.conn, app_id)
                policies = PolicyService(db, CatalogService.for_store(db))
                advisor = PolicyAdvisor(store, policies, ActivationService(db, policies), traces, gateway, irt_mode=irt_mode)
                if store.preference().scheduled:
                    proposal, evidence = advisor.prepare("optimize", end=period)
                else:
                    proposal, evidence = None, {"reason": "schedule_disabled"}
            with policy_transaction(url, write=True) as db:
                store = OptimizationStore(db.conn, app_id)
                store.lock()
                policies = PolicyService(db, CatalogService.for_store(db))
                advisor = PolicyAdvisor(store, policies, ActivationService(db, policies), traces, gateway, irt_mode=irt_mode)
                if not store.preference().scheduled:
                    proposal, evidence = None, {"reason": "schedule_disabled"}
                elif proposal:
                    proposal, evidence = advisor.persist_prepared(proposal)
                status = "completed" if proposal and evidence.get("reason") != "similar_pending" else "skipped"
                active = reference(advisor.active())
                saved = store.finish_analysis(period, owner, status, {
                    "period_end": period.isoformat(), "proposal_id": proposal.id if proposal else None,
                    "effective": active.model_dump(mode="json") if active else None, "preference_version": store.preference().version,
                    **evidence,
                })
                if not saved:
                    raise RuntimeError("Analysis lease expired")
                results[app_id] = status
        except Exception as exc:  # Isolate app failures and leave a bounded retry.
            with open_postgres(url) as conn:
                OptimizationStore(conn, app_id).finish_analysis(period, owner, "failed", {"error": type(exc).__name__})
            results[app_id] = "failed"
    return results


def run_analysis(url: str, *, application_id: str | None = None) -> dict:
    settings = get_settings()
    config = ActiveRoutingSettings()
    classifier = None
    if config.external_egress_app_ids.strip() and config.classifier_model and resolve_classifier_api_key(settings, config):
        classifier = _ClassifierReservation()
    gateway = ActivePolicyGateway(settings, config, PostgresTraceStore(url), classifier=classifier)
    try:
        return analyze(url, gateway, application_id=application_id, irt_mode=settings.router_mode.strip())
    finally:
        if gateway.policy_cache is not None:
            gateway.policy_cache.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["analyze"])
    parser.add_argument("--application-id")
    args = parser.parse_args()
    url = get_settings().database_url
    if not is_postgres(url):
        parser.error("DATABASE_URL must use PostgreSQL")
    migrate(url)
    result = run_analysis(url, application_id=args.application_id)
    print(json.dumps(result))
    return int("failed" in result.values())


if __name__ == "__main__":
    raise SystemExit(main())


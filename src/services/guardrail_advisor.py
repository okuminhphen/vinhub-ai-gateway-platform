"""Aggregate safety evidence and prepare app-specific Guardrail Policy drafts (F03/F05)."""

from src.models.guardrail import (
    GuardrailPolicyDraft,
    GuardrailPolicyUpdate,
    PiiGuardrailConfig,
    PromptInjectionGuardrailConfig,
)
from src.models.policy import Actor
from src.services.guardrail import GuardrailPolicyService
from src.services.policy_store import not_found
from src.services.postgres_policy_store import PostgresPolicyStore
from src.services.prompt_routing import redact_pii

WINDOW_DAYS = 7
MINIMUM_SAMPLES = 30


def read_guardrail_metrics(conn, app_id: str) -> dict:
    row = conn.execute("""
        SELECT count(*) AS sample_count,
               count(*) FILTER (WHERE error_code IN ('SAFETY_BLOCKED', 'GUARDRAIL_BLOCKED')) AS blocked_requests,
               count(*) FILTER (WHERE error_code = 'SAFETY_BLOCKED') AS injection_blocks,
               count(*) FILTER (WHERE pii_masked_count > 0) AS pii_masked_requests
        FROM requests
        WHERE application_id = %s AND created_at >= statement_timestamp() - make_interval(days => %s)
          AND created_at < statement_timestamp() AND recorded_at <= statement_timestamp()
          AND status <> 'cancelled' AND cache IS DISTINCT FROM 'hit'
    """, (app_id, WINDOW_DAYS)).fetchone()
    return {**row, "days": WINDOW_DAYS, "minimum_samples": MINIMUM_SAMPLES}


def prepare_guardrail_draft(store: PostgresPolicyStore, actor: Actor, app_id: str, metrics: dict) -> dict:
    """Use the caller's write transaction to serialize against policy edits and activation."""
    app = store.conn.execute(
        "SELECT name FROM applications WHERE id = %s AND status = 'active'", (app_id,),
    ).fetchone()
    if app is None:
        raise not_found("application")

    service = GuardrailPolicyService(store)
    active = [version.snapshot for version in service.get_active_versions(app_id)]
    pii_policies = [policy.pii for policy in active if policy.pii.enabled and policy.pii.entities]
    mask_input = bool(metrics["pii_masked_requests"] and not any(p.input_action != "off" for p in pii_policies))
    mask_output = bool(metrics["pii_masked_requests"] and not any(p.output_action != "off" for p in pii_policies))
    monitor_injection = bool(metrics["injection_blocks"] and not any(
        policy.prompt_injection.enabled for policy in active
    ))
    if not (mask_input or mask_output or monitor_injection):
        return {**metrics, "reason": "no_supported_signal"}

    existing = next((version for version in service.list_policies(actor)
                     if version.snapshot.application_id == app_id), None)
    if existing and not any(record.version == existing.version for record in store.guardrail_activations):
        return {**metrics, "version": existing.version, "reason": "pending_guardrail_draft"}

    base = next((policy for policy in active if policy.application_id == app_id), existing.snapshot if existing else None)
    draft = GuardrailPolicyDraft(
        name=base.name if base else f"Guardrail Advisor · {redact_pii(app['name'])}"[:200],
        application_id=app_id,
        pii=base.pii if base else PiiGuardrailConfig(enabled=False, input_action="off", output_action="off"),
        prompt_injection=base.prompt_injection if base else PromptInjectionGuardrailConfig(enabled=False),
    )
    if base:
        draft.egress = base.egress
        draft.content_filter = base.content_filter
        draft.output_guard = base.output_guard
    protections = []
    if mask_input or mask_output:
        pii = draft.pii
        draft.pii = pii.model_copy(update={
            "enabled": True,
            "entities": pii.entities or PiiGuardrailConfig().entities,
            "input_action": "mask" if mask_input else pii.input_action if pii.enabled else "off",
            "output_action": "mask" if mask_output else pii.output_action if pii.enabled else "off",
        })
        protections.append("che PII ở đầu vào và đầu ra" if mask_input and mask_output else
                           "che PII ở đầu vào" if mask_input else "che PII ở đầu ra")
    if monitor_injection:
        draft.prompt_injection = PromptInjectionGuardrailConfig()
        protections.append("gắn cờ prompt injection")
    draft.description = (
        f"Đề xuất từ {metrics['sample_count']} request trong {metrics['days']} ngày. "
        f"{metrics['blocked_requests']} lượt chặn, {metrics['pii_masked_requests']} request có lượt che PII. "
        "Mô phỏng trước khi duyệt và áp dụng."
    )
    if existing:
        version = service.update_policy(actor, existing.policy_id, GuardrailPolicyUpdate.model_validate(
            draft.model_dump(exclude={"application_id"}),
        ))
    else:
        version = service.create_policy(actor, draft)
    store.record_audit(actor, "guardrail.advisor_draft", "guardrail_policy_version", version.version,
                       after={"application_id": app_id, "metrics": metrics, "protections": protections})
    return {**metrics, "version": version.version, "protections": protections}

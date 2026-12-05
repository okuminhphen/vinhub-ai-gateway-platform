"""Enterprise Guardrail Policy Service (1 App = 1 Guardrail Policy, versioned).

Supports immutable versioning, direct Platform Admin activation/rollback with
audit logging, enterprise presets, and interactive guardrail simulation.
"""

from __future__ import annotations

from src.models.f02 import ChatMessage
from src.models.guardrail import (
    ENTERPRISE_GUARDRAIL_PRESETS,
    GuardrailActivateRequest,
    GuardrailActivationRecord,
    GuardrailPolicyDraft,
    GuardrailPolicyMeta,
    GuardrailPolicySnapshot,
    GuardrailPolicyStatus,
    GuardrailPolicyUpdate,
    GuardrailPolicyVersion,
    GuardrailPreset,
    GuardrailTestRequest,
    GuardrailTestResult,
)
from src.models.policy import Actor
from src.services.guardrail_engine import evaluate_input, evaluate_output
from src.services.policy_store import PolicyStore, conflict, not_found, require_admin


def guardrail_status(version: str, active: str | None, activated: bool) -> GuardrailPolicyStatus:
    if version == active:
        return "active"
    if activated:
        return "superseded"
    return "draft"


class GuardrailPolicyService:
    def __init__(self, store: PolicyStore):
        self.store = store

    def list_presets(self) -> list[GuardrailPreset]:
        return list(ENTERPRISE_GUARDRAIL_PRESETS)

    def create_policy(self, actor: Actor, draft: GuardrailPolicyDraft) -> GuardrailPolicyVersion:
        require_admin(actor)
        with self.store.lock:
            for existing in self.store.guardrail_policies.values():
                if existing.application_id == draft.application_id:
                    raise conflict(
                        "APP_GUARDRAIL_EXISTS",
                        "Ứng dụng này đã có Guardrail Policy. Hãy tạo phiên bản mới trên policy hiện có.",
                        policy_id=existing.id,
                        application_id=draft.application_id,
                    )
            meta = GuardrailPolicyMeta(
                id=self.store.next_id("guardrail"),
                application_id=draft.application_id,
                name=draft.name,
                created_by=actor.id,
                created_at=self.store.now(),
            )
            self.store.guardrail_policies[meta.id] = meta
            return self._add_version(actor, meta, draft, action="guardrail.create")

    def update_policy(self, actor: Actor, policy_id: str, patch: GuardrailPolicyUpdate) -> GuardrailPolicyVersion:
        require_admin(actor)
        with self.store.lock:
            meta = self._meta(policy_id)
            latest = self.store.guardrail_versions[meta.versions[-1]].snapshot
            base = GuardrailPolicyDraft(
                name=latest.name,
                application_id=latest.application_id,
                description=latest.description,
                pii=latest.pii,
                prompt_injection=latest.prompt_injection,
                egress=latest.egress,
                content_filter=latest.content_filter,
                output_guard=latest.output_guard,
            )
            merged = GuardrailPolicyDraft.model_validate({
                **base.model_dump(),
                **patch.model_dump(exclude_none=True),
            })
            return self._add_version(actor, meta, merged, action="guardrail.new_version")

    def list_policies(self, actor: Actor) -> list[GuardrailPolicyVersion]:
        require_admin(actor)
        with self.store.lock:
            return [
                self.store.guardrail_versions[meta.versions[-1]].model_copy(deep=True)
                for meta in self.store.guardrail_policies.values()
                if meta.versions
            ]

    def list_versions(self, actor: Actor, policy_id: str) -> list[GuardrailPolicyVersion]:
        require_admin(actor)
        with self.store.lock:
            meta = self._meta(policy_id)
            return [
                self.store.guardrail_versions[v].model_copy(deep=True)
                for v in reversed(meta.versions)
            ]

    def get_version(self, actor: Actor, policy_id: str, version: str | None = None) -> GuardrailPolicyVersion:
        require_admin(actor)
        with self.store.lock:
            return self._version(policy_id, version).model_copy(deep=True)

    def activate(
        self, actor: Actor, policy_id: str, req: GuardrailActivateRequest, *, rollback: bool = False,
    ) -> GuardrailActivationRecord:
        require_admin(actor)
        with self.store.lock:
            meta = self._meta(policy_id)
            if req.version not in meta.versions:
                raise not_found("phiên bản guardrail policy")
            target = self.store.guardrail_versions[req.version]
            if not req.confirm:
                raise conflict("CONFIRMATION_REQUIRED", "Cần Admin xác nhận để kích hoạt.")
            app_id = target.snapshot.application_id
            previous = self.store.guardrail_active_for(app_id)
            if previous == target.version:
                raise conflict("ALREADY_ACTIVE", "Phiên bản này đang là guardrail policy active.")
            prev_seq = self.store.guardrail_versions[previous].seq if previous else None
            action = "rollback" if prev_seq is not None and target.seq < prev_seq else "activate"
            if rollback and action != "rollback":
                raise conflict("NOT_A_PREVIOUS_VERSION", "Chọn phiên bản cũ hơn guardrail policy active.")
            record = GuardrailActivationRecord(
                id=self.store.next_id("guardrail_act"),
                action=action,
                policy_id=policy_id,
                application_id=app_id,
                version=target.version,
                previous_version=previous,
                actor_id=actor.id,
                created_at=self.store.now(),
                reason=req.reason,
            )
            self.store.set_guardrail_active(app_id, target.version)
            self.store.guardrail_activations.append(record)
            self.store.record_audit(
                actor,
                f"guardrail.{action}",
                "guardrail_policy_version",
                target.version,
                before={"active_version": previous},
                after={"active_version": target.version, "reason": req.reason},
            )
            return record.model_copy(deep=True)

    def history(self, actor: Actor) -> list[GuardrailActivationRecord]:
        require_admin(actor)
        with self.store.lock:
            return [r.model_copy(deep=True) for r in reversed(self.store.guardrail_activations)]

    def get_active_version(self, application_id: str) -> GuardrailPolicyVersion | None:
        with self.store.lock:
            version = self.store.guardrail_active_for(application_id)
            return self.store.guardrail_versions[version].model_copy(deep=True) if version else None

    def get_active_snapshot(self, application_id: str) -> GuardrailPolicySnapshot | None:
        record = self.get_active_version(application_id)
        return record.snapshot if record else None

    def simulate(self, actor: Actor, policy_id: str, req: GuardrailTestRequest) -> GuardrailTestResult:
        require_admin(actor)
        with self.store.lock:
            record = self._version(policy_id, req.version)
            snapshot = record.snapshot
        messages = [ChatMessage(role="user", content=req.prompt)]
        input_result = evaluate_input(snapshot, messages)
        hits = list(input_result.hits)
        flags = list(input_result.safety_flags)
        decision = input_result.decision
        sanitized_prompt = input_result.sanitized_messages[0].content
        sanitized_output: str | None = None
        block_message = input_result.block_message

        if req.sample_output is not None and decision != "block":
            output_result = evaluate_output(snapshot, req.sample_output)
            hits.extend(output_result.hits)
            for flag in output_result.safety_flags:
                if flag not in flags:
                    flags.append(flag)
            sanitized_output = output_result.content
            if output_result.blocked:
                decision = "block"
                block_message = snapshot.output_guard.fallback_response
            elif output_result.hits and decision == "allow":
                decision = "flag"

        return GuardrailTestResult(
            policy_id=policy_id,
            version=record.version,
            decision=decision,
            safety_flags=flags,
            hits=hits,
            sanitized_prompt=sanitized_prompt,
            sanitized_output=sanitized_output,
            block_message=block_message,
        )

    # ── helpers ──
    def _meta(self, policy_id: str) -> GuardrailPolicyMeta:
        meta = self.store.guardrail_policies.get(policy_id)
        if meta is None:
            raise not_found("guardrail policy")
        return meta

    def _version(self, policy_id: str, version: str | None) -> GuardrailPolicyVersion:
        meta = self._meta(policy_id)
        target = meta.versions[-1] if version is None else version
        if target not in meta.versions:
            raise not_found("phiên bản guardrail policy")
        return self.store.guardrail_versions[target]

    def _add_version(
        self, actor: Actor, meta: GuardrailPolicyMeta, draft: GuardrailPolicyDraft, *, action: str,
    ) -> GuardrailPolicyVersion:
        seq = self.store.next_number("guardrail_version")
        version = f"gp_v{seq}"
        payload = {
            "application_id": draft.application_id,
            "name": draft.name,
            "description": draft.description,
            "pii": draft.pii.model_dump(mode="json"),
            "prompt_injection": draft.prompt_injection.model_dump(mode="json"),
            "egress": draft.egress.model_dump(mode="json"),
            "content_filter": draft.content_filter.model_dump(mode="json"),
            "output_guard": draft.output_guard.model_dump(mode="json"),
        }
        snapshot = GuardrailPolicySnapshot(
            version=version,
            application_id=draft.application_id,
            name=draft.name,
            description=draft.description,
            pii=draft.pii,
            prompt_injection=draft.prompt_injection,
            egress=draft.egress,
            content_filter=draft.content_filter,
            output_guard=draft.output_guard,
            config_hash=GuardrailPolicySnapshot.compute_hash(payload),
        )
        record = GuardrailPolicyVersion(
            policy_id=meta.id,
            version=version,
            seq=seq,
            created_by=actor.id,
            created_at=self.store.now(),
            snapshot=snapshot,
        )
        meta.name = draft.name
        meta.versions.append(version)
        self.store.guardrail_versions[version] = record
        self.store.record_audit(
            actor,
            action,
            "guardrail_policy_version",
            version,
            after={"policy_id": meta.id, "application_id": draft.application_id, "config_hash": snapshot.config_hash},
        )
        return record.model_copy(deep=True)

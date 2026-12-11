"""Deterministic F05 policy proposals and human decisions."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import uuid4

from src.models.policy import Actor, PolicyDraft, PolicySnapshot, PolicyUpdate, PolicyVersion
from src.models.policy_optimization import (
    Decision,
    DecisionInput,
    Mode,
    PolicyReference,
    Preference,
    PreferenceOverrides,
    Proposal,
)
from src.services.activation import ActivationService
from src.services.observability import TraceQuery, TraceStore
from src.services.policy import PolicyService
from src.services.policy_bootstrap import bootstrap_candidate
from src.services.policy_recommendations import (
    eligible_trace,
    irt_trace,
    percentile95,
    recommend_fallback,
    recommend_smart_routing,
)
from src.services.postgres_policy_optimization import OptimizationStore, conflict
from src.services.prompt_routing import redact_pii
from src.services.smart_routing.irt_router import IrtRouter

if TYPE_CHECKING:
    from src.services.active_gateway import ActivePolicyGateway

RULE_VERSION = "history-irt-v2"
MIN_POLICY_SAMPLES = 30
MIN_MODEL_SAMPLES = 10
MIN_FAILURE_SAMPLES = 3
SAMPLE_LIMIT = 1000


def draft_from(record: PolicyVersion) -> PolicyDraft:
    fields = record.snapshot.model_dump(include=set(PolicyDraft.model_fields), exclude={"scope"})
    return PolicyDraft.model_validate({**fields, "scope": "shared" if record.snapshot.scope == "shared" else None})


def reference(record: PolicyVersion | None) -> PolicyReference | None:
    if record is None:
        return None
    return PolicyReference(policy_id=record.policy_id, version=record.version, config_hash=record.snapshot.config_hash)


def applied_preferences(stored: Preference, overrides: PreferenceOverrides | None) -> Preference:
    if overrides is None:
        return stored
    patch = {}
    for name, compare in (("cost_limit_usd", min), ("p95_ms", min), ("quality_floor", max)):
        value = getattr(overrides, name)
        if value is not None:
            existing = getattr(stored, name)
            patch[name] = value if existing is None else compare(existing, value)
    if overrides.objective is not None:
        patch["objective"] = overrides.objective
    return stored.model_copy(update=patch)


class PolicyAdvisor:
    def __init__(
        self, store: OptimizationStore, policies: PolicyService, activation: ActivationService,
        traces: TraceStore | None, gateway: ActivePolicyGateway | None, *, irt_mode: str | None = None,
    ):
        self.store = store
        self.policies = policies
        self.activation = activation
        self.traces = traces
        self.gateway = gateway
        router = gateway.smart_router if gateway else None
        self.irt_mode = (router.client.mode or "") if isinstance(router, IrtRouter) else irt_mode

    @property
    def app_id(self) -> str:
        return self.store.app_id

    def active(self) -> PolicyVersion | None:
        return self.activation.get_active_version(self.app_id)

    def experiment_sources(self, version: str | None) -> list[dict]:
        if version is None:
            return []
        from src.services.routing_experiments import experiment_report

        rows = self.store.conn.execute("""
            SELECT * FROM f05_routing_experiments WHERE application_id = %s AND status = 'completed'
                AND manifest #>> '{a,version}' = %s AND manifest->>'mode' = 'live'
            ORDER BY ended_at DESC LIMIT 3
        """, (self.app_id, version)).fetchall()
        sources = []
        for row in rows:
            report = experiment_report(self.store.conn, row)
            delta = report["results"]["primary_metric_delta_b_minus_a"]
            if delta is not None:
                sources.append({
                    "experiment_id": row["id"], "primary_metric": row["manifest"]["primary_metric"],
                    "delta_b_minus_a": delta, "b_version": row["manifest"]["b"]["version"],
                })
        return sources

    def context(self, model_ref: str | None = None, *, message: str = "") -> dict:
        active = self.active()
        pref = self.store.preference()
        at = self.policies.store.now()
        verified = [
            model_id for model_id in sorted(self.policies.store.models)
            if self.policies.catalog.model_issue(model_id, at, require_verification=True) is None
        ]
        catalog_ids = verified[:100] if self.gateway and self.gateway.app_allows_egress(self.app_id) else []
        snapshot = active.snapshot if active else None
        model_names = {model.id: redact_pii(model.model_name) for model in snapshot.models} if snapshot else {}
        context = {
            "policy_scope": "none" if active is None else active.snapshot.scope,
            "effective": reference(active).model_dump(mode="json") if active else None,
            "preferences": pref.model_dump(mode="json", exclude={"actor_id"}),
            "catalog_model_ids": catalog_ids,
            "active_rules": [
                {"task_type": redact_pii(rule.task_type), "difficulty": rule.difficulty,
                 "primary_model": model_names.get(rule.primary_model, rule.primary_model),
                 "fallback_models": [model_names.get(model, model) for model in rule.fallback_models]}
                for rule in snapshot.rules
            ] if snapshot else [],
            "fallback_on": list(snapshot.fallback_on) if snapshot else [],
        }
        objective = snapshot.smart_routing if snapshot else None
        if objective is not None:
            configured_ids = objective.allowed_model_ids or tuple(catalog_ids)
            eligible_ids = [
                model_id for model_id in configured_ids if (model := self.policies.store.models.get(model_id)) is not None
                and (not objective.allowed_provider_ids or model.provider_id in objective.allowed_provider_ids)
            ]
            for model_id in {*eligible_ids, *objective.explicit_fallback_models}:
                if model := self.policies.store.models.get(model_id):
                    model_names[model_id] = redact_pii(model.model_name)
            suitability, cost, latency = objective.normalized_weights()
            context["smart_routing"] = {
                "strategy": objective.strategy,
                "weights": {"suitability": suitability, "cost": cost, "latency": latency},
                "allowed_models": [model_names.get(model_id, model_id) for model_id in eligible_ids],
                "explicit_fallback_models": [model_names.get(model_id, model_id)
                                             for model_id in objective.explicit_fallback_models],
                "max_estimated_cost_usd": str(objective.max_estimated_cost_usd)
                if objective.max_estimated_cost_usd is not None else None,
            }
        names = {model_id: redact_pii(self.policies.store.models[model_id].model_name) for model_id in catalog_ids}
        names.update(model_names)
        if objective is not None and message:
            # Recover an unambiguous catalog name when the model omits the optional tool argument.
            named = {
                model_id for model_id, name in names.items()
                if any(re.search(r"(?<![\w./-])" + re.escape(value) + r"(?![\w/-]|\.\w)", message, re.I)
                       for value in (model_id, name) if value)
            }
            if len(named) == 1:
                model_ref = next(iter(named))
        if model_ref:
            key = re.sub(r"[^a-z0-9]", "", model_ref.casefold())
            matches = {model_id for model_id, name in names.items()
                       if model_id == model_ref or re.sub(r"[^a-z0-9]", "", name.casefold()) == key}
            model_id = model_ref if model_ref in names else next(iter(matches)) if len(matches) == 1 else None
            if model_id:
                metrics, rows = self.metrics(7, difficulty=None if objective is not None else "hard")
                count = sum(any(attempt.model_id == model_id for attempt in row.attempts) for row in rows)
                context["model_evidence"] = {
                    "model": names[model_id], "requests": count, "truncated": metrics["truncated"],
                }
                if objective is not None:
                    context["model_evidence"].update({
                        "selected_requests": sum(row.routing.selected_model == model_id for row in rows),
                        "successful_requests": sum(row.status == "success" and row.routing.actual_model == model_id
                                                   for row in rows),
                    })
            else:
                context["model_evidence"] = {"model": None, "requests": None}
        return context

    def sample(self, days: int, end: datetime):
        if self.traces is None:
            return (), False
        rows = self.traces.snapshot(frozenset({self.app_id}), TraceQuery(
            start=end - timedelta(days=days), end=end, recorded_before=end, limit=SAMPLE_LIMIT + 1,
        ))
        return rows[:SAMPLE_LIMIT], len(rows) > SAMPLE_LIMIT

    def metrics(
        self, days: int, *, difficulty: str | None = None, model_id: str | None = None,
        end: datetime | None = None,
    ) -> tuple[dict, list]:
        at = end or self.policies.store.now()
        active = self.active()
        rows, truncated = self.sample(days, at)
        activated_at = next(
            (item.created_at for item in reversed(self.policies.store.activations)
             if active and item.version == active.version and item.application_id == active.snapshot.application_id),
            None,
        )
        included = [
            row for row in rows if active and eligible_trace(row, self.app_id, active.version)
            and (active.snapshot.smart_routing is not None or activated_at is None or row.created_at >= activated_at)
            and (active.snapshot.smart_routing is not None or difficulty is None
                 or (row.classification and row.classification.difficulty == difficulty))
            and (model_id is None or (row.routing.actual_model or row.routing.selected_model) == model_id)
        ]
        costs = [row.estimated_cost_usd for row in included if row.estimated_cost_usd is not None]
        latencies = [row.latency_ms for row in included if row.latency_ms is not None]
        groups: dict[tuple[str, str], list] = {}
        for row in included:
            label = row.classification.difficulty if row.classification else "unknown"
            key = (row.routing.actual_model or row.routing.selected_model, label)
            groups.setdefault(key, []).append(row)
        before = [row for row in rows if active and row.routing
                  and (row.routing.policy_version != active.version
                       or (active.snapshot.smart_routing is None and activated_at and row.created_at < activated_at))
                  and (activated_at is None or row.created_at < activated_at)
                  and eligible_trace(row, self.app_id, row.routing.policy_version)]
        return {
            "window_start": (at - timedelta(days=days)).isoformat(), "window_end": at.isoformat(),
            "version": active.version if active else None,
            "activated_at": activated_at.isoformat() if activated_at else None,
            "truncated": truncated, "scanned": len(rows), "requests": len(included),
            "previous_versions": dict(Counter(row.routing.policy_version for row in before)),
            "error_counts": dict(Counter(row.error_code or "UNSPECIFIED" for row in included if row.status == "error")),
            "cost_usd": str(sum(costs, Decimal(0))) if costs else None,
            "cost_coverage": len(costs), "p95_ms": percentile95(latencies), "latency_coverage": len(latencies),
            "groups": [
                {"model_id": key[0], "difficulty": key[1], "requests": len(group),
                 "errors": sum(row.status == "error" for row in group),
                 "p95_ms": percentile95([row.latency_ms for row in group if row.latency_ms is not None]),
                 "cost_coverage": sum(row.estimated_cost_usd is not None for row in group),
                 "cost_usd": str(sum(row.estimated_cost_usd for row in group if row.estimated_cost_usd is not None))
                 if any(row.estimated_cost_usd is not None for row in group) else None}
                for key, group in sorted(groups.items(), key=lambda entry: (-len(entry[1]), entry[0]))[:30]
            ],
            "trace_ids": [row.id for row in included[:5]],
        }, included

    def prepare(
        self, mode: Mode, *, end: datetime | None = None, overrides: PreferenceOverrides | None = None,
    ) -> tuple[Proposal | None, dict]:
        active = self.active()
        base = active if active and active.snapshot.application_id == self.app_id else None
        if mode == "optimize" and self._has_pending_draft(base):
            return None, {"reason": "pending_draft_exists"}
        preferences = applied_preferences(self.store.preference(), overrides)
        at = end or self.policies.store.now()
        metrics, traces = self.metrics(7, end=at)
        evidence = {"observed": metrics, "estimates": None, "quality": None,
                    "experiment_refs": self.experiment_sources(active.version if active else None)}
        if self.gateway is None or not self.gateway.app_allows_egress(self.app_id):
            return None, {**evidence, "reason": "app_gateway_unavailable"}
        if mode == "optimize":
            if active is None:
                return None, {**evidence, "reason": "no_app_policy"}
            before = draft_from(active)
            if before.smart_routing is not None and self.irt_mode is not None:
                traces = [trace for trace in traces if irt_trace(trace)]
            if len(traces) < MIN_POLICY_SAMPLES:
                return None, {**evidence, "reason": "insufficient_samples",
                              "sample_count": len(traces), "minimum_samples": MIN_POLICY_SAMPLES}
            plan = self.gateway.advice_plan(active, self.app_id, at)
            candidate = before.model_copy(update={"application_id": self.app_id, "scope": None})
            verified = {model.model_id for model in plan.models if self.policies.catalog.model_issue(
                model.model_id, at, require_verification=True,
            ) is None}
            if before.smart_routing is not None:
                recommendation = recommend_smart_routing(
                    active, plan, traces, verified, preferences, irt_mode=self.irt_mode,
                    min_model_samples=MIN_MODEL_SAMPLES, min_failure_samples=MIN_FAILURE_SAMPLES,
                )
                if recommendation is None:
                    return None, {**evidence, "reason": "no_supported_signal"}
                candidate = candidate.model_copy(update={
                    "smart_routing": recommendation.smart_routing,
                    "constraints": before.constraints.model_copy(update={
                        "max_cost_per_request_usd": recommendation.max_cost_per_request_usd,
                    }),
                })
                evidence["smart_routing_signal"] = recommendation.model_dump(mode="json", exclude={"smart_routing"})
                diff = []
                for section in ("smart_routing", "constraints"):
                    old = getattr(before, section).model_dump(mode="json")
                    new = getattr(candidate, section).model_dump(mode="json")
                    diff.extend({"field": f"{section}.{key}", "before": old[key], "after": value}
                                for key, value in new.items() if old[key] != value)
            else:
                pick = recommend_fallback(
                    active, plan, traces, verified, preferences.objective,
                    min_model_samples=MIN_MODEL_SAMPLES, min_failure_samples=MIN_FAILURE_SAMPLES,
                )
                if pick is None:
                    return None, {**evidence, "reason": "no_supported_signal"}
                candidate = candidate.model_copy(update={"rules": [
                    rule.model_copy(update={"fallback_models": pick.fallback_after})
                    if (rule.task_type, rule.difficulty) == (pick.task_type, pick.difficulty) else rule
                    for rule in before.rules
                ]})
                pick_data = pick.model_dump(mode="json")
                evidence["estimates"] = {key: value for key, value in pick_data.items() if key.endswith("_usd")}
                evidence["signal"] = {key: value for key, value in pick_data.items() if not key.endswith("_usd")}
                diff = [{"field": f"rules[{pick.task_type}/{pick.difficulty}].fallback_models",
                         "before": list(pick.fallback_before), "after": list(pick.fallback_after)}]
            if base is None:
                diff.insert(0, {"field": "application_id", "before": None, "after": self.app_id})
        else:
            if base is not None:
                return None, {**evidence, "reason": "app_policy_exists"}
            before = draft_from(active) if active else None
            candidate = bootstrap_candidate(self.app_id, active)
            if candidate is None:
                return None, {**evidence, "reason": "no_approved_template"}
            evidence["assumptions"] = [
                "Đề xuất kế thừa policy toàn hệ thống đang hoạt động.",
            ]
            diff = [{"field": "application_id", "before": None, "after": self.app_id}]
        snapshot = self.policies.preview_draft(candidate)
        catalog_hash = PolicySnapshot.compute_hash({"models": [m.model_dump(mode="json") for m in snapshot.models]})
        validation = self.policies.check_snapshot(snapshot)
        unmet = []
        if preferences.cost_limit_usd is not None:
            policy_limit = candidate.constraints.max_cost_per_request_usd
            if policy_limit is None or policy_limit > preferences.cost_limit_usd:
                unmet.append("policy_cost_limit_not_enforced")
        signal = evidence.get("smart_routing_signal")
        p95 = signal["candidate_p95_ms"] if signal and signal["signal"] == "latency" else metrics["p95_ms"]
        if preferences.p95_ms is not None and (p95 is None or p95 > preferences.p95_ms):
            unmet.append("latency_unverified_or_exceeds_preference")
        if preferences.quality_floor is not None:
            unmet.append("quality_unverified")
        metric = {"reliability": "error_rate", "latency": "p95_ms", "cost": "cost_per_request"}[preferences.objective]
        for trial in evidence["experiment_refs"]:
            tested = self.policies.store.versions.get(trial["b_version"])
            if (tested and (tested.snapshot.rules, tested.snapshot.smart_routing)
                    == (tuple(candidate.rules), candidate.smart_routing)
                    and trial["primary_metric"] == metric
                    and Decimal(trial["delta_b_minus_a"]) > 0):
                unmet.append("experiment_regressed_objective")
                break
        evidence["unmet_preferences"] = unmet
        evidence["applied_preferences"] = preferences.model_dump(
            mode="json", exclude={"version", "actor_id", "created_at", "scheduled"},
        )
        proposal = Proposal(
            id=f"proposal_{uuid4().hex}", application_id=self.app_id, created_at=self.policies.store.now(), mode=mode,
            base=reference(base), effective=reference(active), preference_version=preferences.version,
            rule_version=RULE_VERSION, before=before, after=candidate, catalog_hash=catalog_hash,
            candidate_hash=snapshot.config_hash, diff=diff, evidence=evidence, validation=validation,
            eligible=validation.valid and not unmet,
        )
        return proposal, evidence

    def persist_prepared(self, proposal: Proposal) -> tuple[Proposal | None, dict]:
        """Recheck the inputs under the app and F03 write locks before storing a computed proposal."""
        self.store.lock()
        if proposal.mode == "optimize" and self._has_pending_draft(proposal.base):
            return None, {"reason": "pending_draft_exists"}
        if self.is_stale(proposal):
            return None, {"reason": "proposal_context_changed"}
        digest = PolicySnapshot.compute_hash({
            "app": self.app_id, "mode": proposal.mode, "effective": proposal.effective,
            "preferences": proposal.preference_version, "rule": proposal.rule_version,
            "diff": proposal.diff, "catalog": proposal.catalog_hash,
            "applied_preferences": proposal.evidence["applied_preferences"],
        })
        persisted, created = self.store.save_proposal(proposal, digest, self.is_stale)
        evidence = persisted.evidence if created else {**persisted.evidence, "reason": "similar_pending"}
        return persisted, evidence

    def _has_pending_draft(self, base: PolicyReference | PolicyVersion | None) -> bool:
        if base:
            return self._latest_version_changed(base)
        return any(self.policies.store.versions[meta.versions[-1]].snapshot.application_id == self.app_id
                   for meta in self.policies.store.policies.values())

    def _latest_version_changed(self, base: PolicyReference | PolicyVersion) -> bool:
        policy = self.policies.store.policies.get(base.policy_id)
        return policy is None or policy.versions[-1] != base.version

    def is_stale(self, proposal: Proposal) -> bool:
        current = self.active()
        if proposal.effective != reference(current) or proposal.preference_version != self.store.preference().version:
            return True
        if proposal.mode == "optimize" and self._has_pending_draft(proposal.base):
            return True
        current_candidate = self.policies.preview_draft(proposal.after)
        return current_candidate.config_hash != proposal.candidate_hash

    def decision(self, actor: Actor, proposal_id: str, body: DecisionInput, key: str) -> Decision:
        self.store.lock()
        digest = PolicySnapshot.compute_hash(body.model_dump(mode="json"))
        replay = self.store.replay_decision(proposal_id, actor.id, key, digest)
        if replay is not None:
            return replay
        proposal = self.store.proposal(proposal_id)
        if proposal.decision is not None:
            raise conflict("DECISION_CONFLICT", "This proposal already has a decision.")
        base = proposal.base
        draft = None
        if body.action == "create_draft":
            if proposal.status == "stale" or self.is_stale(proposal):
                self.store.mark_stale(proposal_id)
                raise conflict("PROPOSAL_STALE", "The active policy, catalog, preferences or latest draft changed.")
            if (body.expected_base_version, body.expected_base_hash, body.expected_preference_version) != (
                base.version if base else None, base.config_hash if base else None, proposal.preference_version,
            ):
                raise conflict("PROPOSAL_STALE", "The supplied preconditions do not match the proposal.")
            if not proposal.eligible or not self.policies.check_snapshot(self.policies.preview_draft(proposal.after)).valid:
                raise conflict("PROPOSAL_INELIGIBLE", "The candidate has unresolved validation or preference constraints.")
            if base is None:
                if any(v.snapshot.application_id == self.app_id for v in self.policies.list_policies(actor)):
                    self.store.mark_stale(proposal_id)
                    raise conflict("PROPOSAL_STALE", "This application already has a draft.")
                draft = self.policies.create_policy(actor, proposal.after)
            else:
                draft = self.policies.update_policy(actor, base.policy_id, PolicyUpdate(
                    rules=proposal.after.rules, smart_routing=proposal.after.smart_routing, constraints=proposal.after.constraints,
                ))
        decision = Decision(
            actor_id=actor.id, action=body.action, reason=redact_pii(body.reason), created_at=self.policies.store.now(),
            draft_policy_id=draft.policy_id if draft else None, draft_version=draft.version if draft else None,
        )
        self.store.decide(proposal_id, decision, key, digest)
        self.policies.store.record_audit(actor, f"policy_proposal.{body.action}", "policy_proposal", proposal_id, after={
            "application_id": self.app_id, "base_version": body.expected_base_version,
            "draft_version": decision.draft_version, "reason": decision.reason,
        })
        return decision


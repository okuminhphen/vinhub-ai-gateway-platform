"""Policy có phiên bản: tạo/sửa (sinh version bất biến) và validate (F03-05..F03-09).

Sửa policy KHÔNG đụng tới policy đang active; validate chỉ đọc. Mỗi lần sửa sinh
một `PolicyVersion` mới có snapshot + `config_hash` riêng, nên bằng chứng hồi
quy gắn với hash cũ tự mất hiệu lực với bản sau sửa.
"""

from __future__ import annotations

from src.models.policy import (
    DIFFICULTIES,
    Actor,
    ModelSnapshot,
    PolicyDraft,
    PolicyMeta,
    PolicySnapshot,
    PolicyUpdate,
    PolicyVersion,
    SnapshotPrice,
    ValidationIssue,
    ValidationResult,
)
from src.models.routing import FALLBACK_ERRORS
from src.services.catalog import (
    MODEL_CHAT_UNSUPPORTED,
    MODEL_NOT_VERIFIED,
    MODEL_OUTPUT_TOKEN_LIMIT_INVALID,
    MODEL_PRICE_MISSING,
    PROVIDER_NOT_VERIFIED,
    CatalogService,
    catalog_revision,
    catalog_revision_matches,
)
from src.services.policy_store import PolicyError, PolicyStore, conflict, not_found, require_admin

ROUTE_MISSING = "ROUTE_MISSING"
NO_FALLBACK_AVAILABLE = "NO_FALLBACK_AVAILABLE"
GLOBAL_FALLBACK_UNAVAILABLE = "GLOBAL_FALLBACK_UNAVAILABLE"
FALLBACK_ERRORS_EMPTY = "FALLBACK_ERRORS_EMPTY"
DUPLICATE_FALLBACK_ERROR = "DUPLICATE_FALLBACK_ERROR"

_CAPABILITY_ISSUES = {
    MODEL_OUTPUT_TOKEN_LIMIT_INVALID: ("max_output_tokens", "capabilities.max_output_tokens phải là số nguyên dương."),
    MODEL_CHAT_UNSUPPORTED: ("chat", "model không đủ điều kiện cho tuyến chat. Kiểm tra capabilities.chat."),
}


class PolicyService:
    def __init__(self, store: PolicyStore, catalog: CatalogService):
        self.store = store
        self.catalog = catalog

    # ── tạo / sửa ──
    def create_policy(
        self, actor: Actor, draft: PolicyDraft, *, enforce_unique_app: bool = False,
    ) -> PolicyVersion:
        require_admin(actor)
        with self.store.lock:
            if enforce_unique_app and draft.application_id is not None:
                for existing_meta in self.store.policies.values():
                    if existing_meta.versions:
                        latest = self.store.versions[existing_meta.versions[-1]].snapshot
                        if latest.application_id == draft.application_id:
                            raise conflict(
                                "APP_POLICY_EXISTS",
                                "Ứng dụng này đã có Routing Policy. Hãy tạo phiên bản mới trên policy hiện có.",
                                policy_id=existing_meta.id,
                                application_id=draft.application_id,
                            )
            meta = PolicyMeta(
                id=self.store.next_id("policy"),
                name=draft.name,
                created_by=actor.id,
                created_at=self.store.now(),
            )
            self.store.policies[meta.id] = meta
            return self._add_version(actor, meta, draft, action="policy.create")

    def update_policy(self, actor: Actor, policy_id: str, patch: PolicyUpdate) -> PolicyVersion:
        require_admin(actor)
        with self.store.lock:
            meta = self._meta(policy_id)
            latest = self.store.versions[meta.versions[-1]].snapshot
            base = PolicyDraft(
                name=latest.name,
                scope="shared" if latest.scope == "shared" else None,
                application_id=latest.application_id,
                rules=list(latest.rules),
                smart_routing=latest.smart_routing,
                constraints=latest.constraints,
                response_cache=latest.response_cache,
                uncertain_difficulty=latest.uncertain_difficulty,
                on_exhausted=latest.on_exhausted,
                global_fallback_models=list(latest.global_fallback_models),
                fallback_on=latest.fallback_on,
                injection_action=latest.injection_action,
            )
            if patch.response_cache is not None and patch.response_cache.enabled and latest.scope == "global":
                raise PolicyError(422, "SCHEMA_VALIDATION_ERROR", "Chỉ policy theo ứng dụng mới được bật cache.")
            merged = PolicyDraft.model_validate(
                {**base.model_dump(), **patch.model_dump(exclude_none=True)}
            )
            return self._add_version(actor, meta, merged, action="policy.new_version")

    def list_policies(self, actor: Actor) -> list[PolicyVersion]:
        """Version mới nhất của mỗi policy."""
        require_admin(actor)
        with self.store.lock:
            return [
                self.store.versions[m.versions[-1]].model_copy(deep=True)
                for m in self.store.policies.values()
            ]

    def get_version(self, actor: Actor, policy_id: str, version: str | None = None) -> PolicyVersion:
        require_admin(actor)
        with self.store.lock:
            return self._version(policy_id, version).model_copy(deep=True)

    def list_versions(self, actor: Actor, policy_id: str) -> list[PolicyVersion]:
        require_admin(actor)
        with self.store.lock:
            return [
                self.store.versions[version].model_copy(deep=True)
                for version in reversed(self._meta(policy_id).versions)
            ]

    def preview_draft(self, draft: PolicyDraft) -> PolicySnapshot:
        """Build the catalog-bound snapshot without creating a version or audit event."""
        return self._build_snapshot("policy_preview", draft)

    def matches_catalog(self, snapshot: PolicySnapshot) -> bool:
        draft = PolicyDraft(
            name=snapshot.name,
            scope="shared" if snapshot.scope == "shared" else None,
            application_id=snapshot.application_id,
            rules=list(snapshot.rules),
            smart_routing=snapshot.smart_routing,
            constraints=snapshot.constraints,
            response_cache=snapshot.response_cache,
            uncertain_difficulty=snapshot.uncertain_difficulty,
            on_exhausted=snapshot.on_exhausted,
            global_fallback_models=list(snapshot.global_fallback_models),
            fallback_on=snapshot.fallback_on,
            injection_action=snapshot.injection_action,
        )
        current = self._build_snapshot(snapshot.version, draft)
        return current.models == snapshot.models

    # ── validate ──
    def validate(self, actor: Actor, policy_id: str, version: str | None = None) -> ValidationResult:
        require_admin(actor)
        with self.store.lock:
            return self.check_snapshot(self._version(policy_id, version).snapshot)

    def check_snapshot(self, snapshot: PolicySnapshot) -> ValidationResult:
        """Kiểm tra cấu hình với catalog HIỆN TẠI; lỗi chỉ rõ đường dẫn cần sửa."""
        issues: list[ValidationIssue] = []
        reported_capabilities: set[tuple[str, str]] = set()
        at = self.store.now()
        previously_applied = (
            snapshot.version == self.store.active_for(snapshot.application_id)
            or any(snapshot.version == record.version for record in self.store.activations)
        )

        def check_ref(model_id: str, path: str) -> bool:
            reason = self.catalog.model_issue(model_id, at, require_verification=not previously_applied)
            if reason in _CAPABILITY_ISSUES:
                field, message = _CAPABILITY_ISSUES[reason]
                if (model_id, field) not in reported_capabilities:
                    reported_capabilities.add((model_id, field))
                    issues.append(ValidationIssue(
                        code=reason,
                        path=f"models[{model_id}].capabilities.{field}",
                        message=f"Model '{model_id}': {message}",
                    ))
                return False
            if reason:
                if reason == MODEL_PRICE_MISSING:
                    message = f"Model '{model_id}' chưa có đủ giá input và output đang hiệu lực."
                elif reason == PROVIDER_NOT_VERIFIED:
                    message = f"Xác minh kết nối provider của model '{model_id}' trong Models."
                elif reason == MODEL_NOT_VERIFIED:
                    message = f"Gọi thử và xác minh model '{model_id}' trong Models."
                else:
                    message = f"Model '{model_id}' không dùng được để định tuyến ({reason})."
                issues.append(ValidationIssue(code=reason, path=path, message=message))
            return reason is None

        if snapshot.constraints.quality_floor is not None:
            issues.append(ValidationIssue(
                code="QUALITY_SOURCE_UNAVAILABLE", path="constraints.quality_floor",
                message="Chưa có nguồn chất lượng F05 đáng tin cậy để áp dụng ngưỡng này.",
            ))

        if not snapshot.fallback_on:
            issues.append(ValidationIssue(
                code=FALLBACK_ERRORS_EMPTY, path="fallback_on",
                message="Chọn ít nhất một loại lỗi được thử model dự phòng.",
            ))
        if len(set(snapshot.fallback_on)) != len(snapshot.fallback_on):
            issues.append(ValidationIssue(
                code=DUPLICATE_FALLBACK_ERROR, path="fallback_on",
                message="Danh sách loại lỗi được fallback chứa mục trùng lặp.",
            ))

        usable_global = [
            m for i, m in enumerate(snapshot.global_fallback_models)
            if check_ref(m, f"global_fallback_models[{i}]")
        ]
        if snapshot.on_exhausted == "global_fallback" and not usable_global:
            issues.append(
                ValidationIssue(
                    code=GLOBAL_FALLBACK_UNAVAILABLE,
                    path="global_fallback_models",
                    message="on_exhausted='global_fallback' nhưng không có model dự phòng khả dụng.",
                )
            )

        if len(set(snapshot.global_fallback_models)) != len(snapshot.global_fallback_models):
            issues.append(ValidationIssue(
                code="DUPLICATE_FALLBACK", path="global_fallback_models",
                message="Danh sách dự phòng chung chứa model trùng lặp.",
            ))
        if snapshot.smart_routing is not None:
            sr = snapshot.smart_routing
            for idx, model_id in enumerate(sr.allowed_model_ids):
                check_ref(model_id, f"smart_routing.allowed_model_ids[{idx}]")
            for idx, model_id in enumerate(sr.explicit_fallback_models):
                check_ref(model_id, f"smart_routing.explicit_fallback_models[{idx}]")
            for idx, prov_id in enumerate(sr.allowed_provider_ids):
                if prov_id not in self.store.providers:
                    issues.append(ValidationIssue(
                        code="PROVIDER_NOT_FOUND",
                        path=f"smart_routing.allowed_provider_ids[{idx}]",
                        message=f"Provider '{prov_id}' không tồn tại trong catalog.",
                    ))
            return ValidationResult(valid=not issues, issues=issues)

        by_task: dict[str, set[str]] = {"default": set()}
        for idx, rule in enumerate(snapshot.rules):
            base = f"rules[{idx}]"
            by_task.setdefault(rule.task_type, set()).add(rule.difficulty)
            check_ref(rule.primary_model, f"{base}.primary_model")
            usable_fallbacks = [
                m for i, m in enumerate(rule.fallback_models)
                if check_ref(m, f"{base}.fallback_models[{i}]")
            ]
            has_global_fallback = (
                snapshot.on_exhausted == "global_fallback"
                and any(model_id != rule.primary_model for model_id in usable_global)
            )
            if not usable_fallbacks and not has_global_fallback:
                issues.append(
                    ValidationIssue(
                        code=NO_FALLBACK_AVAILABLE,
                        path=f"{base}.fallback_models",
                        message=(
                            f"Tuyến {rule.task_type}/{rule.difficulty} không có model dự phòng "
                            "khả dụng (cả chuỗi riêng lẫn chuỗi toàn cục)."
                        ),
                    )
                )

        for task_type, present in by_task.items():
            for difficulty in DIFFICULTIES:
                if difficulty not in present:
                    issues.append(
                        ValidationIssue(
                            code=ROUTE_MISSING,
                            path=f"rules[{task_type}/{difficulty}]",
                            message=f"Task '{task_type}' chưa có tuyến cho mức '{difficulty}'.",
                        )
                    )
        for pinned in snapshot.models:
            model = self.store.models.get(pinned.id)
            provider = self.store.providers.get(model.provider_id) if model else None
            if (pinned.catalog_revision and provider and model
                    and not catalog_revision_matches(pinned.catalog_revision, provider, model)):
                issues.append(ValidationIssue(
                    code="CATALOG_REVISION_CHANGED", path=f"models[{pinned.id}]",
                    message="Catalog đã thay đổi. Hãy lưu phiên bản policy mới để cập nhật cấu hình.",
                ))
        return ValidationResult(valid=not issues, issues=issues)

    # ── nội bộ ──
    def _meta(self, policy_id: str) -> PolicyMeta:
        meta = self.store.policies.get(policy_id)
        if meta is None:
            raise not_found("policy")
        return meta

    def _version(self, policy_id: str, version: str | None) -> PolicyVersion:
        meta = self._meta(policy_id)
        key = version or meta.versions[-1]
        if key not in meta.versions:
            raise not_found("phiên bản policy")
        return self.store.versions[key]

    def _add_version(
        self, actor: Actor, meta: PolicyMeta, draft: PolicyDraft, action: str
    ) -> PolicyVersion:
        seq = self.store.next_number("policy_version")
        version = f"policy_v{seq}"
        snapshot = self._build_snapshot(version, draft)
        record = PolicyVersion(
            policy_id=meta.id,
            version=version,
            seq=seq,
            created_by=actor.id,
            created_at=self.store.now(),
            snapshot=snapshot,
        )
        self.store.versions[version] = record
        meta.versions.append(version)
        meta.name = draft.name
        self.store.record_audit(
            actor, action, "routing_policy_version", version,
            after={"policy_id": meta.id, "config_hash": snapshot.config_hash},
        )
        return record.model_copy(deep=True)

    def _build_snapshot(self, version: str, draft: PolicyDraft) -> PolicySnapshot:
        at = self.store.now()
        referenced = {r.primary_model for r in draft.rules}
        for rule in draft.rules:
            referenced.update(rule.fallback_models)
        referenced.update(draft.global_fallback_models)
        if draft.smart_routing is not None:
            referenced.update(draft.smart_routing.allowed_model_ids)
            referenced.update(draft.smart_routing.explicit_fallback_models)

        models: list[ModelSnapshot] = []
        for model_id in sorted(referenced):
            model = self.store.models.get(model_id)
            if model is None:
                continue  # tham chiếu hỏng → validate() báo MODEL_NOT_FOUND
            provider = self.store.providers.get(model.provider_id)
            price = self.catalog.current_price(model, at)
            models.append(
                ModelSnapshot(
                    id=model.id,
                    provider_id=model.provider_id,
                    provider_kind=provider.kind if provider else "external",
                    model_name=model.model_name,
                    price_in=price.price_in if price else None,
                    price_out=price.price_out if price else None,
                    context_limit=model.context_limit,
                    catalog_revision=catalog_revision(provider, model) if provider else None,
                    prices=tuple(
                        SnapshotPrice(**item.model_dump(), id=item.id)
                        for item in sorted(model.prices, key=lambda item: item.effective_from)
                    ),
                )
            )

        body = {
            "version": version,
            "scope": draft.scope or ("application" if draft.application_id else "global"),
            "application_id": draft.application_id,
            "name": draft.name,
            "rules": tuple(draft.rules),
            "smart_routing": draft.smart_routing,
            "constraints": draft.constraints,
            "response_cache": draft.response_cache,
            "uncertain_difficulty": draft.uncertain_difficulty,
            "on_exhausted": draft.on_exhausted,
            "global_fallback_models": tuple(draft.global_fallback_models),
            # Thứ tự khai báo không đổi hành vi nên chuẩn hoá để giữ cùng config_hash.
            "fallback_on": tuple(sorted(draft.fallback_on, key=FALLBACK_ERRORS.index)),
            "injection_action": draft.injection_action,
            "models": tuple(models),
        }
        unsigned = PolicySnapshot.model_construct(config_hash="", **body)
        digest = PolicySnapshot.compute_hash(
            unsigned.model_dump(mode="json", exclude={"config_hash", "version", "name"})
        )
        return PolicySnapshot(config_hash=digest, **body)

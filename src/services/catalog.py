"""Catalog provider/model/giá (F03-01..F03-04).

Chỉ Admin ghi. Audit lưu trạng thái catalog trước và sau, bỏ trường `secret_ref`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime

from src.models.policy import (
    Actor,
    Model,
    ModelCreate,
    ModelPrice,
    ModelPublic,
    ModelUpdate,
    PolicySnapshot,
    PriceInput,
    Provider,
    ProviderCreate,
    ProviderUpdate,
)
from src.services.catalog_verification import CatalogVerifier, verification_error
from src.services.policy_store import (
    PolicyError,
    PolicyStore,
    conflict,
    not_found,
    require_admin,
)
from src.services.provider_credentials import managed_reference, new_credential, seal_key
from src.services.smart_routing.contracts import ModelCapabilityProfile
from src.services.smart_routing.metadata_resolver import ModelMetadataResolver

# Mã lý do một model không phải ứng viên routing.
MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
MODEL_DISABLED = "MODEL_DISABLED"
PROVIDER_DISABLED = "PROVIDER_DISABLED"
MODEL_MISCONFIGURED = "MODEL_MISCONFIGURED"
MODEL_CHAT_UNSUPPORTED = "MODEL_CHAT_UNSUPPORTED"
MODEL_PRICE_MISSING = "MODEL_PRICE_MISSING"
MODEL_OUTPUT_TOKEN_LIMIT_INVALID = "MODEL_OUTPUT_TOKEN_LIMIT_INVALID"
MODEL_NOT_VERIFIED = "MODEL_NOT_VERIFIED"
PROVIDER_NOT_VERIFIED = "PROVIDER_NOT_VERIFIED"
_JEV_METADATA_FIELDS = {"display_name", "description", "metadata_source", "metadata_updated_at"}


def catalog_revision(
    provider: Provider, model: Model, *, prices: Sequence[ModelPrice] | None = None,
) -> str:
    """Hash the catalog for F03, or verify live bindings against F01's pinned prices."""
    return PolicySnapshot.compute_hash(_catalog_revision_payload(provider, model, prices))


def catalog_revision_matches(
    expected: str | None, provider: Provider, model: Model, *, prices: Sequence[ModelPrice] | None = None,
) -> bool:
    payload = _catalog_revision_payload(provider, model, prices)
    if expected == PolicySnapshot.compute_hash(payload):
        return True

    # Migration 023 added these nullable fields. Before Jev, the revision omitted them.
    model_payload = payload["model"]
    if any(model_payload[field] is not None for field in _JEV_METADATA_FIELDS):
        return False
    for field in _JEV_METADATA_FIELDS:
        del model_payload[field]
    return expected == PolicySnapshot.compute_hash(payload)


def _catalog_revision_payload(provider: Provider, model: Model, prices: Sequence[ModelPrice] | None) -> dict:
    price_history = model.prices if prices is None else prices
    return {
        "provider": provider.model_dump(mode="json", exclude={"created_at", "name", "verified_at", "credential_last4"}),
        "model": model.model_dump(mode="json", exclude={"created_at", "prices", "verified_at"}),
        "prices": [
            price.model_dump(mode="json") | {"id": price.id}
            for price in sorted(price_history, key=lambda price: price.effective_from)
        ],
    }

CatalogTransaction = Callable[[bool], AbstractContextManager[PolicyStore]]


class CatalogService:
    """Probe outside catalog transactions and compare the probed records before writing."""

    def __init__(self, transaction: CatalogTransaction, verifier: CatalogVerifier | None = None):
        self._transaction = transaction
        self.verifier = verifier if verifier is not None else CatalogVerifier()

    @classmethod
    def for_store(cls, store: PolicyStore, verifier: CatalogVerifier | None = None) -> CatalogService:
        """Bind catalog access to a shared memory store or an existing policy transaction."""
        @contextmanager
        def transaction(_write: bool) -> Iterator[PolicyStore]:
            with store.lock:
                yield store

        return cls(transaction, verifier)

    def create_provider(self, actor: Actor, data: ProviderCreate) -> Provider:
        require_admin(actor)
        with self._transaction(False) as store:
            self._check_provider_name(store, data.name)
            provider = Provider(id="", created_at=store.now(), **data.model_dump())

        credential = new_credential() if data.api_key else None
        if credential:
            key = data.api_key.get_secret_value()
            provider.secret_ref, cipher = credential
            provider.credential_last4 = key[-4:]
            self.verifier.verify_provider(provider, api_key=key)
        else:
            self.verifier.verify_provider(provider)

        with self._transaction(True) as store:
            self._check_provider_name(store, provider.name)
            provider.id = store.next_id("provider")
            provider.created_at = provider.verified_at = store.now()
            if credential:
                store.new_provider_credentials[provider.secret_ref] = (provider.id, seal_key(provider, key, cipher))
            store.providers[provider.id] = provider
            store.record_audit(
                actor, "provider.create", "provider", provider.id,
                after=provider.model_dump(mode="json", exclude={"secret_ref"}),
            )
            return provider.model_copy(deep=True)

    def update_provider(self, actor: Actor, provider_id: str, data: ProviderUpdate) -> Provider:
        require_admin(actor)
        changes = data.model_dump(exclude_none=True, exclude={"verify"})
        credential = new_credential() if data.api_key else None
        if credential:
            key = data.api_key.get_secret_value()
            ref, cipher = credential
            changes.update(secret_ref=ref, credential_last4=key[-4:])
        with self._transaction(False) as store:
            current = self._provider(store, provider_id).model_copy(deep=True)
            updated = current.model_copy(update=changes)
            self._check_provider_name(store, updated.name, provider_id)
            self._check_credential_change(store, current, updated, replacing_key=bool(credential))
        verify = data.verify or self._binding_changed(current, updated)
        if credential:
            self.verifier.verify_provider(updated, api_key=key)
        elif verify:
            self.verifier.verify_provider(updated)

        with self._transaction(True) as store:
            latest = store.providers.get(provider_id)
            if latest is None or (verify and latest != current):
                raise self._catalog_changed()
            updated = latest.model_copy(update=changes)
            if not verify and self._binding_changed(latest, updated):
                raise self._catalog_changed()
            self._check_provider_name(store, updated.name, provider_id)
            self._check_credential_change(store, latest, updated, replacing_key=bool(credential))
            if verify:
                updated.verified_at = store.now()
                self._reset_provider_models(store, actor, provider_id)
            if credential:
                store.new_provider_credentials[updated.secret_ref] = (updated.id, seal_key(updated, key, cipher))
            store.providers[provider_id] = updated
            store.record_audit(
                actor, "provider.update", "provider", provider_id,
                before=latest.model_dump(mode="json", exclude={"secret_ref"}),
                after=updated.model_dump(mode="json", exclude={"secret_ref"}),
            )
            return updated.model_copy(deep=True)

    def list_providers(self, actor: Actor) -> list[Provider]:
        require_admin(actor)
        with self._transaction(False) as store:
            return [p.model_copy(deep=True) for p in store.providers.values()]

    def available_model_ids(self, actor: Actor, provider_id: str) -> list[str]:
        require_admin(actor)
        with self._transaction(False) as store:
            provider = self._provider(store, provider_id).model_copy(deep=True)
        self._require_verified_provider(provider)
        return self.verifier.available_model_ids(provider)

    def create_model(self, actor: Actor, data: ModelCreate) -> Model:
        require_admin(actor)
        resolver = ModelMetadataResolver()
        enriched = resolver.enrich_catalog_fields(
            data.model_name,
            existing_capabilities=dict(data.capabilities),
            existing_context_limit=data.context_limit,
            existing_display_name=data.display_name,
            existing_description=data.description,
        )
        with self._transaction(False) as store:
            provider = self._provider(store, data.provider_id).model_copy(deep=True)
            self._check_model_name(store, data.provider_id, data.model_name)
            at = store.now()
            model = Model(
                id="",
                provider_id=data.provider_id,
                model_name=data.model_name,
                display_name=enriched["display_name"],
                description=enriched["description"],
                enabled=data.enabled,
                context_limit=enriched["context_limit"],
                capabilities=enriched["capabilities"],
                prices=[self._price_row(data.price, at)] if data.price else [],
                created_at=at,
                metadata_source=enriched["metadata_source"],
                metadata_updated_at=enriched["metadata_updated_at"],
            )

        self._probe_model(provider, model)

        with self._transaction(True) as store:
            if store.providers.get(provider.id) != provider:
                raise self._catalog_changed()
            self._check_model_name(store, data.provider_id, data.model_name)
            model.id = store.next_id("model")
            model.created_at = model.verified_at = store.now()
            store.models[model.id] = model
            store.record_audit(actor, "model.create", "model", model.id, after=model.model_dump(mode="json"))
            return model.model_copy(deep=True)

    def get_model_name(self, actor: Actor, model_id: str) -> str:
        require_admin(actor)
        with self._transaction(False) as store:
            return self._model(store, model_id).model_name

    def refresh_model_metadata(
        self,
        actor: Actor,
        model_id: str,
        *,
        external_override: dict | None = None,
    ) -> tuple[Model, ModelCapabilityProfile | None]:
        require_admin(actor)
        resolver = ModelMetadataResolver()
        with self._transaction(True) as store:
            current = self._model(store, model_id)
            enriched = resolver.enrich_catalog_fields(
                current.model_name,
                existing_capabilities=dict(current.capabilities),
                existing_context_limit=current.context_limit,
                existing_display_name=current.display_name,
                existing_description=current.description,
                external_override=external_override,
            )
            updated = current.model_copy(update=enriched, deep=True)
            saved = self._save_model_update(store, actor, current, updated)
            provider = store.providers.get(saved.provider_id)
        profile = resolver.resolve_profile(saved, provider) if provider is not None else None
        return saved, profile

    def update_model(self, actor: Actor, model_id: str, data: ModelUpdate) -> Model:
        require_admin(actor)
        if not data.verify:
            with self._transaction(True) as store:
                current = self._model(store, model_id)
                updated = self._updated_model(current, data, store.now())
                if (updated.context_limit != current.context_limit
                    or updated.capabilities.get("max_output_tokens") != current.capabilities.get("max_output_tokens")
                    or updated.supports_chat != current.supports_chat):
                    updated.verified_at = None
                return self._save_model_update(store, actor, current, updated)

        with self._transaction(False) as store:
            current = self._model(store, model_id).model_copy(deep=True)
            provider = self._provider(store, current.provider_id).model_copy(deep=True)
            updated = self._updated_model(current, data, store.now())

        self._probe_model(provider, updated)

        with self._transaction(True) as store:
            if store.models.get(model_id) != current or store.providers.get(provider.id) != provider:
                raise self._catalog_changed()
            updated.verified_at = store.now()
            return self._save_model_update(store, actor, current, updated)

    def list_models(self, actor: Actor) -> list[Model]:
        require_admin(actor)
        with self._transaction(False) as store:
            return [m.model_copy(deep=True) for m in store.models.values()]

    def list_public_models(self) -> list[ModelPublic]:
        """Engineer chỉ thấy model đang là ứng viên routing, không có thông tin cấu hình."""
        with self._transaction(False) as store:
            now = store.now()
            out = []
            for model in store.models.values():
                if self._model_issue(store, model.id, now):
                    continue
                price = self.current_price(model, now)
                out.append(
                    ModelPublic(
                        id=model.id,
                        provider=store.providers[model.provider_id].name,
                        model_name=model.model_name,
                        context_limit=model.context_limit,
                        capabilities=dict(model.capabilities),
                        price_in=price.price_in if price else None,
                        price_out=price.price_out if price else None,
                    )
                )
            return out

    @staticmethod
    def current_price(model: Model, at: datetime) -> ModelPrice | None:
        eligible = [p for p in model.prices if p.effective_from <= at]
        return max(eligible, key=lambda p: p.effective_from) if eligible else None

    def model_issue(
        self, model_id: str, at: datetime | None = None, *, require_verification: bool = False,
    ) -> str | None:
        with self._transaction(False) as store:
            return self._model_issue(store, model_id, at or store.now(), require_verification=require_verification)

    def _model_issue(
        self, store: PolicyStore, model_id: str, at: datetime, *, require_verification: bool = False,
    ) -> str | None:
        model = store.models.get(model_id)
        if model is None:
            return MODEL_NOT_FOUND
        if not model.supports_chat:
            return MODEL_CHAT_UNSUPPORTED
        if not model.enabled:
            return MODEL_DISABLED
        if "max_output_tokens" in model.capabilities:
            limit = model.capabilities["max_output_tokens"]
            if type(limit) is not int or limit <= 0:
                return MODEL_OUTPUT_TOKEN_LIMIT_INVALID
        provider = store.providers.get(model.provider_id)
        if provider is None or provider.status != "active":
            return PROVIDER_DISABLED
        if not provider.secret_ref:
            return MODEL_MISCONFIGURED
        price = self.current_price(model, at)
        if price is None or price.price_in is None or price.price_out is None:
            return MODEL_PRICE_MISSING
        if require_verification:
            if provider.verified_at is None:
                return PROVIDER_NOT_VERIFIED
            if model.verified_at is None:
                return MODEL_NOT_VERIFIED
        return None

    def routing_candidates(self, at: datetime | None = None) -> list[str]:
        with self._transaction(False) as store:
            at = at or store.now()
            return [mid for mid in store.models if self._model_issue(store, mid, at) is None]

    @staticmethod
    def _provider(store: PolicyStore, provider_id: str) -> Provider:
        provider = store.providers.get(provider_id)
        if provider is None:
            raise not_found("provider")
        return provider

    @staticmethod
    def _model(store: PolicyStore, model_id: str) -> Model:
        model = store.models.get(model_id)
        if model is None:
            raise not_found("model")
        return model

    @staticmethod
    def _binding_changed(current: Provider, updated: Provider) -> bool:
        return (current.base_url, current.secret_ref) != (updated.base_url, updated.secret_ref)

    @classmethod
    def _check_credential_change(
        cls, store: PolicyStore, current: Provider, updated: Provider, *, replacing_key: bool,
    ) -> None:
        if not cls._binding_changed(current, updated):
            return
        if managed_reference(current.secret_ref) and not replacing_key:
            raise conflict("PROVIDER_KEY_REQUIRED", "Cần nhập API key mới khi đổi kết nối provider.")
        versions = (*store.app_active_versions.values(), store.active_version)
        if any(version in store.versions and any(
            model.provider_id == current.id for model in store.versions[version].snapshot.models
        ) for version in versions):
            raise conflict("PROVIDER_ACTIVE", "Provider đang được policy active sử dụng. Tạo kết nối ứng viên để đổi key.")

    @staticmethod
    def _check_provider_name(store: PolicyStore, name: str, provider_id: str | None = None) -> None:
        if any(provider.name == name and provider.id != provider_id for provider in store.providers.values()):
            raise conflict("DUPLICATE_PROVIDER", "Tên provider đã tồn tại.")

    @staticmethod
    def _check_model_name(store: PolicyStore, provider_id: str, model_name: str) -> None:
        if any(model.provider_id == provider_id and model.model_name == model_name for model in store.models.values()):
            raise conflict("DUPLICATE_MODEL", "Model đã tồn tại trong provider này.")

    @staticmethod
    def _catalog_changed() -> PolicyError:
        return conflict(
            "CATALOG_CHANGED_DURING_VERIFICATION", "Catalog đã thay đổi. Xem lại cấu hình rồi thử lại.",
            retryable=True,
        )

    def _updated_model(self, current: Model, data: ModelUpdate, at: datetime) -> Model:
        changes = data.model_dump(exclude_none=True, exclude={"price", "verify"})
        if "context_limit" in data.model_fields_set:
            changes["context_limit"] = data.context_limit
        updated = current.model_copy(update=changes, deep=True)
        if data.price:
            row = self._price_row(data.price, at)
            if any(p.effective_from == row.effective_from for p in updated.prices):
                raise conflict("DUPLICATE_PRICE", "Đã có giá với cùng thời điểm hiệu lực.")
            updated.prices.append(row)
            updated.prices.sort(key=lambda price: price.effective_from)
        return updated

    @staticmethod
    def _save_model_update(store: PolicyStore, actor: Actor, current: Model, updated: Model) -> Model:
        store.models[updated.id] = updated
        store.record_audit(
            actor, "model.update", "model", updated.id,
            before=current.model_dump(mode="json"), after=updated.model_dump(mode="json"),
        )
        return updated.model_copy(deep=True)

    def _probe_model(self, provider: Provider, model: Model) -> None:
        if not model.supports_chat:
            raise verification_error(MODEL_CHAT_UNSUPPORTED, "capabilities.chat")
        self._require_verified_provider(provider)
        self.verifier.verify_model(provider, model)

    @staticmethod
    def _require_verified_provider(provider: Provider) -> None:
        if provider.verified_at is None or provider.status != "active":
            raise verification_error(PROVIDER_NOT_VERIFIED, "provider_id")

    @staticmethod
    def _reset_provider_models(store: PolicyStore, actor: Actor, provider_id: str) -> None:
        for model_id, model in store.models.items():
            if model.provider_id != provider_id or model.verified_at is None:
                continue
            store.models[model_id] = model.model_copy(update={"verified_at": None})
            store.record_audit(
                actor, "model.verification_reset", "model", model_id,
                before={"verified_at": model.verified_at.isoformat()}, after={"verified_at": None},
            )

    @staticmethod
    def _price_row(price: PriceInput, at: datetime) -> ModelPrice:
        return ModelPrice(
            price_in=price.price_in,
            price_out=price.price_out,
            effective_from=price.effective_from or at,
        )


__all__ = ["CatalogService", "PolicyError"]

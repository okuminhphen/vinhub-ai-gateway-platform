"""Catalog provider/model/giá (F03-01..F03-04).

Chỉ Admin ghi. Audit lưu trạng thái catalog trước và sau, bỏ trường `secret_ref`.
"""

from __future__ import annotations

from collections.abc import Sequence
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

# Mã lý do một model không phải ứng viên routing.
MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
MODEL_DISABLED = "MODEL_DISABLED"
PROVIDER_DISABLED = "PROVIDER_DISABLED"
MODEL_MISCONFIGURED = "MODEL_MISCONFIGURED"
MODEL_PRICE_MISSING = "MODEL_PRICE_MISSING"
MODEL_OUTPUT_TOKEN_LIMIT_INVALID = "MODEL_OUTPUT_TOKEN_LIMIT_INVALID"
MODEL_NOT_VERIFIED = "MODEL_NOT_VERIFIED"
PROVIDER_NOT_VERIFIED = "PROVIDER_NOT_VERIFIED"


def catalog_revision(
    provider: Provider, model: Model, *, prices: Sequence[ModelPrice] | None = None,
) -> str:
    """Hash the catalog for F03, or verify live bindings against F01's pinned prices."""
    price_history = model.prices if prices is None else prices
    return PolicySnapshot.compute_hash({
        "provider": provider.model_dump(mode="json", exclude={"created_at", "name", "verified_at"}),
        "model": model.model_dump(mode="json", exclude={"created_at", "prices", "verified_at"}),
        "prices": [
            price.model_dump(mode="json") | {"id": price.id}
            for price in sorted(price_history, key=lambda price: price.effective_from)
        ],
    })


class CatalogService:
    def __init__(self, store: PolicyStore, verifier: CatalogVerifier | None = None):
        self.store = store
        self.verifier = verifier if verifier is not None else CatalogVerifier()

    # ── provider ──
    def create_provider(self, actor: Actor, data: ProviderCreate) -> Provider:
        require_admin(actor)
        with self.store.lock:
            if any(p.name == data.name for p in self.store.providers.values()):
                raise conflict("DUPLICATE_PROVIDER", "Tên provider đã tồn tại.")
            provider = Provider(
                id=self.store.next_id("provider"),
                created_at=self.store.now(),
                **data.model_dump(),
            )
            self.verifier.verify_provider(provider)
            provider.verified_at = self.store.now()
            self.store.providers[provider.id] = provider
            self.store.record_audit(
                actor, "provider.create", "provider", provider.id,
                after=provider.model_dump(mode="json", exclude={"secret_ref"}),
            )
            return provider.model_copy(deep=True)

    def update_provider(self, actor: Actor, provider_id: str, data: ProviderUpdate) -> Provider:
        require_admin(actor)
        with self.store.lock:
            current = self._provider(provider_id)
            changes = data.model_dump(exclude_none=True, exclude={"verify"})
            new_name = changes.get("name")
            if new_name and any(
                p.name == new_name and p.id != provider_id for p in self.store.providers.values()
            ):
                raise conflict("DUPLICATE_PROVIDER", "Tên provider đã tồn tại.")
            updated = current.model_copy(update=changes)
            binding_changed = (updated.base_url, updated.secret_ref) != (current.base_url, current.secret_ref)
            if binding_changed or data.verify:
                self.verifier.verify_provider(updated)
                updated.verified_at = self.store.now()
                self._reset_provider_models(actor, provider_id)
            self.store.providers[provider_id] = updated
            self.store.record_audit(
                actor, "provider.update", "provider", provider_id,
                before=current.model_dump(mode="json", exclude={"secret_ref"}),
                after=updated.model_dump(mode="json", exclude={"secret_ref"}),
            )
            return updated.model_copy(deep=True)

    def list_providers(self, actor: Actor) -> list[Provider]:
        require_admin(actor)
        with self.store.lock:
            return [p.model_copy(deep=True) for p in self.store.providers.values()]

    # ── model ──
    def create_model(self, actor: Actor, data: ModelCreate) -> Model:
        require_admin(actor)
        with self.store.lock:
            provider = self._provider(data.provider_id)
            if any(
                m.provider_id == data.provider_id and m.model_name == data.model_name
                for m in self.store.models.values()
            ):
                raise conflict("DUPLICATE_MODEL", "Model đã tồn tại trong provider này.")
            model = Model(
                id=self.store.next_id("model"),
                provider_id=data.provider_id,
                model_name=data.model_name,
                enabled=data.enabled,
                context_limit=data.context_limit,
                capabilities=dict(data.capabilities),
                prices=[],
                created_at=self.store.now(),
            )
            if data.price:
                model.prices.append(self._price_row(data.price))
            self._verify_model(provider, model)
            self.store.models[model.id] = model
            self.store.record_audit(
                actor, "model.create", "model", model.id, after=model.model_dump(mode="json")
            )
            return model.model_copy(deep=True)

    def update_model(self, actor: Actor, model_id: str, data: ModelUpdate) -> Model:
        require_admin(actor)
        with self.store.lock:
            current = self._model(model_id)
            before = current.model_dump(mode="json")
            updated = current.model_copy(deep=True)
            changes = data.model_dump(exclude_none=True, exclude={"price", "verify"})
            if "context_limit" in data.model_fields_set:
                changes["context_limit"] = data.context_limit
            for key, value in changes.items():
                setattr(updated, key, value)
            if data.price:
                row = self._price_row(data.price)
                if any(p.effective_from == row.effective_from for p in updated.prices):
                    raise conflict("DUPLICATE_PRICE", "Đã có giá với cùng thời điểm hiệu lực.")
                updated.prices.append(row)
                updated.prices.sort(key=lambda price: price.effective_from)
            if data.verify:
                self._verify_model(self._provider(updated.provider_id), updated)
            elif (updated.context_limit != current.context_limit or
                  updated.capabilities.get("max_output_tokens") != current.capabilities.get("max_output_tokens")):
                updated.verified_at = None
            self.store.models[model_id] = updated
            self.store.record_audit(
                actor, "model.update", "model", model_id,
                before=before, after=updated.model_dump(mode="json"),
            )
            return updated.model_copy(deep=True)

    def list_models(self, actor: Actor) -> list[Model]:
        require_admin(actor)
        with self.store.lock:
            return [m.model_copy(deep=True) for m in self.store.models.values()]

    def list_public_models(self) -> list[ModelPublic]:
        """Engineer chỉ thấy model đang là ứng viên routing, không có thông tin cấu hình."""
        now = self.store.now()
        with self.store.lock:
            out = []
            for model in self.store.models.values():
                if self.model_issue(model.id, now):
                    continue
                price = self.current_price(model, now)
                out.append(
                    ModelPublic(
                        id=model.id,
                        provider=self.store.providers[model.provider_id].name,
                        model_name=model.model_name,
                        context_limit=model.context_limit,
                        capabilities=dict(model.capabilities),
                        price_in=price.price_in if price else None,
                        price_out=price.price_out if price else None,
                    )
                )
            return out

    # ── ứng viên routing ──
    @staticmethod
    def current_price(model: Model, at: datetime) -> ModelPrice | None:
        eligible = [p for p in model.prices if p.effective_from <= at]
        return max(eligible, key=lambda p: p.effective_from) if eligible else None

    def model_issue(
        self, model_id: str, at: datetime | None = None, *, require_verification: bool = False,
    ) -> str | None:
        """None nếu model là ứng viên routing hợp lệ, ngược lại mã lý do."""
        at = at or self.store.now()
        with self.store.lock:
            model = self.store.models.get(model_id)
            if model is None:
                return MODEL_NOT_FOUND
            if not model.enabled:
                return MODEL_DISABLED
            if "max_output_tokens" in model.capabilities:
                limit = model.capabilities["max_output_tokens"]
                if type(limit) is not int or limit <= 0:
                    return MODEL_OUTPUT_TOKEN_LIMIT_INVALID
            provider = self.store.providers.get(model.provider_id)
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
        at = at or self.store.now()
        with self.store.lock:
            return [mid for mid in self.store.models if self.model_issue(mid, at) is None]

    # ── nội bộ ──
    def _provider(self, provider_id: str) -> Provider:
        provider = self.store.providers.get(provider_id)
        if provider is None:
            raise not_found("provider")
        return provider

    def _model(self, model_id: str) -> Model:
        model = self.store.models.get(model_id)
        if model is None:
            raise not_found("model")
        return model

    def _verify_model(self, provider: Provider, model: Model) -> None:
        if provider.verified_at is None or provider.status != "active":
            raise verification_error(PROVIDER_NOT_VERIFIED, "provider_id")
        self.verifier.verify_model(provider, model)
        model.verified_at = self.store.now()

    def _reset_provider_models(self, actor: Actor, provider_id: str) -> None:
        for model_id, model in self.store.models.items():
            if model.provider_id != provider_id or model.verified_at is None:
                continue
            self.store.models[model_id] = model.model_copy(update={"verified_at": None})
            self.store.record_audit(
                actor, "model.verification_reset", "model", model_id,
                before={"verified_at": model.verified_at.isoformat()}, after={"verified_at": None},
            )

    def _price_row(self, price: PriceInput) -> ModelPrice:
        return ModelPrice(
            price_in=price.price_in,
            price_out=price.price_out,
            effective_from=price.effective_from or self.store.now(),
        )


__all__ = ["CatalogService", "PolicyError"]

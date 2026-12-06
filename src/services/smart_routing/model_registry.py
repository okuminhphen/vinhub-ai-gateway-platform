"""Dynamic Model Registry (Section 5 & Section 7).

Discovers enabled models and their normalized capability profiles directly from
the backing catalog store (in-memory or PostgreSQL). Adding or disabling a model
takes effect immediately with zero routing code changes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from datetime import datetime
from typing import TYPE_CHECKING

from src.services.smart_routing.contracts import ModelCapabilityProfile, ModelPerformanceInfo
from src.services.smart_routing.metadata_resolver import ModelMetadataResolver

if TYPE_CHECKING:
    from src.services.policy_store import PolicyStore


class DynamicModelRegistry:
    def __init__(
        self,
        store: PolicyStore | None = None,
        *,
        store_factory: Callable[[], AbstractContextManager[PolicyStore]] | None = None,
        resolver: ModelMetadataResolver | None = None,
        performance_by_model: Mapping[str, ModelPerformanceInfo] | None = None,
    ):
        if store is None and store_factory is None:
            raise ValueError("Either store or store_factory must be provided")
        self.store = store
        self._store_factory = store_factory
        self.resolver = resolver or ModelMetadataResolver()
        self.performance_by_model = dict(performance_by_model or {})

    @classmethod
    def for_postgres(
        cls,
        database_url: str,
        *,
        resolver: ModelMetadataResolver | None = None,
    ) -> DynamicModelRegistry:
        """Create a registry that discovers models dynamically from PostgreSQL."""
        from src.services.postgres_policy_store import policy_transaction

        return cls(
            store_factory=lambda: policy_transaction(database_url, write=False),
            resolver=resolver,
        )

    def _open_store(self) -> AbstractContextManager[PolicyStore]:
        if self._store_factory is not None:
            return self._store_factory()
        assert self.store is not None
        return nullcontext(self.store)

    def list_profiles(
        self,
        *,
        include_disabled: bool = False,
        at: datetime | None = None,
    ) -> list[ModelCapabilityProfile]:
        profiles: list[ModelCapabilityProfile] = []
        with self._open_store() as store:
            with store.lock:
                for model in store.models.values():
                    provider = store.providers.get(model.provider_id)
                    if provider is None:
                        continue
                    profile = self.resolver.resolve_profile(
                        model,
                        provider,
                        at=at,
                        performance=self.performance_by_model.get(model.id),
                    )
                    if include_disabled or profile.status == "available":
                        profiles.append(profile)
        return profiles

    def get_profile(self, model_id: str, *, at: datetime | None = None) -> ModelCapabilityProfile | None:
        with self._open_store() as store:
            with store.lock:
                model = store.models.get(model_id)
                if model is None:
                    return None
                provider = store.providers.get(model.provider_id)
                if provider is None:
                    return None
                return self.resolver.resolve_profile(
                    model,
                    provider,
                    at=at,
                    performance=self.performance_by_model.get(model.id),
                )

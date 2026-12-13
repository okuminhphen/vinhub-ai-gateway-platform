"""Offline catalog services for tests of F03 persistence and routing."""

from unittest.mock import patch

from src.api.admin_policy import get_catalog_verifier
from src.models.policy import Model, PolicySnapshot, Provider
from src.services.catalog_verification import CatalogVerifier

SUCCESS_FIXTURE_APP = "tests.fixtures.f03_catalog:success_fixture_app"


def pre_jev_catalog_revision(provider: Provider, model: Model) -> str:
    return PolicySnapshot.compute_hash({
        "provider": provider.model_dump(mode="json", exclude={"created_at", "name", "verified_at", "credential_last4"}),
        "model": model.model_dump(mode="json", include={
            "id", "provider_id", "model_name", "enabled", "context_limit", "capabilities",
        }),
        "prices": [
            price.model_dump(mode="json") | {"id": price.id}
            for price in sorted(model.prices, key=lambda price: price.effective_from)
        ],
    })


class SuccessfulCatalogVerifier(CatalogVerifier):
    def verify_provider(self, provider: Provider) -> None:
        pass

    def verify_model(self, provider: Provider, model: Model) -> None:
        pass


def successful_verifier() -> CatalogVerifier:
    return SuccessfulCatalogVerifier()


def success_fixture_app():
    from src.main import app

    app.dependency_overrides[get_catalog_verifier] = successful_verifier
    # This factory runs in a dedicated subprocess. Its synthetic models have no LiteLLM metadata.
    patch("src.services.smart_routing.metadata_resolver._lookup_litellm_metadata", return_value=None).start()
    return app

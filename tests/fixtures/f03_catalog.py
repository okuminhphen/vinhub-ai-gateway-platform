"""Offline verification for tests whose subject is elsewhere in the F03 stack."""

from src.api.admin_policy import get_catalog_verifier
from src.models.policy import Model, Provider
from src.services.catalog_verification import CatalogVerifier

SUCCESS_FIXTURE_APP = "tests.fixtures.f03_catalog:success_fixture_app"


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
    return app

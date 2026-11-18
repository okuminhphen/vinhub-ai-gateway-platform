"""Loopback-only F05 API harness. Explicit fixture credentials never reach main auth."""

from typing import Annotated

from fastapi import FastAPI, Header
from fastapi.middleware.cors import CORSMiddleware

from src.api.evaluations import EvaluationIdentity, EvaluationSources, app_router, get_caller, router
from src.services.observability_access import CallerContext
from tests.fixtures.f05.runtime import build_runtime


def create_preview(*, scenario="pass"):
    # Independent app avoids mutating deployment auth or global dependency overrides.
    app = FastAPI(title="F05 fixture API preview")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:3015", "http://localhost:3015"],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )
    app.include_router(router, prefix="/api/v1")
    app.include_router(app_router, prefix="/api/v1")
    runtime = build_runtime(scenario=scenario)
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner, auto_work=True)
    app.state.fixture_runtime = runtime

    def fixture_caller(authorization: Annotated[str | None, Header()] = None):
        if authorization == "Bearer f05-preview-admin":
            return EvaluationIdentity("fixture_admin", CallerContext(role="platform_admin"))
        if authorization == "Bearer f05-preview-engineer":
            return EvaluationIdentity("fixture_engineer", CallerContext(role="ai_engineer", application_ids={"app_001"}))
        return None

    app.dependency_overrides[get_caller] = fixture_caller
    return app


if __name__ == "__main__":
    from argparse import ArgumentParser

    import uvicorn

    parser = ArgumentParser(description="Serve the F05 offline preview API")
    parser.add_argument("--scenario", choices=("pass", "fail", "insufficient_data"), default="pass")
    uvicorn.run(create_preview(scenario=parser.parse_args().scenario), host="127.0.0.1", port=8015)

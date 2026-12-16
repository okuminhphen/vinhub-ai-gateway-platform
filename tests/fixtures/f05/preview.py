"""Loopback-only F05 API harness. Explicit fixture credentials never reach main auth."""

from typing import Annotated

from fastapi import FastAPI, Header
from fastapi.middleware.cors import CORSMiddleware

from src.applications.api import router as f02_router
from src.applications.deps import get_store
from src.applications.service import seed_store
from src.core.errors import install_error_handlers
from src.evaluation.api import EvaluationIdentity, EvaluationSources, app_router, get_caller, router
from src.observability.access import CallerContext
from tests.fixtures.f05.runtime import build_runtime


def create_preview(*, scenario="pass", with_f02=False):
    # Independent app avoids mutating deployment auth or global dependency overrides.
    app = FastAPI(title="F05 fixture API preview")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            f"http://{host}:{3016 if with_f02 else 3015}" for host in ("127.0.0.1", "localhost")
        ],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )
    app.include_router(router, prefix="/api/v1")
    app.include_router(app_router, prefix="/api/v1")
    if with_f02:
        store = seed_store()
        install_error_handlers(app)
        app.include_router(f02_router, prefix="/api/v1")
        app.dependency_overrides[get_store] = lambda: store
        app.state.fixture_store = store
        runtime = build_runtime(scenario=scenario, app_ids=tuple(store.apps))
    else:
        runtime = build_runtime(scenario=scenario)
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner, auto_work=True)
    app.state.fixture_runtime = runtime

    def fixture_caller(authorization: Annotated[str | None, Header()] = None):
        if authorization == "Bearer f05-preview-admin":
            return EvaluationIdentity("fixture_admin", CallerContext(role="platform_admin"))
        if authorization == "Bearer f05-preview-engineer":
            return EvaluationIdentity("fixture_engineer", CallerContext(role="ai_engineer", application_ids={"app_001"}))
        return None

    if not with_f02:
        app.dependency_overrides[get_caller] = fixture_caller
    return app


if __name__ == "__main__":
    from argparse import ArgumentParser

    import uvicorn

    parser = ArgumentParser(description="Serve the F05 offline preview API")
    parser.add_argument("--scenario", choices=("pass", "fail", "insufficient_data"), default="pass")
    parser.add_argument("--with-f02", action="store_true", help="Authenticate through F02 sign-in")
    args = parser.parse_args()
    uvicorn.run(
        create_preview(scenario=args.scenario, with_f02=args.with_f02),
        host="127.0.0.1", port=8016 if args.with_f02 else 8015,
    )

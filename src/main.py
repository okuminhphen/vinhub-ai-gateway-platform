from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.admin_policy import policy_error_handler
from src.api.admin_policy import router as policy_router
from src.api.errors import install_error_handlers
from src.api.evaluations import app_router as evaluation_app_router
from src.api.evaluations import router as evaluations_router
from src.api.f02_routes import router as f02_router
from src.api.gateway import router as gateway_router
from src.api.observability import router as observability_router
from src.api.routes import router
from src.config import get_settings
from src.services.policy_store import PolicyError


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    print(f"Starting {settings.app_name} in {settings.app_env} mode")
    yield
    print("Shutting down...")


app = FastAPI(
    title="AI20K Agent",
    description="AI Agent built with LangGraph",
    version="1.0.0",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

install_error_handlers(app)
app.include_router(router, prefix="/api/v1")
app.include_router(f02_router, prefix="/api/v1")
app.include_router(policy_router, prefix="/api/v1")
app.add_exception_handler(PolicyError, policy_error_handler)
app.include_router(observability_router, prefix="/api/v1")
app.include_router(evaluations_router, prefix="/api/v1")
app.include_router(evaluation_app_router, prefix="/api/v1")
app.include_router(gateway_router)


@app.get("/health")
async def health():
    return {"status": "ok", "env": settings.app_env}

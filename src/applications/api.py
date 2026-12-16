"""F02 — Auth và Application (Contracts 3.1). Key và Playground bổ sung ở các task sau."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from src.applications.audit import audit_event
from src.applications.auth import create_token, hash_password, verify_password
from src.applications.deps import get_current_user, get_store, require_app
from src.applications.login_guard import LoginGuard
from src.applications.playground import RoutingError, RoutingPort, get_routing_port
from src.applications.service import ApplicationNameConflictError, ApplicationStore
from src.core.config import get_settings
from src.core.errors import ApiError, error_response
from src.gateway.api import RateLimitExceededError, enforce_rate_limit
from src.gateway.service import Gateway
from src.models.f02 import (
    ApplicationCreate,
    ApplicationOut,
    ApplicationUpdate,
    CallerContext,
    KeyCreate,
    KeyCreated,
    KeyOut,
    LoginRequest,
    LoginResponse,
    MeResponse,
    PlaygroundModels,
    PlaygroundRequest,
    PlaygroundRunRequest,
    User,
    utcnow,
)

router = APIRouter()


def _app_out(app) -> ApplicationOut:
    return ApplicationOut(**app.model_dump(include=set(ApplicationOut.model_fields)))


_dummy_password_hash: str | None = None


def _verify_or_burn(password: str, user: User | None) -> bool:
    """Luôn chạy scrypt, kể cả khi không có user, để thời gian phản hồi không lộ email tồn tại."""
    global _dummy_password_hash
    if user is not None:
        return verify_password(password, user.password_hash)
    if _dummy_password_hash is None:
        _dummy_password_hash = hash_password("p135-login-timing-equalizer")
    verify_password(password, _dummy_password_hash)
    return False


def get_login_guard(request: Request) -> LoginGuard:
    guard = getattr(request.app.state, "login_guard", None)
    if guard is None:
        guard = LoginGuard.from_settings(get_settings())
        request.app.state.login_guard = guard
    return guard


def client_ip(request: Request) -> str:
    if get_settings().auth_trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


@router.post("/auth/login", response_model=LoginResponse)
async def login(
    body: LoginRequest, request: Request, store: ApplicationStore = Depends(get_store),
) -> LoginResponse:
    guard = get_login_guard(request)
    retry_after = await guard.admit(client_ip(request), body.email)
    if retry_after is not None:
        raise ApiError(
            429, "RATE_LIMIT_EXCEEDED", "Too many login attempts; retry later",
            headers={"Retry-After": str(retry_after)},
        )
    user = await run_in_threadpool(store.find_user_by_email, body.email)
    valid = await run_in_threadpool(_verify_or_burn, body.password, user)
    # Cùng một lỗi cho email sai, mật khẩu sai và tài khoản bị khoá
    if not valid or user is None or user.status != "active":
        await guard.failed(body.email)
        raise ApiError(401)
    await guard.succeeded(body.email)
    settings = get_settings()
    ttl = settings.auth_token_ttl_minutes * 60
    token = create_token(user.id, settings.auth_secret, ttl, version=user.token_version)
    return LoginResponse(access_token=token, expires_in=ttl)


@router.post("/auth/logout", status_code=204)
async def logout(user: User = Depends(get_current_user), store: ApplicationStore = Depends(get_store)) -> Response:
    """Thu hồi mọi access token đang có của user (mọi thiết bị)."""
    await run_in_threadpool(store.revoke_sessions, user.id)
    return Response(status_code=204)


@router.get("/auth/me", response_model=MeResponse)
async def me(user: User = Depends(get_current_user)) -> MeResponse:
    return MeResponse(id=user.id, email=user.email, role=user.role)


@router.get("/applications", response_model=list[ApplicationOut])
def list_applications(user: User = Depends(get_current_user), store: ApplicationStore = Depends(get_store)):
    return [_app_out(a) for a in store.list_apps(user)]


@router.post("/applications", response_model=ApplicationOut, status_code=201)
def create_application(
    body: ApplicationCreate, user: User = Depends(get_current_user), store: ApplicationStore = Depends(get_store)
):
    if store.name_taken(body.name, user.id):
        raise ApiError(409, message="Application name already exists")
    try:
        app = store.create_app(
            user, body.name, body.description,
            allow_external_egress=get_settings().f02_default_external_egress,
        )
    except ApplicationNameConflictError:
        raise ApiError(409, message="Application name already exists") from None
    store.record_audit(audit_event(
        user, "application.create", "application", app.id,
        application_id=app.id,
        details={"name": app.name, "allow_external_egress": app.allow_external_egress},
    ))
    return _app_out(app)


@router.get("/applications/{app_id}", response_model=ApplicationOut)
def get_application(app_id: str, user: User = Depends(get_current_user), store: ApplicationStore = Depends(get_store)):
    return _app_out(require_app(app_id, "read", user, store))


@router.patch("/applications/{app_id}", response_model=ApplicationOut)
def update_application(
    app_id: str,
    body: ApplicationUpdate,
    user: User = Depends(get_current_user),
    store: ApplicationStore = Depends(get_store),
):
    app = require_app(app_id, "manage", user, store)
    if body.allow_external_egress is not None and user.role != "platform_admin":
        raise ApiError(403, "FORBIDDEN", "Only Platform Admin can change external egress permission")
    if body.name is not None and store.name_taken(body.name, app.owner_id, exclude_id=app.id):
        raise ApiError(409, message="Application name already exists")
    try:
        updated = store.update_app(
            app, name=body.name, description=body.description, status=body.status,
            allow_external_egress=body.allow_external_egress,
        )
    except ApplicationNameConflictError:
        raise ApiError(409, message="Application name already exists") from None
    _audit_app_update(store, user, app, updated)
    return _app_out(updated)


def _audit_app_update(store: ApplicationStore, user: User, before, after) -> None:
    """Đổi tên/mô tả là application.update; đổi trạng thái là application.disable hoặc application.enable."""
    fields = [name for name in ("name", "description") if getattr(before, name) != getattr(after, name)]
    if fields:
        store.record_audit(audit_event(user, "application.update", "application", after.id,
                                       application_id=after.id, details={"fields": fields}))
    if before.status != after.status:
        action = "application.disable" if after.status == "disabled" else "application.enable"
        store.record_audit(audit_event(user, action, "application", after.id, application_id=after.id))
    if before.allow_external_egress != after.allow_external_egress:
        store.record_audit(audit_event(
            user, "application.egress_updated", "application", after.id,
            application_id=after.id,
            details={"before": before.allow_external_egress, "after": after.allow_external_egress},
        ))


@router.get("/applications/{app_id}/keys", response_model=list[KeyOut])
def list_keys(app_id: str, user: User = Depends(get_current_user), store: ApplicationStore = Depends(get_store)):
    require_app(app_id, "manage", user, store)
    # Chỉ metadata — KeyOut không có trường key/key_hash
    return [KeyOut(**k.model_dump(include=set(KeyOut.model_fields))) for k in store.list_keys(app_id)]


@router.post("/applications/{app_id}/keys", response_model=KeyCreated, status_code=201)
def create_key(
    app_id: str, body: KeyCreate, user: User = Depends(get_current_user), store: ApplicationStore = Depends(get_store)
):
    app = require_app(app_id, "manage", user, store)
    if body.expires_at is not None and body.expires_at <= utcnow():
        raise ApiError(400, message="expires_at must be in the future")
    key, raw = store.create_key(app, body.name, body.expires_at)  # plaintext chỉ có ở response này, không log
    details = {"name": key.name, "expires_at": key.expires_at.isoformat() if key.expires_at else None}
    store.record_audit(audit_event(user, "api_key.create", "api_key", key.id, application_id=app.id, details=details))
    return KeyCreated(
        id=key.id, name=key.name, key=raw, prefix=key.prefix, created_at=key.created_at, expires_at=key.expires_at,
    )


@router.delete("/keys/{key_id}", status_code=204)
def revoke_key(key_id: str, user: User = Depends(get_current_user), store: ApplicationStore = Depends(get_store)):
    key = store.get_key(key_id)
    if key is None:
        raise ApiError(404)
    # Tra app của key trước, rồi mới kiểm tra quyền trên app đó
    require_app(key.application_id, "manage", user, store)
    already_revoked = key.revoked_at is not None
    store.revoke_key(key)
    if not already_revoked:
        store.record_audit(audit_event(user, "api_key.revoke", "api_key", key.id,
                                       application_id=key.application_id, details={"name": key.name}))
    return Response(status_code=204)


@router.get("/applications/{app_id}/integration")
def integration_guide(
    app_id: str, request: Request, user: User = Depends(get_current_user), store: ApplicationStore = Depends(get_store)
):
    """F02-05: endpoint Gateway, cách xác thực và request mẫu. Chỉ dùng key mẫu, không bao giờ key thật."""
    require_app(app_id, "read", user, store)
    # GATEWAY_PUBLIC_BASE_URL (đã chuẩn hóa trong Settings) thắng Host/scheme của request: sau reverse proxy
    # backend chỉ thấy http và địa chỉ nội bộ. Để trống thì giữ cách suy ra từ request cho local.
    base = get_settings().gateway_public_base_url or str(request.base_url).rstrip("/")
    endpoint = f"{base}/v1/chat/completions"
    sample_key = "gw_YOUR_GATEWAY_KEY"
    body = '{"model":"auto","messages":[{"role":"user","content":"Xin chao"}]}'
    curl = " \\\n".join(
        [
            f"curl -X POST {endpoint}",
            f'  -H "Authorization: Bearer {sample_key}"',
            '  -H "Content-Type: application/json"',
            f"  -d '{body}'",
        ]
    )
    return {
        "gateway_endpoint": endpoint,
        "models_endpoint": f"{base}/v1/models",
        "auth": "Authorization: Bearer <gateway_api_key>. Key chỉ hiển thị một lần khi tạo.",
        "sample_key": sample_key,
        "sample_curl": curl,
        "response_cache": (
            "Khi policy theo ứng dụng bật cache, request trùng có thể nhận lại cùng câu trả lời trong TTL, "
            "kể cả khi temperature lớn hơn 0 hoặc bỏ trống. Gửi X-Gateway-Cache: bypass để bỏ qua đọc và ghi cache. "
            "Khi cache hit, usage là null. Xem usage gốc qua trace có mã cache_source_request_id."
        ),
    }


@router.get("/applications/{app_id}/playground/models", response_model=PlaygroundModels)
async def playground_models(
    app_id: str,
    user: User = Depends(get_current_user),
    store: ApplicationStore = Depends(get_store),
    port: RoutingPort = Depends(get_routing_port),
):
    app = await run_in_threadpool(require_app, app_id, "playground", user, store)
    if app.status != "active":
        raise ApiError(409, message="Application is disabled")
    ctx = CallerContext(user_id=user.id, role=user.role, application_id=app.id, source="dashboard")
    try:
        return PlaygroundModels(items=await port.models(ctx))
    except RoutingError as exc:
        return error_response(exc.status, exc.code, exc.message, request_id=exc.request_id)


@router.post("/applications/{app_id}/playground/levels")
async def playground_levels(
    app_id: str,
    body: PlaygroundRequest,
    request: Request,
    user: User = Depends(get_current_user),
    store: ApplicationStore = Depends(get_store),
    port: RoutingPort = Depends(get_routing_port),
):
    """So sánh model và chi phí ước tính ở 5 mức độ; chỉ hỏi router, không gọi model."""
    app = await run_in_threadpool(require_app, app_id, "playground", user, store)
    if app.status != "active":
        raise ApiError(409, message="Application is disabled")
    if not any(m.role == "user" and m.content.strip() for m in body.messages):
        raise ApiError(400, message="At least one non-empty user message is required")
    if error := body.tool_error():
        raise ApiError(400, message=error)
    compare = getattr(port, "compare_levels", None)
    if compare is None:
        raise ApiError(409, message="Routing levels are unavailable")
    ctx = CallerContext(user_id=user.id, role=user.role, application_id=app.id, source="dashboard")
    try:
        if isinstance(port, Gateway):
            await enforce_rate_limit(request, ctx)
        return {"items": await compare(ctx, body.messages, options=body.options())}
    except RateLimitExceededError as exc:
        response = error_response(exc.status, exc.code, exc.message)
        response.headers["Retry-After"] = str(exc.retry_after)
        return response
    except RoutingError as exc:
        return error_response(exc.status, exc.code, exc.message, exc.details, request_id=exc.request_id)


@router.post("/applications/{app_id}/playground")
async def playground(
    app_id: str,
    body: PlaygroundRunRequest,
    request: Request,
    user: User = Depends(get_current_user),
    store: ApplicationStore = Depends(get_store),
    port: RoutingPort = Depends(get_routing_port),
):
    """F02-06: định tuyến tự động hoặc chọn model theo quyền của ứng dụng."""
    app = await run_in_threadpool(require_app, app_id, "playground", user, store)
    if app.status != "active":
        raise ApiError(409, message="Application is disabled")
    if not any(m.role == "user" and m.content.strip() for m in body.messages):
        raise ApiError(400, message="At least one non-empty user message is required")
    if error := body.tool_error():
        raise ApiError(400, message=error)
    options = body.options()
    ctx = CallerContext(
        user_id=user.id, role=user.role, application_id=app.id, source="dashboard",
        local_playground=(
            body.model == "auto" and request.client is not None and request.client.host in {"127.0.0.1", "::1"}
        ),
        bypass_response_cache=request.headers.get("X-Gateway-Cache", "").strip().lower() == "bypass",
        routing_mode=body.routing_mode,
    )
    try:
        if isinstance(port, Gateway):
            await enforce_rate_limit(request, ctx)
        result = await port.route(ctx, body.messages, body.temperature, model=body.model, **({"options": options} if options is not None else {}))
    except RateLimitExceededError as exc:
        response = error_response(exc.status, exc.code, exc.message)
        response.headers["Retry-After"] = str(exc.retry_after)
        return response
    except RoutingError as exc:
        return error_response(
            exc.status, exc.code, exc.message, exc.details, request_id=exc.request_id,
            cache_metadata=exc.cache_metadata,
        )
    metadata = result.get("gateway_metadata") or {}
    headers = {}
    if request_id := metadata.get("request_id"):
        headers["x-request-id"] = request_id
    if cache_status := metadata.get("cache"):
        headers["x-gateway-cache"] = cache_status
    return JSONResponse(content=result, headers=headers)

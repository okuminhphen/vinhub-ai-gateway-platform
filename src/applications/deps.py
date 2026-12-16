"""F02 — dependency: store, người dùng hiện tại và kiểm tra quyền app."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from src.applications.auth import verify_token_claims
from src.applications.service import ApplicationStore, AppStore, Permission, bootstrap_env_users, seed_store
from src.core.config import get_settings
from src.core.errors import ApiError
from src.models.f02 import Application, User

_store: AppStore | None = None


def get_store(request: Request = None) -> ApplicationStore:
    if request is not None:
        store = getattr(request.app.state, "application_store", None)
        if store is not None:
            return store
    global _store
    if _store is None:
        settings = get_settings()
        store = AppStore() if settings.app_env == "production" else seed_store()
        _store = bootstrap_env_users(store, settings)
    return _store


def reset_store(store: AppStore | None = None) -> None:
    """Dùng cho test: thay hoặc xóa store dùng chung."""
    global _store
    _store = store


def get_current_user(
    authorization: str | None = Header(default=None), store: ApplicationStore = Depends(get_store)
) -> User:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401)
    claims = verify_token_claims(token.strip(), get_settings().auth_secret)
    user = store.get_user(claims[0]) if claims else None
    # Token đã bị thu hồi (đăng xuất, khoá tài khoản, đổi mật khẩu) trả cùng lỗi với token sai.
    if user is None or user.status != "active" or claims[1] != user.token_version:
        raise ApiError(401)
    return user


def get_readable_app_ids(
    user: Annotated[User, Depends(get_current_user)],
    store: Annotated[ApplicationStore, Depends(get_store)],
) -> frozenset[str]:
    return frozenset(app.id for app in store.list_apps(user))


def require_app(app_id: str, permission: Permission, user: User, store: ApplicationStore) -> Application:
    """Ngoài phạm vi hoặc không tồn tại đều trả 404 (không lộ sự tồn tại)."""
    app = store.get_app_for(user, app_id, permission)
    if app is None:
        raise ApiError(404)
    return app

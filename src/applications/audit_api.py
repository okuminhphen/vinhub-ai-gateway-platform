"""F02 — đọc nhật ký audit thao tác quản trị. Chỉ Platform Admin."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool

from src.applications.audit import decode_cursor, encode_cursor
from src.applications.deps import get_current_user, get_store
from src.applications.service import ApplicationStore
from src.core.errors import ApiError
from src.models.f02 import AuditPage, User

router = APIRouter(tags=["F02 audit"])


@router.get("/admin/audit-events", response_model=AuditPage)
async def list_audit_events(
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None, max_length=200),
    user: User = Depends(get_current_user),
    store: ApplicationStore = Depends(get_store),
) -> AuditPage:
    if user.role != "platform_admin":
        raise ApiError(403)
    before = None
    if cursor is not None:
        before = decode_cursor(cursor)
        if before is None:
            raise ApiError(400, message="cursor is not valid")
    events = await run_in_threadpool(store.list_audit, limit + 1, before)
    page = events[:limit]
    return AuditPage(items=page, next_cursor=encode_cursor(page[-1]) if len(events) > limit else None)

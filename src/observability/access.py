"""Scope checks for authenticated F04 callers and threshold administration."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from src.models.observability import Identifier

AppScope = frozenset[str] | None  # None represents all apps for Platform Admin.


class CallerContext(BaseModel):
    """Built by the authentication dependency from verified role and app grants."""

    model_config = ConfigDict(frozen=True)
    role: Literal["ai_engineer", "platform_admin"]
    application_ids: frozenset[Identifier] = frozenset()


class UnauthorizedError(PermissionError):
    pass


class ForbiddenError(PermissionError):
    pass


class NotFoundError(LookupError):
    pass


def read_scope(caller: CallerContext | None, application_id: str | None = None) -> AppScope:
    if caller is None:
        raise UnauthorizedError
    scope = None if caller.role == "platform_admin" else caller.application_ids
    if application_id is None:
        return scope
    if scope is not None and application_id not in scope:
        raise NotFoundError
    return frozenset({application_id})


def require_admin(caller: CallerContext | None) -> None:
    if caller is None:
        raise UnauthorizedError
    if caller.role != "platform_admin":
        raise ForbiddenError

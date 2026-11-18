import pytest

from src.services.observability_access import (
    CallerContext,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    read_scope,
    require_admin,
)


@pytest.mark.parametrize(
    ("caller_name", "allowed", "outside"),
    [
        ("engineer_a", "app_001", "app_002"),
        ("engineer_b", "app_002", "app_001"),
    ],
)
def test_engineer_scope_cannot_be_widened(f04_samples, caller_name, allowed, outside):
    caller = CallerContext.model_validate(f04_samples["callers"][caller_name])
    assert read_scope(caller) == frozenset({allowed})
    assert read_scope(caller, allowed) == frozenset({allowed})
    with pytest.raises(NotFoundError):
        read_scope(caller, outside)
    with pytest.raises(ForbiddenError):
        require_admin(caller)


def test_admin_reads_system_and_manages_thresholds(f04_samples):
    admin = CallerContext.model_validate(f04_samples["callers"]["admin"])
    assert read_scope(admin) is None
    assert read_scope(admin, "app_002") == frozenset({"app_002"})
    require_admin(admin)


def test_empty_grants_and_missing_auth_never_grant_system_scope(f04_samples):
    assert read_scope(CallerContext(role="ai_engineer")) == frozenset()
    anonymous = f04_samples["callers"]["anonymous"]
    with pytest.raises(UnauthorizedError):
        read_scope(anonymous, "app_001")
    with pytest.raises(UnauthorizedError):
        require_admin(anonymous)

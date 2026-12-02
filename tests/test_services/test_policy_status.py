from datetime import UTC, datetime, timedelta

import pytest

from src.services.activation import policy_status

NOW = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.mark.parametrize(("active", "activated", "latest", "expected"), [
    ("v1", True, None, "active"), ("v2", True, None, "superseded"),
    (None, False, None, "draft"),
    (None, False, {"run_status": "pending"}, "evaluating"),
    (None, False, {"run_status": "running"}, "evaluating"),
    (None, False, {"run_status": "failed", "gate_status": None}, "failed"),
    (None, False, {"run_status": "completed", "gate_status": "fail"}, "failed"),
    (None, False, {"run_status": "completed", "gate_status": "pass", "valid_until": NOW, "revoked_at": None}, "expired"),
    (None, False, {"run_status": "completed", "gate_status": "pass", "valid_until": NOW + timedelta(days=1),
                   "revoked_at": NOW}, "expired"),
    (None, False, {"run_status": "completed", "gate_status": "pass", "valid_until": NOW + timedelta(days=1),
                   "revoked_at": None}, "passed"),
])
def test_policy_lifecycle_status(active, activated, latest, expected):
    assert policy_status("v1", active, activated, latest, NOW) == expected

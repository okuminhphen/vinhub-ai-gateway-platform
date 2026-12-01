"""API trạng thái policy trả kết quả đối chiếu cấu hình runtime (F03)."""

from datetime import UTC, datetime, timedelta

import pytest

from src.api.admin_policy import get_regression_records, get_runtime_fingerprint
from src.config import get_settings
from src.main import app
from src.models.policy import GateReport
from tests.test_api.test_admin_policy import _policy_body, _seed, auth_headers, services  # noqa: F401
from tests.test_services.test_runtime_drift import Records

POLICIES = "/api/v1/admin/routing-policies"
ACTIVE = "/api/v1/routing-policy/active"
CURRENT = "c" * 64


@pytest.fixture
def runtime(monkeypatch):
    """Bằng chứng và fingerprint điều khiển được; policy dùng kho bộ nhớ."""
    records = Records()
    state = {"fingerprint": CURRENT}
    monkeypatch.setitem(app.dependency_overrides, get_regression_records, lambda: records)
    monkeypatch.setitem(app.dependency_overrides, get_runtime_fingerprint, lambda: state["fingerprint"])
    return records, state


async def _activate(client, services, admin, runtime_hash, records):  # noqa: F811
    ids = await _seed(client, admin)
    policy = (await client.post(POLICIES, json=_policy_body(ids), headers=admin)).json()
    version = services.store.versions[policy["version"]]
    services.gate.add(GateReport(
        evaluation_run_id="eval_drift", kind="regression", run_status="completed", status="pass",
        policy_version=version.version, config_hash=version.snapshot.config_hash,
        dataset_version="heldout_v1", held_out=True, criteria_version="c1",
        valid_until=datetime.now(UTC) + timedelta(hours=1),
    ))
    activation = await client.post(f"{POLICIES}/{policy['id']}/activate", headers=admin, json={
        "version": policy["version"], "evaluation_run_id": "eval_drift", "confirm": True, "reason": "Xác nhận cấu hình fixture",
    })
    assert activation.status_code == 200, activation.text
    records.configs["eval_drift"] = {"f01_runtime_hash": runtime_hash}
    return policy


async def test_status_apis_report_match_then_drift(client, services, auth_headers, runtime, caplog):  # noqa: F811
    admin, engineer, _ = auth_headers
    records, state = runtime
    empty = (await client.get(POLICIES, headers=admin)).json()
    assert empty["runtime_drift_mode"] == "warn" and empty["runtime_checks"] == []
    policy = await _activate(client, services, admin, CURRENT, records)
    app_id = (await client.get("/api/v1/applications", headers=engineer)).json()[0]["id"]

    matched = (await client.get(POLICIES, headers=admin)).json()["runtime_checks"]
    assert matched == [{
        "application_id": None, "version": policy["version"], "evaluation_run_id": "eval_drift",
        "status": "match", "reason": None,
    }]

    state["fingerprint"] = "d" * 64
    drifted = (await client.get(POLICIES, headers=admin)).json()
    assert drifted["runtime_checks"][0]["status"] == "drift"
    assert drifted["runtime_checks"][0]["reason"] == "FINGERPRINT_MISMATCH"
    assert drifted["items"][0]["status"] == "active"  # chỉ báo cáo, không đổi policy
    active = (await client.get(ACTIVE, headers=engineer, params={"application_id": app_id})).json()
    assert active["active"]["version"] == policy["version"]
    assert active["runtime_check"] == {"status": "drift", "reason": "FINGERPRINT_MISMATCH"}
    assert "runtime_drift scope=global" in caplog.text


async def test_status_api_marks_unverifiable_evidence(client, services, auth_headers, runtime):  # noqa: F811
    admin, _, _ = auth_headers
    records, state = runtime
    await _activate(client, services, admin, CURRENT, records)
    records.configs.clear()
    assert (await client.get(POLICIES, headers=admin)).json()["runtime_checks"][0]["reason"] == "EVIDENCE_UNAVAILABLE"
    state["fingerprint"] = None
    assert (await client.get(POLICIES, headers=admin)).json()["runtime_checks"][0]["reason"] == "RUNTIME_UNAVAILABLE"


async def test_drift_report_can_be_turned_off(client, services, auth_headers, runtime, monkeypatch, caplog):  # noqa: F811
    admin, _, _ = auth_headers
    records, _ = runtime
    await _activate(client, services, admin, "0" * 64, records)
    monkeypatch.setenv("F03_RUNTIME_DRIFT_MODE", "off")
    get_settings.cache_clear()
    try:
        listed = (await client.get(POLICIES, headers=admin)).json()
        assert listed["runtime_drift_mode"] == "off" and listed["runtime_checks"] == []
        active = (await client.get(ACTIVE, headers=admin)).json()
        assert active["active"] and active["runtime_check"] is None
    finally:
        get_settings.cache_clear()
    assert "runtime_drift" not in caplog.text


async def test_status_apis_keep_their_permissions(client, services, auth_headers, runtime):  # noqa: F811
    _, engineer, _ = auth_headers
    assert (await client.get(POLICIES)).status_code == 401
    assert (await client.get(POLICIES, headers=engineer)).status_code == 403
    assert (await client.get(ACTIVE, headers=engineer, params={"application_id": "app_foreign"})).status_code == 404
    assert (await client.get(ACTIVE, headers=engineer)).json() == {"active": None}

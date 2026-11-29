"""F03 — đối chiếu fingerprint runtime với bằng chứng hồi quy của policy active."""

import json
import logging
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from src.models.policy import ActivationRecord
from src.services.observability_access import NotFoundError
from src.services.policy_store import PolicyStore
from src.services.runtime_drift import (
    check_active_policies,
    check_scope,
    log_runtime_checks,
    report_startup_drift,
)

CURRENT = "c" * 64


class Records:
    """Nguồn bằng chứng giả: run_id → effective_config đã lưu."""

    def __init__(self, **configs):
        self.configs = configs

    def gate_record(self, run_id):
        if run_id not in self.configs:
            raise NotFoundError
        config = self.configs[run_id]
        if config is None:
            return SimpleNamespace(report=None), None
        candidate = SimpleNamespace(effective_config=config if isinstance(config, str) else json.dumps(config))
        return SimpleNamespace(report=SimpleNamespace(candidate=candidate)), None


def activate(store, application_id, version, run_id):
    store.set_active(application_id, version)
    store.activations.append(ActivationRecord(
        id=f"activation_{len(store.activations)}", action="activate", policy_id="policy_1",
        application_id=application_id, version=version, previous_version=None, actor_id="admin_1",
        evaluation_run_id=run_id, created_at=datetime.now(UTC),
    ))


@pytest.mark.parametrize(("config", "status", "reason"), [
    ({"f01_runtime_hash": CURRENT}, "match", None),
    ({"f01_runtime_hash": "0" * 64}, "drift", "FINGERPRINT_MISMATCH"),
    ({"strategy": "intelligent_router"}, "unverified", "FINGERPRINT_NOT_RECORDED"),
    (None, "unverified", "FINGERPRINT_NOT_RECORDED"),
    ("not json", "unverified", "EVIDENCE_UNAVAILABLE"),
])
def test_active_policy_is_compared_with_its_own_evidence(config, status, reason):
    store = PolicyStore()
    activate(store, "app_1", "policy_v1", "eval_1")
    check = check_scope(store, "app_1", Records(eval_1=config), CURRENT)
    assert (check.version, check.evaluation_run_id, check.status, check.reason) == (
        "policy_v1", "eval_1", status, reason)


@pytest.mark.parametrize(("records", "fingerprint", "reason"), [
    (Records(), CURRENT, "EVIDENCE_UNAVAILABLE"),
    (None, CURRENT, "EVIDENCE_UNAVAILABLE"),
    (Records(eval_1={"f01_runtime_hash": CURRENT}), None, "RUNTIME_UNAVAILABLE"),
])
def test_missing_evidence_or_runtime_is_reported_as_unverified(records, fingerprint, reason):
    store = PolicyStore()
    activate(store, "app_1", "policy_v1", "eval_1")
    check = check_scope(store, "app_1", records, fingerprint)
    assert (check.status, check.reason) == ("unverified", reason)


def test_every_active_scope_uses_the_latest_activation_of_the_active_version():
    store = PolicyStore()
    activate(store, None, "policy_v1", "eval_old")
    activate(store, "app_1", "policy_v2", "eval_app")
    activate(store, None, "policy_v3", "eval_other")
    activate(store, None, "policy_v1", "eval_rollback")
    records = Records(
        eval_old={"f01_runtime_hash": CURRENT}, eval_rollback={"f01_runtime_hash": "0" * 64},
        eval_app={"f01_runtime_hash": CURRENT},
    )
    checks = check_active_policies(store, records, CURRENT)
    assert [(c.application_id, c.version, c.evaluation_run_id, c.status) for c in checks] == [
        ("app_1", "policy_v2", "eval_app", "match"), (None, "policy_v1", "eval_rollback", "drift"),
    ]
    assert check_scope(store, "app_without_policy", records, CURRENT) is None
    assert check_active_policies(PolicyStore(), records, CURRENT) == []


def test_only_drift_is_logged_as_a_warning(caplog):
    caplog.set_level(logging.INFO)
    store = PolicyStore()
    activate(store, "app_ok", "policy_v1", "eval_ok")
    activate(store, "app_drift", "policy_v2", "eval_drift")
    activate(store, "app_unknown", "policy_v3", "eval_missing")
    records = Records(eval_ok={"f01_runtime_hash": CURRENT}, eval_drift={"f01_runtime_hash": "0" * 64})
    log_runtime_checks(check_active_policies(store, records, CURRENT))
    logged = {(record.levelname, record.getMessage().split()[1]) for record in caplog.records}
    assert logged == {("WARNING", "runtime_drift"), ("INFO", "runtime_unverified")}
    assert "policy_v1" not in caplog.text


def test_startup_report_never_blocks_the_backend(monkeypatch, caplog):
    def unavailable(_url):
        raise OSError("synthetic database detail")

    monkeypatch.setattr("src.services.runtime_drift.policy_transaction", unavailable)
    assert report_startup_drift("postgresql://example.test/db", CURRENT) == []
    assert "runtime_check_failed type=OSError" in caplog.text
    assert "synthetic database detail" not in caplog.text

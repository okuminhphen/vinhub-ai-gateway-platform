"""End-to-end optimizer, approval precondition and retry coverage on fixture data."""

from datetime import UTC, datetime, timedelta

from langchain_core.messages import AIMessage

from src.db import open_postgres
from src.main import app
from src.manage_policy_optimization import analyze
from src.models.observability import RequestTrace
from src.services.postgres_observability import PostgresTraceStore
from src.services.postgres_policy_optimization import OptimizationStore
from tests.fixtures.policy_optimization import PolicyToolModel
from tests.postgres.test_active_policy_gateway import activate_fixture, draft_for, pilot  # noqa: F401


def test_chat_optimizes_the_active_rule_and_stale_proposal_cannot_be_approved(pilot, monkeypatch):  # noqa: F811
    client, admin, app_id = pilot.client, pilot.admin, pilot.app_id
    models = pilot.models
    strong, old, candidate = (models[name] for name in ("gpt-5-mini", "gpt-5-nano", "gemini-3.5-flash-lite"))
    for model, price_in, price_out in ((strong, "2.0", "2.0"), (old, "1.4", "2.0"), (candidate, "0.1", "0.2")):
        updated = client.patch(f"/api/v1/admin/models/{model}", headers=admin,
                               json={"price": {"price_in": price_in, "price_out": price_out}})
        assert updated.is_success
    initial = draft_for(pilot)
    rules = [
        {**rule, "fallback_models": [old]}
        if rule["task_type"] == "default" and rule["difficulty"] == "hard" else rule
        for rule in initial["rules"]
    ]
    changed = client.patch(f"/api/v1/admin/routing-policies/{initial['id']}", headers=admin, json={
        "rules": rules, "constraints": {**initial["constraints"], "max_input_tokens": 2048},
    })
    assert changed.is_success
    active = changed.json()
    activate_fixture(pilot.url, active)
    when = datetime.now(UTC)
    store = PostgresTraceStore(pilot.url)
    for request_id, selected, difficulty, ok in (
        ("req_fixture_fail", strong, "hard", False),
        ("req_fixture_win", candidate, "medium", True),
    ):
        store.save(RequestTrace.model_validate({
            "id": request_id, "application_id": app_id, "created_at": when, "status": "success" if ok else "error",
            "error_code": None if ok else "NO_ROUTE", "latency_ms": 600 if ok else 8000,
            "classification": {"task_type": "default", "difficulty": difficulty, "confidence": .99},
            "routing": {"selected_model": selected, "actual_model": selected if ok else None,
                        "policy_version": active["version"], "reason": "Small LLM classification"},
            "attempts": [{"model_id": selected, "attempt_number": 1, "dispatched_at": when,
                          "status": "success" if ok else "timeout", "error_code": None if ok else "ATTEMPT_TIMEOUT"}],
        }))

    prefix = f"/api/v1/admin/applications/{app_id}"
    llm = PolicyToolModel("optimize")
    monkeypatch.setitem(app.state._state, "policy_advisor_model", llm)
    response = client.post(prefix + "/policy-chat", headers={**admin, "Idempotency-Key": "optimize"},
                           json={"message": "Tối ưu policy hiện tại cho tôi"})
    assert response.status_code == 200, response.text
    turn = response.json()
    assert turn["proposal_id"], turn
    endpoint = f"{prefix}/policy-proposals/{turn['proposal_id']}"
    proposal = client.get(endpoint, headers=admin).json()
    assert proposal["diff"] == [{"field": "rules[default/hard].fallback_models", "before": [old], "after": [candidate]}]
    assert proposal["after"]["constraints"]["max_input_tokens"] == 2048
    assert proposal["evidence"]["observed"]["cost_coverage"] == 0
    assert proposal["evidence"]["estimates"]["remaining_budget_usd"] is not None

    class Followup:
        def invoke(self, messages, *, tool_choice):
            if messages[-1].type == "tool":
                assert "req_fixture_fail" in messages[-1].content
                return AIMessage(content="")
            assert any("Tối ưu policy hiện tại" in item.content for item in messages)
            return AIMessage(content="", tool_calls=[
                {"name": "read_policy_context", "args": {"model_ref": "GPT-5 nano"}, "id": "read"},
            ])

    monkeypatch.setitem(app.state._state, "policy_advisor_model", Followup())
    followup = client.post(prefix + "/policy-chat", headers={**admin, "Idempotency-Key": "follow"},
                           json={"session_id": turn["session_id"], "message": "Vì sao đổi model dự phòng?"}).json()
    assert followup["proposal_id"] == turn["proposal_id"]
    assert "Fallback hiện tại" in followup["answer"]
    assert "Tuyến hard dùng gpt-5-mini làm model chính, dự phòng: gpt-5-nano" in followup["answer"]
    assert "Chưa thấy trace hard đủ điều kiện trong mẫu 7 ngày có lượt thử gpt-5-nano" in followup["answer"]
    assert client.patch(prefix + "/policy-preferences", headers=admin, json={
        "confirmed": True, "expected_version": 0, "objective": "latency", "scheduled": True,
    }).is_success
    decision = client.post(endpoint + "/decision", headers={**admin, "Idempotency-Key": "approve"}, json={
        "action": "create_draft", "expected_base_version": active["version"],
        "expected_base_hash": active["config_hash"], "expected_preference_version": 0, "reason": "Fixture verification",
    })
    assert decision.status_code == 409 and decision.json()["error"]["code"] == "PROPOSAL_STALE"
    assert client.get(endpoint, headers=admin).json()["status"] == "stale"
    with open_postgres(pilot.url) as conn:
        row = conn.execute("SELECT status FROM f05_policy_proposals WHERE id = %s", (turn["proposal_id"],)).fetchone()
        assert row["status"] == "stale"
    dismiss_headers = {**admin, "Idempotency-Key": "dismiss-stale"}
    dismissal = {"action": "dismiss", "expected_base_version": active["version"],
                 "expected_base_hash": active["config_hash"], "expected_preference_version": 0,
                 "reason": "Dismiss stale fixture proposal"}
    dismissed = client.post(endpoint + "/decision", headers=dismiss_headers, json=dismissal)
    assert dismissed.is_success
    assert client.post(endpoint + "/decision", headers=dismiss_headers, json=dismissal).json() == dismissed.json()
    assert client.get(endpoint, headers=admin).json()["status"] == "dismissed"
    monkeypatch.setitem(app.state._state, "policy_advisor_model", llm)
    renewed = client.post(prefix + "/policy-chat", headers={**admin, "Idempotency-Key": "renewed"}, json={
        "message": "Tối ưu lại policy sau khi lưu preference",
    }).json()
    assert renewed["proposal_id"]
    assert analyze(pilot.url, app.state.gateway, now=when + timedelta(days=1)) == {app_id: "skipped"}
    with open_postgres(pilot.url) as conn:
        analysis = conn.execute("SELECT outcome FROM f05_optimization_analysis").fetchone()
        assert analysis["outcome"]["reason"] == "similar_pending"
        assert analysis["outcome"]["proposal_id"] == renewed["proposal_id"]
    approved = client.post(prefix + f"/policy-proposals/{renewed['proposal_id']}/decision",
                           headers={**admin, "Idempotency-Key": "approve-renewed"}, json={
        **dismissal, "action": "create_draft", "expected_preference_version": 1,
    })
    assert approved.is_success and approved.json()["draft_version"] != active["version"]
    versions = client.get(f"/api/v1/admin/routing-policies/{active['id']}/versions", headers=admin).json()["items"]
    assert versions[0]["version"] == approved.json()["draft_version"]
    assert versions[0]["constraints"]["max_input_tokens"] == 2048
    pending = client.post(prefix + "/policy-chat", headers={**admin, "Idempotency-Key": "after-draft"}, json={
        "message": "Tối ưu lần nữa",
    }).json()
    assert pending["proposal_id"] is None and "draft mới nhất" in pending["answer"]
    assert analyze(pilot.url, app.state.gateway, now=when + timedelta(days=2)) == {app_id: "skipped"}
    with open_postgres(pilot.url) as conn:
        analysis = conn.execute("SELECT outcome FROM f05_optimization_analysis ORDER BY period_start DESC LIMIT 1").fetchone()
        assert analysis["outcome"]["reason"] == "pending_draft_exists"
        assert conn.execute("SELECT count(*) AS n FROM f05_policy_proposals").fetchone()["n"] == 2
    assert len(pilot.llm.calls) == 0


def test_worker_retry_requires_lease_expiry_and_fences_old_owner(pilot):  # noqa: F811
    period = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with open_postgres(pilot.url) as conn:
        store = OptimizationStore(conn, pilot.app_id)
        assert store.claim_analysis(period, "worker1")
        assert not store.claim_analysis(period, "worker2")
        conn.execute("""
            UPDATE f05_optimization_analysis SET lease_until = statement_timestamp() - interval '1 second'
            WHERE application_id = %s AND period_start = %s
        """, (pilot.app_id, period))
        assert store.claim_analysis(period, "worker2")
        assert not store.finish_analysis(period, "worker1", "completed", {})
        assert store.finish_analysis(period, "worker2", "failed", {})
        assert not store.claim_analysis(period, "worker3")


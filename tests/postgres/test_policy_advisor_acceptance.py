"""End-to-end optimizer, approval precondition and retry coverage on fixture data."""

from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage

from src.core.db import open_postgres
from src.evaluation.adapters.postgres_advisor import OptimizationStore
from src.main import app
from src.manage_policy_optimization import analyze
from src.models.observability import RequestTrace
from src.observability.adapters.postgres_store import PostgresTraceStore
from tests.fixtures.policy_optimization import PolicyToolModel
from tests.postgres.test_active_policy_gateway import activate_fixture, draft_for, pilot, send, trace_for  # noqa: F401


@pytest.mark.parametrize("sample_count, masked, safety_blocked, expected", [
    (29, 4, 2, "insufficient_samples"),
    (30, 0, 0, "no_supported_signal"),
    (30, 4, 2, None),
])
def test_guardrail_advisor_uses_scoped_metrics_and_saves_only_drafts(
    pilot,  # noqa: F811
    monkeypatch, sample_count, masked, safety_blocked, expected,
):
    client, admin, app_id = pilot.client, pilot.admin, pilot.app_id
    trace_store = PostgresTraceStore(pilot.url)
    for index in range(sample_count):
        trace_store.save(RequestTrace(
            id=f"req_guardrail_{index}", application_id=app_id, created_at=datetime.now(UTC),
            status="error" if index < safety_blocked else "success",
            error_code="SAFETY_BLOCKED" if index < safety_blocked else None,
            pii_masked_count=2 if safety_blocked <= index < masked + safety_blocked else 0,
        ))
    for index, age, status in ((0, 8, "success"), (1, 0, "cancelled")):
        trace_store.save(RequestTrace(
            id=f"req_excluded_{index}", application_id=app_id,
            created_at=datetime.now(UTC) - timedelta(days=age), status=status,
            pii_masked_count=10,
        ))

    class GuardrailModel:
        def __init__(self, action):
            self.action = action

        def invoke(self, messages, *, tool_choice):
            if messages[-1].type == "tool":
                return AIMessage(content="")
            return AIMessage(content="", tool_calls=[{"name": self.action, "args": {}, "id": "guardrail"}])

    chat = f"/api/v1/admin/applications/{app_id}/policy-chat"
    guardrails = "/api/v1/admin/guardrail-policies"
    active = f"/api/v1/guardrail-policy/active?application_id={app_id}"
    other = client.post("/api/v1/applications", headers=pilot.dashboard, json={"name": "Another test app"})
    assert other.is_success, other.text
    trace_store.save(RequestTrace(
        id="req_other_guardrail", application_id=other.json()["id"], created_at=datetime.now(UTC),
        status="error", error_code="SAFETY_BLOCKED", pii_masked_count=12,
    ))
    with open_postgres(pilot.url) as conn:
        conn.execute("UPDATE requests SET reporting_application_id = %s WHERE id = 'req_other_guardrail'", (app_id,))

    monkeypatch.setitem(app.state._state, "policy_advisor_model", GuardrailModel("read_guardrail_metrics"))
    observed = client.post(chat, headers={**admin, "Idempotency-Key": "metrics"},
                           json={"message": "Có bao nhiêu request bị chặn và được che PII?"})
    assert observed.status_code == 200
    assert f"{sample_count} request" in observed.json()["answer"]
    assert f"{safety_blocked} lượt chặn đầu vào" in observed.json()["answer"]
    assert f"{masked} request có lượt che PII" in observed.json()["answer"]
    assert client.get(guardrails, headers=admin).json()["items"] == []

    monkeypatch.setitem(app.state._state, "policy_advisor_model", GuardrailModel("prepare_guardrail_proposal"))
    denied = client.post(chat, headers={**pilot.dashboard, "Idempotency-Key": "draft-denied"},
                         json={"message": "Đề xuất Guardrail Policy"})
    assert denied.status_code == 403
    response = client.post(chat, headers={**admin, "Idempotency-Key": "draft"},
                           json={"message": "Đề xuất Guardrail Policy cho app này"})
    assert response.status_code == 200
    assert response.json()["reason"] == expected
    assert client.get(active, headers=admin).json()["active_versions"] == []
    drafts = client.get(guardrails, headers=admin).json()["items"]
    if expected:
        assert drafts == []
        return
    draft, = drafts
    assert draft["version"] in response.json()["answer"]
    assert draft["application_id"] == app_id and draft["status"] == "draft"
    assert draft["pii"]["enabled"] and draft["prompt_injection"]["action"] == "flag"
    again = client.post(chat, headers={**admin, "Idempotency-Key": "draft-again"},
                        json={"message": "Tạo bản nháp Guardrail Policy"})
    assert draft["version"] in again.json()["answer"]
    assert client.get(guardrails, headers=admin).json()["items"] == [draft]
    simulation = client.post(f"{guardrails}/{draft['id']}/test", headers=admin, json={
        "version": draft["version"], "prompt": "Contact test@example.org",
    })
    assert simulation.status_code == 200, simulation.text
    assert "test@example.org" not in simulation.text
    assert client.get(active, headers=admin).json()["active_versions"] == []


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
    cases = [("req_fixture_fail", strong, "hard", False), ("req_fixture_win", candidate, "medium", True)]
    cases.extend((f"req_fail_{i}", strong, "hard", False) for i in range(2))
    cases.extend((f"req_win_{i}", candidate, "medium", True) for i in range(26))
    for request_id, selected, difficulty, ok in cases:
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
                {"name": "explain_policy_recommendation", "args": {}, "id": "read"},
            ])

    monkeypatch.setitem(app.state._state, "policy_advisor_model", Followup())
    followup = client.post(prefix + "/policy-chat", headers={**admin, "Idempotency-Key": "follow"},
                           json={"session_id": turn["session_id"], "message": "Vì sao đổi model dự phòng?"}).json()
    assert followup["proposal_id"] == turn["proposal_id"]
    assert "Fallback hiện tại" in followup["answer"]
    assert followup["tools"] == ["explain_policy_recommendation"]
    assert f'{proposal["evidence"]["estimates"]["proposed_fallback_reservation_usd"]} USD' in followup["answer"]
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



@pytest.mark.parametrize("per_model", [2, 15])
def test_shared_irt_policy_metrics_can_produce_app_draft(pilot, monkeypatch, per_model):  # noqa: F811
    client, admin, app_id = pilot.client, pilot.admin, pilot.app_id
    slow, fast = (pilot.models[name] for name in ("gpt-5-mini", "gpt-5-nano"))
    shared = client.post("/api/v1/admin/routing-policies", headers=admin, json={
        "name": "Shared IRT policy", "scope": "shared",
        "smart_routing": {"strategy": "balanced", "allowed_model_ids": [slow, fast]},
        "constraints": {"max_input_tokens": 4096},
        "response_cache": {"enabled": True, "data_classification": "synthetic"},
    }).json()
    publish = client.post(f"/api/v1/admin/routing-policies/{shared['id']}/deploy", headers=admin, json={
        "version": shared["version"], "confirm": True, "reason": "Publish shared IRT policy for the advisor test", "application_ids": [app_id],
    })
    assert publish.is_success, publish.text
    prefix = f"/api/v1/admin/applications/{app_id}"
    prefs = client.patch(prefix + "/policy-preferences", headers=admin, json={
        "confirmed": True, "expected_version": 0, "objective": "latency", "p95_ms": 1500,
    })
    assert prefs.is_success, prefs.text
    when = datetime.now(UTC) - timedelta(minutes=1)
    traces = PostgresTraceStore(pilot.url)
    for index in range(per_model):
        for model, latency in ((slow, 2800), (fast, 700)):
            traces.save(RequestTrace.model_validate({
                "id": f"req_fixture_{index}_{model}", "application_id": app_id, "created_at": when,
                "status": "success", "latency_ms": latency, "estimated_cost_usd": "0.001",
                "routing": {"actual_model": model, "selected_model": model, "policy_version": shared["version"]},
                "routing_decision": {"strategy": "irt_router_v3:can_bang", "decision": {"source": "irt_router"}},
                "attempts": [{"model_id": model, "attempt_number": 1, "dispatched_at": when, "status": "success"}],
            }))
    monkeypatch.setitem(app.state._state, "policy_advisor_model", PolicyToolModel("optimize"))
    turn = client.post(prefix + "/policy-chat", headers={**admin, "Idempotency-Key": "shared_opt"},
                       json={"message": "Tối ưu độ trễ policy hiện tại"}).json()
    if per_model < 15:
        assert turn["outcome"] == "no_signal" and turn["reason"] == "insufficient_samples"
        assert "4/30" in turn["answer"] and turn["proposal_id"] is None
        return
    assert turn["proposal_id"], turn
    proposal_path = f"{prefix}/policy-proposals/{turn['proposal_id']}"
    proposal = client.get(proposal_path, headers=admin).json()
    assert proposal["base"] is None and proposal["effective"]["version"] == shared["version"]
    assert proposal["before"]["scope"] == "shared"
    assert proposal["after"]["application_id"] == app_id
    assert proposal["after"]["smart_routing"]["allowed_model_ids"] == [fast]
    assert proposal["after"]["response_cache"]["enabled"]
    assert proposal["evidence"]["observed"]["requests"] == 30
    decision = client.post(proposal_path + "/decision", headers={**admin, "Idempotency-Key": "approve_shared"},
                           json={"action": "create_draft", "expected_base_version": None, "expected_base_hash": None,
                                 "expected_preference_version": 1, "reason": "Verify app draft in test"})
    assert decision.is_success, decision.text
    assert client.get("/api/v1/routing-policy/active", headers=admin, params={"application_id": app_id}).json()["active"]["version"] == shared["version"]

    # Send through the Gateway and capture what the IRT HTTP client actually calls.
    pilot.router.pick = "gpt-5-mini"
    assert send(pilot, "Use the shared configuration for this test.").is_success
    assert set(pilot.router.route_calls[-1]["candidates"]) == {"gpt-5-mini", "gpt-5-nano"}
    draft = next(row for row in client.get("/api/v1/admin/routing-policies", headers=admin).json()["items"]
                 if row["version"] == decision.json()["draft_version"])
    activate_fixture(pilot.url, draft)
    router_calls = len(pilot.router.route_calls)
    result = send(pilot, "Use the new configuration for this test.")
    assert result.is_success, result.text
    trace = trace_for(pilot, result)
    assert trace["routing"]["actual_model"] == fast
    assert trace["routing_decision"]["decision"]["source"] == "single_candidate"
    assert len(pilot.router.route_calls) == router_calls

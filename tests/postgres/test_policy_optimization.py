from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from langchain_core.messages import AIMessage
from psycopg import OperationalError

from src.db import open_postgres
from src.main import app
from src.manage_policy_optimization import analyze
from src.services.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.services.observability import InMemoryTraceStore
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_policy_optimization import OptimizationStore
from src.services.postgres_policy_store import read_active_snapshot
from tests.fixtures.policy_optimization import PolicyToolModel
from tests.postgres.test_f02_persistence import login
from tests.postgres.test_f03_catalog import f03_client, policy_body, save_policy  # noqa: F401


def _advisor(app_id):
    return f"/api/v1/admin/applications/{app_id}"


def test_chat_draft_approval_and_session_scope(f03_client, postgres_settings, monkeypatch):  # noqa: F811
    client, admin, engineer, models, app_id = f03_client
    url = postgres_settings.database_url
    second = client.post("/api/v1/applications", headers=engineer, json={"name": "Second app"}).json()["id"]
    users = PostgresApplicationStore(url)
    users.add_user("another-admin@example.test", "synthetic-test-pass", "platform_admin")
    another = login(client, "another-admin@example.test")
    global_policy = save_policy(client, admin, policy_body(models))
    with open_postgres(url) as conn:
        conn.execute("INSERT INTO f03_active_policy (scope_key, version) VALUES ('global', %s)",
                     (global_policy["version"],))
    monkeypatch.setattr(app.state.gateway, "_app_allows_egress", lambda _: True)
    llm = PolicyToolModel()
    monkeypatch.setitem(app.state._state, "policy_advisor_model", llm)
    path = _advisor(app_id)
    assert client.get(path + "/policy-proposals").status_code == 401
    assert client.get(path + "/policy-proposals", headers=engineer).status_code == 403
    assert client.get(_advisor("missing") + "/policy-proposals", headers=admin).status_code == 404
    headers = {**admin, "Idempotency-Key": "chat_1"}
    oversized = client.post(path + "/policy-chat", headers=headers, json={"message": "x" * 4001})
    assert oversized.status_code == 422
    body = {"message": "Tạo policy đầu tiên fixture@example.test"}
    reply = client.post(path + "/policy-chat", headers=headers, json=body)
    assert reply.status_code == 200, reply.text
    assert reply.headers["cache-control"] == "no-store"
    turn = reply.json()
    assert client.post(path + "/policy-chat", headers=headers, json=body).json() == turn
    assert llm.calls == 2
    history = f"/policy-chat/{turn['session_id']}"
    assert "fixture@example.test" not in client.get(path + history, headers=admin).text
    assert client.get(path + history, headers=another).status_code == 404
    assert client.get(_advisor(second) + history, headers=admin).status_code == 404

    assert turn["outcome"] == "proposal_ready"
    assert turn["proposal_id"], turn
    proposal_path = f"/policy-proposals/{turn['proposal_id']}"
    proposal = client.get(path + proposal_path, headers=admin).json()
    assert proposal["eligible"] is True
    assert proposal["base"] is None and proposal["effective"]["version"] == global_policy["version"]
    assert proposal["after"]["application_id"] == app_id
    assert client.get(_advisor(second) + proposal_path, headers=admin).status_code == 404
    class ExplainModel:
        def invoke(self, messages, *, tool_choice):
            if tool_choice == "auto":
                return AIMessage(content="")
            assert any("Tạo policy đầu tiên" in item.content for item in messages[1:-1])
            return AIMessage(content="", tool_calls=[
                {"name": "explain_policy_recommendation", "args": {}, "id": "explain"},
            ])

    monkeypatch.setitem(app.state._state, "policy_advisor_model", ExplainModel())
    followup = client.post(
        path + "/policy-chat", headers={**admin, "Idempotency-Key": "explanation"},
        json={"message": "Vì sao?", "session_id": turn["session_id"]},
    )
    assert followup.status_code == 200
    assert "kế thừa policy toàn hệ thống" in followup.json()["answer"]
    assert followup.json()["proposal_id"] == turn["proposal_id"]

    decision_url = path + proposal_path + "/decision"
    decision = {"action": "create_draft", "expected_base_version": None, "expected_base_hash": None,
                "expected_preference_version": 0, "reason": "Đã kiểm tra bằng chứng fixture"}

    def submit(headers):
        return client.post(decision_url, headers=headers, json=decision)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit, {**who, "Idempotency-Key": "decision_1"}) for who in (admin, another)]
        decisions = [future.result() for future in futures]
    assert sorted(item.status_code for item in decisions) == [200, 409]
    index = next(i for i, response in enumerate(decisions) if response.status_code == 200)
    winner = {**(admin, another)[index], "Idempotency-Key": "decision_1"}
    result = decisions[index].json()
    assert submit(winner).json() == result
    assert client.post(decision_url, headers=winner, json={**decision, "action": "dismiss"}).status_code == 409
    assert read_active_snapshot(url, app_id).version == global_policy["version"]
    assert sum(row["application_id"] == app_id for row in client.get(
        "/api/v1/admin/routing-policies", headers=admin,
    ).json()["items"]) == 1
    assert client.delete(path + history, headers=admin).status_code == 204
    assert client.get(path + history, headers=admin).status_code == 404


def test_preference_confirmation_and_analysis_lease(f03_client, postgres_settings, monkeypatch):  # noqa: F811
    client, admin, _, _, app_id = f03_client
    url = postgres_settings.database_url
    path = _advisor(app_id) + "/policy-preferences"
    assert client.get(path, headers=admin).json()["version"] == 0
    settings = {"objective": "cost", "scheduled": True, "expected_version": 0}
    assert client.patch(path, headers=admin, json=settings).status_code == 422
    patch = {**settings, "confirmed": True}
    assert client.patch(path, headers=admin, json=patch).json()["version"] == 1
    stale = client.patch(path, headers=admin, json=patch)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "PREFERENCE_STALE"
    gateway = ActivePolicyGateway(postgres_settings, ActiveRoutingSettings(), InMemoryTraceStore())
    monkeypatch.setattr(gateway, "_app_allows_egress", lambda _: True)
    monkeypatch.setattr("src.api.policy_optimization.get_llm", lambda *_: pytest.fail("scheduled work must not call LLM"))
    now = datetime.now(UTC)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(analyze, url, gateway, now=now) for _ in range(2)]
        results = [future.result() for future in futures]
    assert {key: value for result in results for key, value in result.items()} == {app_id: "skipped"}
    assert sum(bool(result) for result in results) == 1
    with open_postgres(url) as conn:
        row = conn.execute("SELECT * FROM f05_optimization_analysis").fetchone()
        assert row["attempts"] == 1 and row["outcome"]["reason"] == "no_app_policy"
        assert not OptimizationStore(conn, app_id).finish_analysis(row["period_start"], "wrong", "failed", {})



def test_bootstrap_checks_template_and_current_catalog_and_chat_timeout(f03_client, postgres_settings, monkeypatch):  # noqa: F811
    client, admin, _, models, app_id = f03_client
    url = postgres_settings.database_url
    monkeypatch.setattr(app.state.gateway, "_app_allows_egress", lambda _: True)
    monkeypatch.setitem(app.state._state, "policy_advisor_model", PolicyToolModel())
    path = _advisor(app_id)

    def ask(key):
        return client.post(path + "/policy-chat", headers={**admin, "Idempotency-Key": key},
                           json={"message": "Đề xuất policy đầu tiên"}).json()

    unconfigured = ask("no_template")
    assert unconfigured["proposal_id"] is None
    assert (unconfigured["outcome"], unconfigured["reason"]) == ("blocked", "no_approved_template")
    global_policy = save_policy(client, admin, policy_body(models))
    with open_postgres(url) as conn:
        conn.execute("INSERT INTO f03_active_policy (scope_key, version) VALUES ('global', %s)",
                     (global_policy["version"],))
    before_change = ask("old_catalog")
    assert before_change["proposal_id"]
    # Simulate a stale candidate at the same deduplication fingerprint.
    with open_postgres(url) as conn:
        conn.execute("""
            UPDATE f05_policy_proposals SET payload = jsonb_set(payload, '{candidate_hash}', to_jsonb('old'::text))
            WHERE id = %s
        """, (before_change["proposal_id"],))
    renewed = ask("same_fingerprint")
    assert renewed["proposal_id"] != before_change["proposal_id"]
    with open_postgres(url) as conn:
        rows = conn.execute("SELECT id, status, fingerprint FROM f05_policy_proposals ORDER BY status").fetchall()
        assert len(rows) == 2 and rows[0]["fingerprint"] == rows[1]["fingerprint"]
        assert {row["status"] for row in rows} == {"pending_review", "stale"}
    before_change = renewed
    disabled = client.patch(f"/api/v1/admin/models/{models[1]['id']}", headers=admin, json={"enabled": False})
    assert disabled.is_success
    assert client.get(path + "/policy-proposals/" + before_change["proposal_id"], headers=admin).json()["status"] == "stale"
    refreshed = ask("new_catalog")
    assert refreshed["proposal_id"] != before_change["proposal_id"]
    blocked = client.get(path + "/policy-proposals/" + refreshed["proposal_id"], headers=admin).json()
    assert blocked["validation"]["valid"] is False
    assert blocked["eligible"] is False
    result = client.post(path + "/policy-proposals/" + blocked["id"] + "/decision",
                         headers={**admin, "Idempotency-Key": "dismiss"}, json={
        "action": "dismiss", "expected_base_version": None, "expected_base_hash": None,
        "expected_preference_version": 0, "reason": "Dismiss this invalid candidate",
    })
    assert result.is_success and result.json()["draft_version"] is None

    class Unavailable:
        def invoke(self, _messages, *, tool_choice):
            raise TimeoutError()

    monkeypatch.setitem(app.state._state, "policy_advisor_model", Unavailable())
    assert ask("timeout")["status"] == "model_unavailable"
    assert read_active_snapshot(url, app_id).version == global_policy["version"]


@pytest.mark.parametrize("failure", ["policy", "database", "outside_tool"])
def test_chat_tool_and_setup_failures_leave_session_retryable(f03_client, monkeypatch, failure):  # noqa: F811
    from src.services.policy_optimization import PolicyAdvisor
    from src.services.policy_store import PolicyError

    client, admin, _, _, app_id = f03_client
    url = _advisor(app_id) + "/policy-chat"
    monkeypatch.setitem(app.state._state, "policy_advisor_model", PolicyToolModel())
    first = client.post(url, headers={**admin, "Idempotency-Key": "first"}, json={"message": "Bắt đầu"}).json()
    payload = {"session_id": first["session_id"], "message": "Tối ưu"}
    headers = {**admin, "Idempotency-Key": "retry"}
    with monkeypatch.context() as patch:
        error = (PolicyError(409, "INTERNAL", "private diagnostic") if failure == "policy"
                 else OperationalError("private diagnostic"))

        def fail(*args, **kwargs):
            raise error

        if failure == "outside_tool":
            patch.setattr("src.api.policy_optimization._chat_model", fail)
        else:
            patch.setattr(PolicyAdvisor, "prepare", fail)
        failed = client.post(url, headers=headers, json=payload)
        assert "private diagnostic" not in failed.text
        if failure == "outside_tool":
            assert failed.status_code == 503
        else:
            assert failed.status_code == 200 and failed.json()["status"] == "tool_error"
    retried = client.post(url, headers=headers, json=payload)
    assert retried.status_code == 200
    next_turn = client.post(url, headers={**admin, "Idempotency-Key": "next"}, json=payload)
    assert next_turn.status_code == 200 and next_turn.json()["session_id"] == first["session_id"]


def test_chat_analysis_reads_without_blocking_writes_and_rechecks_preferences(f03_client, postgres_settings, monkeypatch):  # noqa: F811
    from src.services.policy_optimization import PolicyAdvisor

    client, admin, _, models, app_id = f03_client
    url = postgres_settings.database_url
    global_policy = save_policy(client, admin, policy_body(models))
    monkeypatch.setattr(app.state.gateway, "_app_allows_egress", lambda _: True)
    monkeypatch.setitem(app.state._state, "policy_advisor_model", PolicyToolModel())
    with open_postgres(url) as conn:
        conn.execute("INSERT INTO f03_active_policy (scope_key, version) VALUES ('global', %s)",
                     (global_policy["version"],))
    compute = PolicyAdvisor.prepare

    def preferences_change_after_computing(self, *args, **kwargs):
        result = compute(self, *args, **kwargs)
        with open_postgres(url) as conn:
            unlocked = conn.execute("SELECT pg_try_advisory_xact_lock(135, 2) AS unlocked").fetchone()
            assert unlocked["unlocked"]
        assert client.patch(_advisor(app_id) + "/policy-preferences", headers=admin,
                            json={"confirmed": True, "expected_version": 0, "objective": "latency"}).is_success
        return result

    monkeypatch.setattr(PolicyAdvisor, "prepare", preferences_change_after_computing)
    result = client.post(_advisor(app_id) + "/policy-chat", headers={**admin, "Idempotency-Key": "race"},
                         json={"message": "Tạo policy"})
    assert result.is_success and "vừa đổi" in result.json()["answer"]
    assert client.get(_advisor(app_id) + "/policy-proposals", headers=admin).json()["items"] == []


@pytest.mark.parametrize(("tool", "question", "text"), [
    ("read_guardrail_context", "Có guardrail nào?", "Ứng dụng chưa có Guardrail Policy"),
    ("decline_off_topic", "Kể chuyện về mèo.", "Routing Policy và Guardrail Policy"),
])
def test_chat_stays_in_policy_scope(f03_client, monkeypatch, tool, question, text):  # noqa: F811
    client, admin, _, _, app_id = f03_client

    class PolicyModel:
        def invoke(self, _messages, *, tool_choice):
            calls = [{"name": tool, "args": {}, "id": "scope"}] if tool_choice == "required" else []
            return AIMessage(content="Generated story", tool_calls=calls)

    monkeypatch.setattr(app.state, "policy_advisor_model", PolicyModel(), raising=False)
    response = client.post(
        _advisor(app_id) + "/policy-chat", headers={**admin, "Idempotency-Key": "policy_scope"},
        json={"message": question},
    )
    assert response.status_code == 200
    turn = response.json()
    assert text in turn["answer"]
    assert "Generated story" not in turn["answer"]
    assert turn["tools"] == [tool]
    assert turn["proposal_id"] is None

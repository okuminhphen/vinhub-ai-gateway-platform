from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from time import monotonic, sleep

from langchain_core.messages import AIMessage

from src.core.db import open_postgres
from src.main import app
from tests.postgres.test_active_policy_gateway import pilot  # noqa: F401


def test_chat_records_each_model_call_and_replay_does_not_charge_twice(pilot, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pilot.settings, "model_classify", "gpt-5-nano")
    messages_seen = []

    class MeasuredModel:
        def invoke(self, messages, *, tool_choice):
            messages_seen.append(messages)
            assert "fixture@example.test" not in str(messages)
            usage = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                     "output_token_details": {"reasoning": 6}}
            tool_calls = [{"name": "read_policy_context", "args": {}, "id": "read"}] if tool_choice == "required" else []
            return AIMessage(content="", tool_calls=tool_calls, usage_metadata=usage,
                             response_metadata={"finish_reason": "tool_calls" if tool_calls else "stop"})

    monkeypatch.setitem(app.state._state, "policy_advisor_model", MeasuredModel())
    path = f"/api/v1/admin/applications/{pilot.app_id}/policy-chat"
    headers = {**pilot.admin, "Idempotency-Key": "metered_turn"}
    body = {"message": "Đọc policy của tôi. Email fixture@example.test"}
    response = pilot.client.post(path, headers=headers, json=body)
    assert response.is_success, response.text
    turn = response.json()
    assert turn["outcome"] == "answered"
    assert Decimal(turn["cost_usd"]) == Decimal("0.00028")
    assert turn["latency_ms"] >= 0
    assert pilot.client.post(path, headers=headers, json=body).json() == turn
    assert len(messages_seen) == 2

    with open_postgres(pilot.url) as conn:
        rows = conn.execute("""
            SELECT * FROM f05_policy_chat_model_calls
            WHERE application_id = %s AND session_id = %s ORDER BY call_number
        """, (pilot.app_id, turn["session_id"])).fetchall()
        assert [row["call_number"] for row in rows] == [1, 2]
        assert all(row["model_id"] == "gpt-5-nano" and row["status"] == "success" for row in rows)
        assert all(row["latency_ms"] >= 0 and row["cost_usd"] == Decimal("0.00014") for row in rows)
        assert [(row["prompt_tokens"], row["completion_tokens"], row["reasoning_tokens"]) for row in rows] == [
            (100, 20, 6), (100, 20, 6),
        ]
        assert [row["finish_reason"] for row in rows] == ["tool_calls", "stop"]
        assert [row["tools"] for row in rows] == [["read_policy_context"], []]
        assert not set(rows[0]) & {"message", "messages", "prompt", "content", "output"}
    history = pilot.client.get(f"{path}/{turn['session_id']}", headers=pilot.admin).json()["messages"]
    assert "[EMAIL]" in history[0]["content"]
    assert "fixture@example.test" not in history[0]["content"]
    assert pilot.client.delete(f"{path}/{turn['session_id']}", headers=pilot.admin).status_code == 204
    with open_postgres(pilot.url) as conn:
        remaining = conn.execute("SELECT count(*) AS n FROM f05_policy_chat_model_calls").fetchone()
        assert remaining["n"] == 0


def test_chat_failure_preserves_call_with_unknown_cost(pilot, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pilot.settings, "model_classify", "unpriced-model")

    class Broken:
        def invoke(self, _messages, *, tool_choice):
            raise TimeoutError("private provider diagnostic")

    monkeypatch.setitem(app.state._state, "policy_advisor_model", Broken())
    path = f"/api/v1/admin/applications/{pilot.app_id}/policy-chat"
    response = pilot.client.post(path, headers={**pilot.admin, "Idempotency-Key": "failed_metered_turn"},
                                 json={"message": "Tối ưu policy"})
    assert response.is_success
    assert "private provider diagnostic" not in response.text
    turn = response.json()
    assert turn["status"] == "model_unavailable"
    assert turn["cost_usd"] is None
    with open_postgres(pilot.url) as conn:
        row = conn.execute("SELECT * FROM f05_policy_chat_model_calls").fetchone()
        assert row["status"] == "error" and row["model_id"] == "unpriced-model"
        assert row["cost_usd"] is row["prompt_tokens"] is row["finish_reason"] is None


def test_model_telemetry_locks_session_before_turn(pilot):  # noqa: F811
    from src.evaluation.adapters.postgres_advisor import OptimizationStore
    from src.evaluation.advisor.chat import ChatModelCall

    with open_postgres(pilot.url) as conn:
        actor = conn.execute("SELECT id FROM users WHERE role = 'platform_admin' LIMIT 1").fetchone()["id"]
        store = OptimizationStore(conn, pilot.app_id)
        store.open_chat(actor, "chat_lock")
        claimed = store.claim_turn(actor, "chat_lock", "lock_turn", "hash")

    def record():
        with open_postgres(pilot.url) as conn:
            conn.execute("SET LOCAL application_name = 'advisor-telemetry-lock-fixture'")
            return OptimizationStore(conn, pilot.app_id).record_model_calls(
                actor, "chat_lock", "lock_turn", claimed, "fixture",
                [ChatModelCall(datetime.now(UTC), "error", 5)], None,
            )

    with ThreadPoolExecutor(max_workers=1) as pool:
        with open_postgres(pilot.url) as keep_session:
            OptimizationStore(keep_session, pilot.app_id).chat(actor, "chat_lock", lock=True)
            pending = pool.submit(record)
            deadline = monotonic() + 4
            while monotonic() < deadline:
                with open_postgres(pilot.url) as check:
                    blocked = check.execute("""
                        SELECT 1 FROM pg_stat_activity
                        WHERE application_name = 'advisor-telemetry-lock-fixture' AND wait_event_type = 'Lock'
                    """).fetchone()
                    if blocked:
                        check.execute("SELECT 1 FROM f05_policy_chat_turns WHERE session_id = 'chat_lock' FOR UPDATE NOWAIT")
                        break
                sleep(.02)
            else:
                raise AssertionError("Telemetry transaction did not wait for the session lock.")
        assert pending.result(timeout=4) is None

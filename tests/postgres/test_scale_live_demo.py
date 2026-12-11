"""F04 attempt data read by the paid-demo report without calling a provider."""

import httpx
import pytest

from eval import run_e2e_live_demo as demo
from eval.irt_demo_preflight import REQUIRED_MIGRATIONS
from eval.run_e2e_live_demo import read_trace
from src.db import migrate, open_postgres
from src.services.postgres_applications import PostgresApplicationStore


@pytest.mark.parametrize("migration", REQUIRED_MIGRATIONS)
def test_paid_preflight_refuses_missing_irt_migrations_before_chat(postgres_url, migration, tmp_path, monkeypatch, capsys):
    migrate(postgres_url)
    with open_postgres(postgres_url) as conn:
        conn.execute("DELETE FROM schema_migrations WHERE name = %s", (migration,))
    monkeypatch.setenv("P135_DEMO_DATABASE_URL", postgres_url)
    monkeypatch.setenv("P135_GATEWAY_KEY", "fixture-key")
    (tmp_path / "report.json").write_text("{}", encoding="utf-8")
    client = httpx.Client

    def respond(request):
        assert request.method == "GET"
        if request.url.path == "/ready":
            return httpx.Response(200)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "order_cheap_to_expensive": ["fixture"]})
        assert request.url.path == "/models"
        return httpx.Response(200, json={"models": [{"name": "fixture", "api_model": "qwen-flash"}]})

    monkeypatch.setattr(demo.httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    assert demo.main(["--confirm-spend", "--output-dir", str(tmp_path)]) == 2
    assert migration in capsys.readouterr().err
    assert (tmp_path / "report.json").read_text(encoding="utf-8") == "{}"


def test_demo_trace_counts_model_attempts_and_reads_first_error_in_attempt_order(postgres_url):
    migrate(postgres_url)
    store = PostgresApplicationStore(postgres_url)
    owner = store.add_user("demo-trace@example.test", "synthetic-test-pass", "ai_engineer")
    app = store.create_app(owner, "Paid demo trace fixture", None)
    with open_postgres(postgres_url) as conn:
        conn.execute("""
            INSERT INTO requests (id, application_id, created_at, status, cost_usd)
            VALUES ('req_demo_attempts', %s, now(), 'success', 0.003)
        """, (app.id,))
        conn.execute("""
            INSERT INTO request_attempts (request_id, attempt_number, model_id, dispatched_at,
                                          status, latency_ms, error_code, cost_usd)
            VALUES ('req_demo_attempts', 2, 'irt_alibaba-qwen-flash', now(), 'success', 40, NULL, 0.002),
                   ('req_demo_attempts', 1, 'irt_openai-gpt-5-6-luna', now(), 'error', 70, 'OUTPUT_TOKEN_LIMIT', 0.001)
        """)
        conn.execute("""
            INSERT INTO request_auxiliary_calls (request_id, attempt_number, model_id, dispatched_at,
                                                 status, latency_ms, cost_usd)
            VALUES ('req_demo_attempts', 1, 'fixture-classifier', now(), 'success', 10, 0)
        """)
        trace = read_trace(conn, app.id, "req_demo_attempts")
        assert trace is not None
        assert (trace["model_attempts"], trace["model_ms"], trace["first_attempt_error"]) == (2, 110, "OUTPUT_TOKEN_LIMIT")
        assert trace["unknown_cost"] is False

"""F04 attempt data read by the paid-demo report without calling a provider."""

from eval.run_e2e_live_demo import read_trace
from src.db import migrate, open_postgres
from src.services.postgres_applications import PostgresApplicationStore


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

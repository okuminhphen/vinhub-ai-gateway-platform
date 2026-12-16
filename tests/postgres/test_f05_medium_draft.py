"""The medium draft runs through the gateway with candidate, catalog and trace stored in PostgreSQL."""

from decimal import Decimal

from eval import run_medium_policy as medium
from eval.outcomes import read_rows
from src.core.db import open_postgres
from tests.test_services.test_eval_guards import live_run


def test_draft_trace_is_stored_and_read_back_without_activating_a_policy(postgres_url, tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", medium.APP_ID)
    monkeypatch.setattr(medium, "require_test_database", lambda _url: None)  # fixture đã cấp schema test riêng
    status, sent, _ = live_run(tmp_path, monkeypatch, database_url=postgres_url)
    assert status == "completed" and len(sent) == 3
    row = read_rows(tmp_path / "gateway_draft_medium_strong.jsonl")["case-medium"]
    assert row["trace_read_back"] is True and row["difficulty"] == "medium"
    assert row["policy_version"] == row["expected_policy_version"]
    assert row["selected_model"] == row["actual_model"] == medium.STRONG_MODEL
    assert Decimal(row["generator_cost_usd"]) > 0
    with open_postgres(postgres_url) as connection:
        stored = connection.execute(
            "SELECT application_id, difficulty, policy_version_id FROM requests WHERE id = %s",
            (row["request_id"],)).fetchone()
        activation_tables = [item["table_name"] for item in connection.execute("""
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = current_schema() AND table_name LIKE '%activ%'""").fetchall()]
        activations = sum(connection.execute(f"SELECT count(*) AS total FROM {name}").fetchone()["total"]
                          for name in activation_tables)
    assert stored["application_id"] == medium.APP_ID and stored["difficulty"] == "medium"
    assert stored["policy_version_id"] == row["policy_version"]
    assert activations == 0

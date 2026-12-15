"""Offline contract tests for the isolated benchmark."""

import gzip
import json

from eval.sla60.analyze import peak, quant, run
from eval.sla60.experiment import classify, delay
from eval.sla60.select_rate import choose


def test_delay():
    assert delay("A500", "example", 2, 1) == 15
    value = delay("Variable", "chat-gemini-4-carbon", 9, 1)
    assert 38.6709 * 0.8 <= value <= 38.6709 * 1.2
    assert value == delay("Variable", "gemini-4-carbon", 9, 1)


def test_admission_and_overlapping_thresholds():
    assert [classify(*args) for args in [(0, 0, 0, 0), (0, 0, 1, 0), (1, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1)]] == [
        "pass",
        "shed",
        "broken",
        "broken",
        "broken",
    ]
    assert peak([(1, 2), (1.1, 3), (2, 4)]) == 2
    assert quant([0, 1, 2, 3, 4]) == 4


def test_select_rate_excludes_shed_and_late():
    good = dict(ok=1, count=1, rate=40, errors=0, late=0)
    rows = dict(B100=good, B5000=dict(good, count=2, rate=70), S2000=good, S3000=dict(good, late=1))
    assert choose(rows) == (2000, 28)


def test_reconcile_http_db_and_mock(tmp_path):
    folder = tmp_path / "A"
    folder.mkdir()

    def lines(path, rows):
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))

    samples = [dict(t=t, cpu=5, ram=400, containers={}, health="200", oom=0) for t in range(20)]
    for f in ("health", "gcp"):
        lines(tmp_path / (f + ".jsonl"), samples)
    lines(folder / "mock.jsonl", [[1, 16, "A1", "id", "a", 15, 24, True, 1]])
    lines(folder / "end.jsonl", [[17, "A1", "id", {}]])
    lines(folder / "oom.jsonl", [])
    (folder / "pg.txt").write_text("3 0 0 0 0 0\n")
    (folder / "db.txt").write_text("id|15800|a|f|0.001|bypass|success|irt_router||1\n")
    (folder / "A1.time").write_text("[0,18]")
    with gzip.open(folder / "A1.jsonl.gz", "wt") as out:
        out.write(json.dumps(dict(id="id", sent=1, http=200, ok=True, i=0, t=0, ms=16000)))
    data = run(tmp_path, "A")
    assert data["runs"]["A1"]["f04_overhead_s"]["p95"] == 0.8
    assert data["runs"]["A1"]["irt_pct"] == 100
    assert data["external_llm_calls"] == data["real_llm_cost_usd"] == 0
    assert data["audit"]["A"]["mock_hash"] == data["audit"]["A"]["db_hash"]


def test_attempt_fallback_when_client_lacks_id():
    from eval.sla60.analyze import per_model

    server = [("x", {"index": 1})]
    db = {"x": ["41500", "fast", "t", "0", "bypass", "success", "irt_router"]}
    calls = {
        "x": [[0, 24, "Variable", "x", "slow", 37, 24, False, 1], [24, 41, "Variable", "x", "fast", 17, 24, True, 2]]
    }
    out = per_model([dict(i=1, http=200)], db, calls, server)
    assert out["slow"]["fallback_pct"] == 100
    assert out["slow"]["primary_at_cap"] == out["slow"]["primary_predicted_ge25"] == 1
    assert out["slow"]["primary_actual_ge25"] == 0
    assert out["fast"]["fallback_pct"] is None


def test_latency_inputs_match_public_table():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    directory = root / "router/artifacts/cost_latency"
    public, train = (
        json.loads((directory / (key + ".json")).read_text(encoding="utf8"))["models"]
        for key in ["latency_public", "cost_latency_table"]
    )
    estimates = json.loads((root / "eval/sla60/estimates.json").read_text())
    for model, values in public.items():
        tokens = 1993 if model == "deepseek-v4-flash" else train[model]["mean_completion_tokens_train"]
        assert estimates[model.removeprefix("chat-")] == round(values["ttfat_s"] + tokens / values["tok_s"], 4)


def test_cleanup_only_accepts_full_container_ids():
    import pytest

    from eval.sla60.run import checked_id

    with pytest.raises(RuntimeError):
        checked_id("smartroute-backend-1")
    assert checked_id("notice\n" + "b" * 64) == "b" * 64


def test_synthetic_thresholds_do_not_use_router_mix():
    from eval.sla60.analyze import scenarios

    rows = scenarios(12)
    assert rows["deepseek-v4-flash"]["ge25"] == rows["gemini-4-carbon"]["ge24"] == 12
    assert rows["claude-opus-5-5"]["ge24"] == 0

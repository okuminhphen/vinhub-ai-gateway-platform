import hashlib
import json
from decimal import Decimal

import pytest

from eval.guarded import BudgetLedger
from eval.run_router_heldout_final import STRATEGIES, claim, evaluate, load_sealed, summarize_result
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion


def test_wrong_hash_raises_before_parsing(tmp_path):
    path = tmp_path / "sealed.jsonl"
    path.write_bytes(b"not-json")
    with pytest.raises(ValueError, match="SHA-256 test niêm phong không khớp"):
        load_sealed(path, "0" * 64)


def test_claim_refuses_same_hash_even_without_completed_results(tmp_path):
    digest = "a" * 64
    first = claim(tmp_path, digest, {"threshold": .7}, 1)
    assert json.loads((first / "started.json").read_bytes())["cases"] == 1
    with pytest.raises(FileExistsError):
        claim(tmp_path, digest, {"threshold": .7}, 1)


def test_schema_error_has_no_sealed_prompt_or_id(tmp_path):
    path = tmp_path / "sealed.jsonl"
    payload = b'{"case_id":"sealed-id","prompt":"sealed-prompt","split":"test"}\n'
    path.write_bytes(payload)
    with pytest.raises(ValueError, match="sai schema") as error:
        load_sealed(path, hashlib.sha256(payload).hexdigest())
    assert "sealed-id" not in str(error.value) and "sealed-prompt" not in str(error.value)


def test_g_core_requires_complete_scoring_and_cost_coverage():
    rows = [
        {"strategy": strategy, "status": "correct", "usd": ".007" if strategy == "router_v2" else ".01",
         "selected_strong": False, "fallback": False}
        for strategy in STRATEGIES
    ]
    assert summarize_result(rows, 1)["g_core"] is True
    rows[-1]["usd"] = None
    assert summarize_result(rows, 1)["g_core"] is None


async def test_fixed_runs_f01_masks_pii_and_keeps_only_safe_measurements(tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "test_app")

    class Provider:
        async def invoke(self, model, payload):
            assert model == "gpt54_mini"
            assert "private@example.test" not in payload and "[EMAIL]" in payload
            return ProviderCompletion('{"result":2}', TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110))

    row = {"app_id": "test_app", "case_id": "private-id", "grading": "json",
           "prompt": "Chuyển 2 giờ. Liên hệ private@example.test", "answer": {"result": 2}}
    ledger = BudgetLedger(tmp_path / "ledger.jsonl", Decimal(".1"))
    result = await evaluate(row, 1, "fixed_strong", {"cheap": "oss120", "strong": "gpt54_mini"},
                            tmp_path / "not-used", ledger, Provider(), None, {})
    assert result["status"] == "correct" and Decimal(result["usd"]) == Decimal(".00012")
    combined = json.dumps(result) + ledger.path.read_text(encoding="utf-8")
    assert all(value not in combined for value in ("private-id", "private@example.test", "result"))

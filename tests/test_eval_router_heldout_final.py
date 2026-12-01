import hashlib
import json

import pytest

from eval.run_router_heldout_final import STRATEGIES, claim, load_sealed, summarize_result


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

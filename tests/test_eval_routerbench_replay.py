from decimal import Decimal

import pytest

from eval.fit_router_v2 import Sample
from eval.outcomes import Outcome
from eval.routerbench_replay import CHEAP, flatten, manifest_for, score


def test_manifest_is_deterministic_and_reserves_300_test_cases():
    samples = {str(i): Sample(str(i), str(i), "fixture", Outcome("correct"), Outcome("wrong")) for i in range(601)}
    params = {"csv_sha256": "csv", "source_sha256": "raw", "revision": "a" * 40}
    result = manifest_for(samples, 600, **params)
    assert result == manifest_for(dict(reversed(list(samples.items()))), 600, **params)
    assert len(result["dev"]) == len(result["test"]) == 300
    assert set(result["dev"]).isdisjoint(result["test"])
    with pytest.raises(ValueError, match="600"):
        manifest_for(samples, 599, **params)


def test_routerbench_scores_use_binary_results_and_historical_cost():
    assert score({CHEAP: "1.0", f"{CHEAP}|total_cost": ".001"}, CHEAP) == Outcome("correct", CHEAP, Decimal(".001"))
    assert score({CHEAP: ".5", f"{CHEAP}|total_cost": ".001"}, CHEAP) is None
    assert flatten('["Email foo@example.test", "Tóm tắt"]') == "Email [EMAIL]\nTóm tắt"

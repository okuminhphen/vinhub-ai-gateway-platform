from collections import Counter
from decimal import Decimal


def test_fixture_has_paired_cases_and_separate_splits(f05_samples):
    development, heldout = f05_samples["datasets"]
    assert len(development["cases"]) == len(heldout["cases"]) == 4
    assert {row["application_id"] for row in development["cases"]} == {"app_001", "app_002"}
    assert {row["lineage_group"] for row in development["cases"]}.isdisjoint(
        row["lineage_group"] for row in heldout["cases"]
    )
    pairs = Counter((row["case_id"], row["strategy"]) for row in f05_samples["results"])
    assert len(pairs) == 16 and set(pairs.values()) == {1}
    results = f05_samples["results"]
    assert any(row["latency_ms"] is None for row in results)
    assert any(row["latency_ms"] == 0 for row in results)
    assert any(row["outcome"] == "error" for row in results)
    assert any(len(row["attempts"]) == 2 for row in results)


def test_heldout_fixture_expected_quality_and_cost(f05_samples):
    rows = [row for row in f05_samples["results"] if row["case_id"].startswith("held")
            and row["strategy"] == "intelligent_router"]
    assert all(row["response"] == f"answer-{row['case_id'].split('_')[1]}" for row in rows)
    assert max(row["latency_ms"] for row in rows) == 1000
    tokens = sum(call["usage"]["prompt_tokens"] for row in rows for call in row["attempts"] + row["auxiliary_calls"])
    assert tokens * Decimal("8") / 1_000_000 == Decimal("0.005")


def test_gate_scenario_inputs_match_quickstart_without_issuing_evidence(f05_samples):
    from src.models.evaluation import EvaluationCase, RubricVersion
    from src.services.evaluation_scoring import RuleScorer

    cases = {row["case_id"]: EvaluationCase.model_validate(row) for row in f05_samples["datasets"][1]["cases"]}
    rubric = RubricVersion.model_validate(f05_samples["configs"]["rubric"])
    for scenario in f05_samples["gate_scenarios"].values():
        overrides = {(item["case_id"], item["strategy"]): item for item in scenario["overrides"]}
        rows = [{**row, **overrides.get((row["case_id"], row["strategy"]), {})}
                for row in f05_samples["results"] if row["case_id"] in cases and row["strategy"] == "intelligent_router"]
        scores = [RuleScorer().score(cases[row["case_id"]], row["response"], rubric).value for row in rows]
        assert sum(scores) / 4 == Decimal(str(scenario["expected_quality_mean"]))
        assert sum(scores) / 4 - 1 == Decimal(str(scenario["expected_quality_delta"]))
        assert sum(row["latency_ms"] is not None for row in rows) == scenario["expected_latency_available"]

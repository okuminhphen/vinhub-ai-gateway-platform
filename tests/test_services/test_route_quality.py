from eval.outcomes import bootstrap_diff, percentile
from eval.run_heldout_e2e import heldout_cases, pool, score
from eval.run_route_quality import load_cases


def test_cohort_prompts_match_the_matrix_input_hashes():
    cases = load_cases()
    assert len(cases) == 48
    assert all(case["hash_match"] for case in cases)


def test_heldout_set_is_disjoint_from_dev_and_has_no_rubric_or_tool_cases():
    cases = heldout_cases()
    dev_prompts = {case["prompt"] for case in pool().values() if case["split"] == "dev"}
    assert len(cases) == 64
    assert not dev_prompts & {case["prompt"] for case in cases}
    assert {case["scorer"][0] for case in cases} <= {"json", "reference"}


def test_scoring_and_statistics_helpers():
    case = {"scorer": ("json", {"record_id": "IT-101"})}
    assert score(case, '{"record_id": "IT-101"}')
    assert not score(case, '{"record_id": "IT-102"}')
    assert not score(case, None)
    assert percentile([10, 20, 30, 40], 0.5) == 20
    assert percentile([], 0.95) is None
    assert bootstrap_diff([1, 1, 1, 1], [1, 1, 1, 1]) == (0.0, 0.0)
    low, high = bootstrap_diff([0] * 20, [1] * 20)
    assert low == high == -1.0

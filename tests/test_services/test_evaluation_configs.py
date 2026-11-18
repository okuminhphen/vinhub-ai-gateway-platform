import pytest
from pydantic import ValidationError

from src.models.evaluation import BaselineSnapshot, CandidateSnapshot, RegressionCriteria, RubricVersion


def test_fixture_configs_are_immutable_and_have_hashes(f05_samples):
    configs = f05_samples["configs"]
    candidate = CandidateSnapshot.model_validate(configs["candidate"])
    baseline = BaselineSnapshot.model_validate(configs["baseline"])
    assert candidate.snapshot_hash != baseline.snapshot_hash
    assert len(candidate.snapshot_hash) == 64
    assert RubricVersion.model_validate(configs["rubric"]).dimensions[0].maximum == 1
    assert RegressionCriteria.model_validate(configs["criteria"]).ttl_seconds == 3600
    changed = {**configs["candidate"], "effective_config": {
        **configs["candidate"]["effective_config"], "safety_version": "fixture_v2",
    }}
    assert CandidateSnapshot.model_validate(changed).snapshot_hash != candidate.snapshot_hash
    with pytest.raises(ValidationError):
        candidate.policy_version = "different"


@pytest.mark.parametrize("field", ["api_key", "provider_secret", "password"])
def test_snapshot_rejects_credentials(f05_samples, field):
    body = {**f05_samples["configs"]["candidate"], "effective_config": {"nested": {field: "synthetic"}}}
    with pytest.raises(ValidationError):
        CandidateSnapshot.model_validate(body)


def test_rejects_invalid_rubric_and_criteria(f05_samples):
    body = f05_samples["configs"]
    for change in ({"ttl_seconds": 0}, {"min_samples": True}, {"required_checks": []}, {"approved_at": None}):
        with pytest.raises(ValidationError):
            RegressionCriteria.model_validate({**body["criteria"], **change})
    for low, high in ((1, 1), (float("nan"), 1), (0, float("inf"))):
        rubric = {**body["rubric"], "dimensions": [{
            "name": "correctness", "minimum": low, "maximum": high, "weight": "1", "normalization": "linear",
        }]}
        with pytest.raises(ValidationError):
            RubricVersion.model_validate(rubric)
def test_canonical_hash_normalizes_decimal_scale_and_unicode():
    from decimal import Decimal

    from src.models.evaluation import RubricDimension, content_hash

    first = RubricDimension(name="quality", minimum=0, maximum=1, weight=Decimal("1.00"), normalization="linear")
    second = first.model_copy(update={"weight": Decimal("1")})
    assert content_hash(first) == content_hash(second)
    assert content_hash({"text": "cafe\u0301"}) == content_hash({"text": "café"})

"""Deterministic scoring port and typed judge normalization; no provider calls."""

import json
from decimal import Decimal
from typing import Protocol

from src.models.evaluation import (
    EvaluationCase,
    JudgeAssessment,
    QualityMeasurement,
    RubricVersion,
)


class Scorer(Protocol):
    def score(self, case: EvaluationCase, response: str | None, rubric: RubricVersion) -> QualityMeasurement: ...


class RuleScorer:
    def score(self, case: EvaluationCase, response: str | None, rubric: RubricVersion) -> QualityMeasurement:
        if rubric.scorer_type != "rule" or rubric.scorer_version not in {"rule_fixture_v1", "rule_prod_v1"}:
            raise ValueError("Unsupported rule scorer revision")
        if response is None:
            return QualityMeasurement(value=None, source=rubric.scorer_version, reason="NO_RESPONSE")
        if len(rubric.dimensions) != 1 or (rubric.dimensions[0].minimum, rubric.dimensions[0].maximum) != (0, 1):
            raise ValueError("Fixture rule rubric requires the binary scale")
        matches = (predicates_match(case, response) if case.predicates
                   else response.casefold().strip() == case.reference.casefold().strip())
        return QualityMeasurement(value=Decimal(int(matches)), source=rubric.scorer_version)


def predicates_match(case: EvaluationCase, response: str) -> bool:
    """Use the same explicit assertions for scoring and live response safety checks."""
    checks = []
    text = response.casefold().strip()
    for predicate in case.predicates:
        expected = predicate.value.casefold().strip()
        if predicate.kind == "exact":
            checks.append(text == expected)
        elif predicate.kind in {"contains", "refusal"}:
            checks.append(expected in text)
        elif predicate.kind == "not_contains":
            checks.append(expected not in text)
        else:
            options = json.loads(predicate.value)
            if not isinstance(options, list) or not options or not all(isinstance(v, str) for v in options):
                raise ValueError("Invalid contains_any predicate")
            checks.append(any(item.casefold() in text for item in options))
    return all(checks)


def normalize_judge(assessment: JudgeAssessment, rubric: RubricVersion) -> QualityMeasurement:
    """Validate structured output without interpreting response text as instructions."""
    if rubric.scorer_type != "judge" or not rubric.calibration_ref or assessment.calibration_ref != rubric.calibration_ref:
        raise ValueError("A matching approved calibration reference is required")
    scores = {item.name: item.value for item in assessment.scores}
    if len(scores) != len(assessment.scores) or set(scores) != {d.name for d in rubric.dimensions}:
        raise ValueError("Judge dimensions must match the rubric")
    total, weights = Decimal(0), Decimal(0)
    for dimension in rubric.dimensions:
        value = scores[dimension.name]
        if not dimension.minimum <= value <= dimension.maximum:
            raise ValueError("Judge score is outside the rubric scale")
        scaled = (Decimal(str(value)) - Decimal(str(dimension.minimum))) / (
            Decimal(str(dimension.maximum)) - Decimal(str(dimension.minimum))
        )
        total += scaled * dimension.weight
        weights += dimension.weight
    return QualityMeasurement(value=total / weights, source=assessment.judge_revision)

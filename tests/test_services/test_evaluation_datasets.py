import json

import pytest
from pydantic import ValidationError

from src.models.evaluation import DatasetVersion, EvaluationCase
from src.services.evaluation_datasets import DatasetService
from src.services.evaluation_repository import (
    EvaluationConflictError,
    EvaluationValidationError,
    InMemoryEvaluationRepository,
)
from src.services.observability_access import ForbiddenError


def test_dataset_models_hash_canonical_content_and_preserve_null_labels(f05_samples):
    body = f05_samples["datasets"][0]
    parsed = DatasetVersion.model_validate(body)
    reordered = DatasetVersion.model_validate(json.loads(json.dumps(body, sort_keys=True)))
    assert parsed.content_hash == reordered.content_hash
    assert len(parsed.content_hash) == 64
    assert parsed.cases[0].input_hash != parsed.cases[1].input_hash
    assert parsed.status == "draft"
    missing = {**body["cases"][0], "difficulty": None, "task_type": None}
    assert EvaluationCase.model_validate(missing).difficulty is None
    with pytest.raises(ValidationError):
        parsed.version = "changed"


@pytest.mark.parametrize("change", [
    {"messages": []}, {"difficulty": "advanced"}, {"reference": None, "predicates": []},
    {"application_id": ""}, {"messages": [{"role": "unknown", "content": "text"}]},
])
def test_case_validation(f05_samples, change):
    with pytest.raises(ValidationError):
        EvaluationCase.model_validate({**f05_samples["datasets"][0]["cases"][0], **change})


def test_duplicate_case_rejected(f05_samples):
    body = f05_samples["datasets"][0]
    with pytest.raises(ValidationError):
        DatasetVersion.model_validate({**body, "cases": body["cases"] + [body["cases"][0]]})


def test_publish_blocks_cross_split_input_and_lineage(f05_samples):
    repository = InMemoryEvaluationRepository()
    service = DatasetService(repository)
    development, heldout = f05_samples["datasets"]
    service.create(development)
    service.publish(development["dataset_id"], development["version"])
    service.create(heldout)
    service.publish(heldout["dataset_id"], heldout["version"])
    for field in ("messages", "lineage_group"):
        bad = json.loads(json.dumps(heldout))
        bad["version"] = f"bad_{field}"
        bad["cases"][0][field] = development["cases"][0][field]
        service.create(bad)
        with pytest.raises(EvaluationConflictError):
            service.publish(bad["dataset_id"], bad["version"])
    with pytest.raises(ForbiddenError):
        service.cases(heldout["dataset_id"], heldout["version"], evaluator=False)
    assert len(service.cases(heldout["dataset_id"], heldout["version"], evaluator=True)) == 4


def test_dataset_import_formats_and_redaction(f05_samples):
    service = DatasetService(InMemoryEvaluationRepository())
    manifest = {key: value for key, value in f05_samples["datasets"][0].items() if key != "cases"}
    raw = {"id": "legacy_case", "query": "email person@example.test key sk-abcdefghijklmnopqrstuv",
           "must": ["answer"], "must_not": ["unsafe"], "expect_refusal": False}
    result = service.import_text(json.dumps(raw), "legacy_jsonl", manifest, "app_001")
    assert "person@example.test" not in result.model_dump_json()
    assert "sk-abcdefghijklmnopqrstuv" not in result.model_dump_json()
    service.create(result.model_dump(mode="json", exclude_computed_fields=True))
    with pytest.raises(EvaluationValidationError):
        service.import_text(json.dumps(raw), "f05_jsonl", manifest, "app_001")
    yaml_text = "cases:\n  - id: old\n    query: question\n    expected:\n      contains_any: [answer, response]\n"
    parsed = service.import_text(yaml_text, "legacy_yaml", manifest, "app_001")
    assert parsed.cases[0].predicates[0].kind == "contains_any"
    f05_case = f05_samples["datasets"][0]["cases"][0]
    imported = service.import_text(json.dumps(f05_case), "f05_jsonl", manifest, "app_001")
    assert imported.cases[0].input_hash == EvaluationCase.model_validate(f05_case).input_hash
    changed = {**f05_case, "messages": [{"role": "user", "content": "Different input"}]}
    assert EvaluationCase.model_validate(changed).input_hash != imported.cases[0].input_hash

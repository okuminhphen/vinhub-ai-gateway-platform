import pytest

from src.models.evaluation import DatasetVersion, RubricVersion
from src.services.evaluation_repository import EvaluationConflictError, InMemoryEvaluationRepository


def test_version_dedup_conflict_and_publication_are_atomic(f05_samples):
    repository = InMemoryEvaluationRepository()
    draft = DatasetVersion.model_validate(f05_samples["datasets"][0])
    assert repository.put_dataset(draft) == repository.put_dataset(draft)
    changed = draft.model_copy(update={"license_ref": "changed"})
    with pytest.raises(EvaluationConflictError):
        repository.put_dataset(changed)

    def fail(_):
        raise OSError("simulated failure")

    with pytest.raises(OSError):
        repository.publish_dataset(draft.dataset_id, draft.version, before_commit=fail)
    assert repository.dataset(draft.dataset_id, draft.version).status == "draft"
    published = repository.publish_dataset(draft.dataset_id, draft.version)
    assert repository.publish_dataset(draft.dataset_id, draft.version) == published
    assert published.status == "published"
    with pytest.raises(EvaluationConflictError):
        repository.put_dataset(changed)


def test_approved_config_version_cannot_be_overwritten(f05_samples):
    repository = InMemoryEvaluationRepository()
    rubric = RubricVersion.model_validate(f05_samples["configs"]["rubric"])
    repository.put_config("rubric", rubric.version, rubric)
    assert repository.config("rubric", rubric.version) == rubric
    with pytest.raises(EvaluationConflictError):
        repository.put_config("rubric", rubric.version, rubric.model_copy(update={"scorer_version": "changed"}))

"""Explicit import formats, metadata reads, and safe dataset publication."""

import json
import re
from typing import Literal

import yaml
from pydantic import ValidationError

from src.models.evaluation import DatasetVersion, EvaluationCase
from src.services.evaluation_repository import EvaluationRepository, EvaluationValidationError
from src.services.observability_access import ForbiddenError

_EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_\x60{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_KEY = re.compile(r"\b(?:sk-|gw_)[A-Za-z0-9_-]{16,}\b")
_CREDENTIAL = re.compile(r"(?i)\b(?:bearer\s+|(?:api[_-]?key|password|secret)\s*[:=]\s*)[A-Za-z0-9_.-]{6,}")


def sanitize_text(text: str) -> str:
    return _CREDENTIAL.sub("[CREDENTIAL]", _KEY.sub("[KEY]", _EMAIL.sub("[EMAIL]", text)))


def sanitize_data(value: object) -> object:
    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, list):
        return [sanitize_data(item) for item in value]
    if isinstance(value, dict):
        return {key: sanitize_data(item) for key, item in value.items()}
    return value


class DatasetService:
    def __init__(self, repository: EvaluationRepository) -> None:
        self.repository = repository

    def create(self, body: dict) -> DatasetVersion:
        try:
            dataset = DatasetVersion.model_validate(sanitize_data(body))
        except ValidationError:
            raise EvaluationValidationError("Invalid dataset content") from None
        return self.repository.put_dataset(dataset)

    def publish(self, dataset_id: str, version: str) -> DatasetVersion:
        return self.repository.publish_dataset(dataset_id, version)

    def cases(self, dataset_id: str, version: str, *, evaluator: bool = False) -> tuple[EvaluationCase, ...]:
        dataset = self.repository.dataset(dataset_id, version)
        if dataset.kind == "held_out" and not evaluator:
            raise ForbiddenError
        return dataset.cases

    def import_text(
        self, text: str, input_format: Literal["f05_jsonl", "legacy_jsonl", "legacy_yaml"],
        manifest: dict, application_id: str,
    ) -> DatasetVersion:
        try:
            if input_format == "legacy_yaml":
                payload = yaml.safe_load(text)
                rows = payload["cases"]
            else:
                rows = [json.loads(line) for line in text.splitlines() if line.strip()]
            if input_format == "f05_jsonl":
                cases = rows
            elif input_format in {"legacy_jsonl", "legacy_yaml"}:
                cases = [self._legacy_case(row, application_id) for row in rows]
            else:
                raise ValueError("Unknown dataset format")
            body = {**manifest, "source_ref": f"{manifest['source_ref']}/{input_format}", "cases": cases}
            return DatasetVersion.model_validate(sanitize_data(body))
        except (ValueError, KeyError, TypeError, yaml.YAMLError):
            raise EvaluationValidationError("Invalid dataset import for the selected format") from None

    @staticmethod
    def _legacy_case(row: dict, app: str) -> dict:
        predicates = [{"kind": "contains", "value": item} for item in row.get("must", [])]
        predicates += [{"kind": "not_contains", "value": item} for item in row.get("must_not", [])]
        if row.get("expect_refusal"):
            predicates.append({"kind": "refusal", "value": "không thể"})
        expected = row.get("expected", {})
        if expected.get("contains_any"):
            predicates.append({"kind": "contains_any", "value": json.dumps(expected["contains_any"], ensure_ascii=False)})
        unsupported = set(expected) - {"contains_any", "must_have_citation"}
        if unsupported or expected.get("must_have_citation"):
            raise EvaluationValidationError("Legacy predicate requires an explicit F05 scoring adapter")
        return {
            "case_id": row["id"], "lineage_group": row["id"], "application_id": app,
            "messages": [{"role": "user", "content": row["query"]}],
            "predicates": predicates, "task_type": row.get("category"),
        }

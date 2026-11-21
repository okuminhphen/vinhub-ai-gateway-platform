"""Test-only bridge from F05 fixture results to the current F03 gate port."""

import json
from datetime import datetime

from src.models.evaluation import GateBinding, content_hash
from src.models.policy import GateReport, PolicyVersion
from src.services.evaluation_gate import GateRejectedError, GateResolver
from src.services.observability_access import NotFoundError
from tests.fixtures.f05.runtime import FixtureRuntime


def server_binding(runtime):
    """Accepted references come from the F03 server catalog, independent of evidence input."""
    candidate, baseline = runtime.runner.candidate, runtime.runner.baseline
    dataset = runtime.repository.dataset("team_synthetic", "heldout_fixture_v1")
    rubric = runtime.repository.config("rubric", "rubric_fixture_v1")
    criteria = runtime.repository.config("criteria", "criteria_fixture_v1")
    return GateBinding(
        policy_id=candidate.policy_id, policy_version=candidate.policy_version,
        candidate_snapshot_hash=candidate.snapshot_hash, scope=runtime.runner.scope,
        baseline_model_id=baseline.baseline_model_id, baseline_model_revision=baseline.model_revisions[0].revision,
        baseline_snapshot_hash=baseline.snapshot_hash, execution_settings_hash=content_hash(runtime.runner.settings),
        dataset_id=dataset.dataset_id, dataset_version=dataset.version, dataset_content_hash=dataset.content_hash,
        dataset_split=dataset.kind, rubric_version=rubric.version, rubric_hash=rubric.content_hash,
        scorer_version=rubric.scorer_version, scorer_type=rubric.scorer_type, calibration_ref=rubric.calibration_ref,
        criteria_version=criteria.version, criteria_hash=criteria.content_hash, criteria_approved_at=criteria.approved_at,
    )


class FixtureF03Gate:
    """Bind fixture reports to the F03 policy supplied by the test server."""

    def __init__(self):
        self.sources: list[tuple[FixtureRuntime, PolicyVersion, GateBinding]] = []

    def add_source(self, runtime: FixtureRuntime, version: PolicyVersion) -> None:
        candidate = runtime.runner.candidate
        if (candidate.policy_id, candidate.policy_version) != (version.policy_id, version.version):
            raise ValueError("Fixture candidate must match the F03 policy version")
        if json.loads(candidate.effective_config).get("f03_config_hash") != version.snapshot.config_hash:
            raise ValueError("Fixture candidate must pin the F03 config hash")
        self.sources.append((runtime, version, server_binding(runtime)))

    def get_report(self, evaluation_run_id: str, *, candidate: PolicyVersion, now: datetime) -> GateReport | None:
        for runtime, version, expected in self.sources:
            try:
                run, evidence = runtime.repository.gate_record(evaluation_run_id)
            except NotFoundError:
                continue
            try:
                GateResolver(runtime.repository, production=False).resolve_gate(
                    evaluation_run_id, expected, runtime.clock(),
                )
            except GateRejectedError as error:
                # The legacy F03 port can represent a measured failure, and
                # rejects all invalid, expired or mismatched records as missing.
                if error.reason_code not in {"GATE_FAILED", "INSUFFICIENT_DATA"}:
                    return None
            return GateReport(
                evaluation_run_id=evaluation_run_id, kind=run.request.kind, run_status=run.status,
                status=evidence.regression.status, policy_version=version.version,
                config_hash=version.snapshot.config_hash, dataset_version=expected.dataset_version,
                held_out=expected.dataset_split == "held_out", criteria_version=expected.criteria_version,
                valid_until=evidence.valid_until,
            )
        return None

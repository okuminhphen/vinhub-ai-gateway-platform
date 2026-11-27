"""Shared helper to construct CandidateExecutor without importing CLI argparse entrypoint."""

from __future__ import annotations

from src.config import Settings
from src.models.policy import PolicyVersion
from src.services.active_gateway import ActiveRoutingSettings
from src.services.evaluation_runner import ExecutionPort


def build_candidate_executor(
    settings: Settings,
    config: ActiveRoutingSettings,
    candidate: PolicyVersion,
) -> ExecutionPort:
    from src.manage_regression import CandidateExecutor

    return CandidateExecutor(settings, config, candidate)

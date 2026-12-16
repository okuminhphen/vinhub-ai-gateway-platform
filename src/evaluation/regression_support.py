"""Shared helper to construct CandidateExecutor without importing CLI argparse entrypoint."""

from __future__ import annotations

from src.core.config import Settings
from src.evaluation.runner import ExecutionPort
from src.gateway.active_gateway import ActiveRoutingSettings
from src.models.policy import PolicyVersion


def build_candidate_executor(
    settings: Settings,
    config: ActiveRoutingSettings,
    candidate: PolicyVersion,
) -> ExecutionPort:
    from src.manage_regression import CandidateExecutor

    return CandidateExecutor(settings, config, candidate)

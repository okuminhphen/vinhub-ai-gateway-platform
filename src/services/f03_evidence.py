"""F03 adapter for the server-owned F05 regression resolver."""

from collections.abc import Callable
from datetime import datetime

from src.models.policy import GateReport, PolicyVersion
from src.services.evaluation_gate import GateRejectedError, GateResolver, RegressionApproval
from src.services.policy_store import conflict


class F05GateProvider:
    def __init__(
        self,
        resolver: GateResolver,
        approval_for: Callable[[PolicyVersion], RegressionApproval | None],
    ):
        self.resolver = resolver
        self.approval_for = approval_for

    def get_report(self, evaluation_run_id: str, *, candidate: PolicyVersion, now: datetime) -> GateReport | None:
        # Rebuild from the saved candidate and the approved F05 execution profile.
        approval = self.approval_for(candidate)
        if approval is None:
            return None
        binding = approval.binding
        snapshot = candidate.snapshot
        if (binding.policy_id != candidate.policy_id or binding.policy_version != candidate.version
                or approval.f03_config_hash != snapshot.config_hash
                or (snapshot.application_id is not None and binding.scope != (snapshot.application_id,))):
            raise conflict("EVIDENCE_VERSION_MISMATCH", "Cấu hình hồi quy không khớp với phiên bản policy.")

        try:
            evidence = self.resolver.resolve_gate(evaluation_run_id, binding, now, approval=approval)
        except GateRejectedError as error:
            raise conflict(error.reason_code, "Bằng chứng hồi quy F05 không đủ điều kiện.") from None
        if not evidence.eligible_for_production or evidence.execution_mode != "live":
            raise conflict("NON_PRODUCTION_SOURCE", "Bằng chứng hồi quy chưa được duyệt cho production.")
        if snapshot.application_id is None and binding.scope != ("global",):
            raise conflict("EVIDENCE_VERSION_MISMATCH", "Bằng chứng hồi quy global policy phải thuộc phạm vi global.")

        return GateReport(
            evaluation_run_id=evidence.evaluation_run_id,
            kind=evidence.kind,
            run_status=evidence.run_status,
            status=evidence.regression.status,
            policy_version=binding.policy_version,
            config_hash=snapshot.config_hash,
            dataset_version=binding.dataset_version,
            held_out=binding.dataset_split == "held_out",
            criteria_version=binding.criteria_version,
            valid_until=evidence.valid_until,
        )

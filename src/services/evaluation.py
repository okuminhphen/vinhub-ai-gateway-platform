"""F05 — dataset có phiên bản, benchmark hai chiến lược, regression gate.

Điểm tích hợp (đều là seam inject được, F01/F03 nối vào sau):
- `StrategyFactory`: dựng Fixed Model và Intelligent Routing (F01) chạy một case.
- `candidate_snapshot`: lấy snapshot ứng viên từ F03 để gắn đúng version + hash.
- Bản thân service này là `GateEvidenceProvider` của F03 (`get_report`).

Nguyên tắc gate: thiếu số đo cho BẤT KỲ tiêu chí bắt buộc nào → insufficient_data,
không bao giờ `pass`. Held-out chỉ dùng cho regression, không dùng benchmark/tune.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Protocol

from src.models.evaluation import (
    FIXED,
    ROUTING,
    CaseOutcome,
    CaseResult,
    Criteria,
    CriteriaCreate,
    DatasetCreate,
    DatasetSummary,
    DatasetVersion,
    EvalCase,
    EvaluationRun,
    GateCheck,
    GroupFinding,
    RegressionVerdict,
    RunCreate,
    SharedReport,
    StrategyResult,
)
from src.models.policy import Actor, GateReport, PolicySnapshot
from src.services.monitoring import AppAccess
from src.services.policy_store import (
    PolicyError,
    PolicyStore,
    conflict,
    not_found,
    require_admin,
)

PREVIEW_CHARS = 160
# Ngưỡng đánh dấu nhóm "cần xem xét" so với trung bình toàn run.
LOW_QUALITY_GAP = 0.15
HIGH_COST_FACTOR = Decimal("1.5")
SLOW_FACTOR = 1.5

_PII_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[EMAIL]"),
    (re.compile(r"\b(?:\d[ -]?){13,16}\b"), "[CARD]"),
    (re.compile(r"(?<!\w)\+?\d[\d ().-]{7,}\d"), "[PHONE]"),
]


def mask_pii(text: str | None) -> str | None:
    """Che PII trước khi lưu dữ liệu đánh giá/báo cáo."""
    if text is None:
        return None
    for pattern, token in _PII_PATTERNS:
        text = pattern.sub(token, text)
    return text


class Strategy(Protocol):
    async def run(self, case: EvalCase) -> CaseOutcome: ...


class StrategyFactory(Protocol):
    def fixed(self, model_id: str) -> Strategy: ...

    def routing(self, snapshot: PolicySnapshot) -> Strategy: ...


Scorer = Callable[[EvalCase, str], float | None]


def reference_scorer(case: EvalCase, answer: str) -> float | None:
    """1.0 nếu câu trả lời chứa đáp án tham chiếu, 0.0 nếu không; None khi không có tham chiếu."""
    if case.reference is None:
        return None
    norm = lambda s: " ".join(s.lower().split())  # noqa: E731
    return 1.0 if norm(case.reference) in norm(answer) else 0.0


class EvaluationService:
    def __init__(
        self,
        store: PolicyStore,
        access: AppAccess,
        strategies: StrategyFactory,
        candidate_snapshot: Callable[[str], PolicySnapshot],
        scorer: Scorer = reference_scorer,
    ):
        self.store = store
        self.access = access
        self.strategies = strategies
        self.candidate_snapshot = candidate_snapshot
        self.scorer = scorer
        self.datasets: dict[str, DatasetVersion] = {}
        self.criteria: dict[str, Criteria] = {}
        self.runs: dict[str, EvaluationRun] = {}

    # ── dataset & tiêu chí ──
    def create_dataset(self, actor: Actor, data: DatasetCreate) -> DatasetSummary:
        require_admin(actor)
        with self.store.lock:
            if any(d.name == data.name and d.version == data.version for d in self.datasets.values()):
                raise conflict("DUPLICATE_DATASET", "Phiên bản dataset đã tồn tại.")
            canonical = json.dumps(
                [c.model_dump() for c in data.cases], sort_keys=True, separators=(",", ":")
            )
            dataset = DatasetVersion(
                id=self.store.next_id("dataset"),
                name=data.name,
                version=data.version,
                kind=data.kind,
                content_hash=hashlib.sha256(canonical.encode()).hexdigest(),
                cases=data.cases,
                created_by=actor.id,
                created_at=self.store.now(),
            )
            self.datasets[dataset.id] = dataset
            self.store.record_audit(
                actor, "dataset.create", "dataset", dataset.id,
                after={"name": dataset.name, "version": dataset.version, "kind": dataset.kind},
            )
            return self._dataset_summary(dataset)

    def list_datasets(self, actor: Actor) -> list[DatasetSummary]:
        require_admin(actor)
        return [self._dataset_summary(d) for d in self.datasets.values()]

    def register_criteria(self, actor: Actor, data: CriteriaCreate) -> Criteria:
        require_admin(actor)
        with self.store.lock:
            if data.version in self.criteria:
                raise conflict("DUPLICATE_CRITERIA", "Phiên bản tiêu chí đã tồn tại (bất biến).")
            criteria = Criteria(created_by=actor.id, created_at=self.store.now(), **data.model_dump())
            self.criteria[criteria.version] = criteria
            self.store.record_audit(
                actor, "criteria.create", "criteria", criteria.version,
                after=criteria.model_dump(mode="json"),
            )
            return criteria.model_copy(deep=True)

    # ── chạy ──
    async def run(self, actor: Actor, req: RunCreate) -> EvaluationRun:
        require_admin(actor)
        dataset = self.datasets.get(req.dataset_id)
        if dataset is None:
            raise not_found("dataset")
        snapshot = self.candidate_snapshot(req.policy_version)

        criteria: Criteria | None = None
        if req.kind == "regression":
            if dataset.kind != "held_out":
                raise _bad("Regression chỉ chạy trên dataset held-out.")
            criteria = self.criteria.get(req.criteria_version or "")
            if criteria is None:
                raise _bad("Regression cần một phiên bản tiêu chí đã đăng ký.")
        else:
            if dataset.kind == "held_out":
                raise _bad("Held-out không dùng cho benchmark/điều chỉnh policy.")
            if not req.baseline_model_id:
                raise _bad("Benchmark cần baseline_model_id (Fixed Model).")

        with self.store.lock:
            run = EvaluationRun(
                id=self.store.next_id("eval"),
                kind=req.kind,
                status="running",
                dataset_id=dataset.id,
                dataset_name=dataset.name,
                dataset_version=dataset.version,
                dataset_kind=dataset.kind,
                dataset_hash=dataset.content_hash,
                policy_version=snapshot.version,
                config_hash=snapshot.config_hash,
                baseline_model_id=req.baseline_model_id,
                criteria_version=criteria.version if criteria else None,
                started_at=self.store.now(),
                created_by=actor.id,
            )
            self.runs[run.id] = run

        strategies: dict[str, Strategy] = {ROUTING: self.strategies.routing(snapshot)}
        if req.kind == "benchmark":
            strategies = {FIXED: self.strategies.fixed(req.baseline_model_id or ""), **strategies}

        try:
            results: list[CaseResult] = []
            for name, strategy in strategies.items():
                for case in dataset.cases:  # cùng tập case, cùng scorer cho mọi chiến lược
                    results.append(await self._run_case(name, strategy, case))
        except Exception:  # noqa: BLE001 — lỗi hạ tầng của chính run, không lộ chi tiết
            with self.store.lock:
                run.status = "failed"
                run.error_code = "run_failed"
                run.completed_at = self.store.now()
            return run.model_copy(deep=True)

        with self.store.lock:
            run.cases = results
            run.results = {name: self._aggregate(name, results) for name in strategies}
            run.findings = self._findings(results, run.results[ROUTING])
            run.completed_at = self.store.now()
            if criteria is not None:
                run.regression = self._judge(criteria, run.results[ROUTING])
                run.valid_until = run.completed_at + timedelta(hours=criteria.validity_hours)
            run.status = "completed"
            self.store.record_audit(
                actor, f"evaluation.{req.kind}", "evaluation_run", run.id,
                after={"policy_version": run.policy_version, "dataset": dataset.id},
            )
            return run.model_copy(deep=True)

    async def _run_case(self, name: str, strategy: Strategy, case: EvalCase) -> CaseResult:
        try:
            outcome = await strategy.run(case)
        except Exception:  # noqa: BLE001 — ca lỗi vẫn phải hiện trong báo cáo
            outcome = CaseOutcome(error_code="strategy_exception")
        ok = outcome.error_code is None and outcome.answer is not None
        quality = self.scorer(case, outcome.answer) if ok else None
        return CaseResult(
            case_id=case.id,
            strategy=name,
            task_type=case.task_type,
            model_id=outcome.model_id,
            success=ok,
            quality=quality,
            cost_usd=outcome.cost_usd,
            latency_ms=outcome.latency_ms,
            safe=outcome.safe,
            error_code=outcome.error_code,
            answer_preview=(mask_pii(outcome.answer) or "")[:PREVIEW_CHARS] if ok else None,
            trace_request_id=outcome.trace_request_id,
        )

    # ── tổng hợp ──
    @staticmethod
    def _aggregate(name: str, all_results: list[CaseResult]) -> StrategyResult:
        rows = [r for r in all_results if r.strategy == name]
        n = len(rows)
        q = [r.quality for r in rows if r.quality is not None]
        costs = [r.cost_usd for r in rows if r.cost_usd is not None]
        lats = [r.latency_ms for r in rows if r.latency_ms is not None]
        safes = [r.safe for r in rows if r.safe is not None]
        dist: dict[str, int] = {}
        for r in rows:
            if r.model_id:
                dist[r.model_id] = dist.get(r.model_id, 0) + 1
        return StrategyResult(
            strategy=name,
            cases=n,
            success_rate=sum(r.success for r in rows) / n if n else None,
            quality=sum(q) / len(q) if q else None,
            quality_coverage=len(q),
            total_cost_usd=sum(costs, Decimal(0)) if costs else None,
            cost_coverage=len(costs),
            avg_latency_ms=sum(lats) / len(lats) if lats else None,
            latency_coverage=len(lats),
            safety_rate=sum(safes) / len(safes) if safes else None,
            safety_coverage=len(safes),
            routing_distribution=dist,
        )

    @staticmethod
    def _findings(results: list[CaseResult], routing: StrategyResult) -> list[GroupFinding]:
        rows = [r for r in results if r.strategy == ROUTING]
        out: list[GroupFinding] = []
        avg_cost_all = (
            routing.total_cost_usd / routing.cost_coverage
            if routing.total_cost_usd is not None and routing.cost_coverage
            else None
        )
        for group_type, key in (("task_type", lambda r: r.task_type), ("model", lambda r: r.model_id)):
            groups: dict[str, list[CaseResult]] = {}
            for r in rows:
                k = key(r)
                if k:
                    groups.setdefault(k, []).append(r)
            for group, members in sorted(groups.items()):
                q = [m.quality for m in members if m.quality is not None]
                c = [m.cost_usd for m in members if m.cost_usd is not None]
                lat = [m.latency_ms for m in members if m.latency_ms is not None]
                quality = sum(q) / len(q) if q else None
                avg_cost = sum(c, Decimal(0)) / len(c) if c else None
                avg_lat = sum(lat) / len(lat) if lat else None
                reasons = []
                if quality is not None and routing.quality is not None and (
                    quality < routing.quality - LOW_QUALITY_GAP
                ):
                    reasons.append("low_quality")
                if avg_cost is not None and avg_cost_all and avg_cost > avg_cost_all * HIGH_COST_FACTOR:
                    reasons.append("high_cost")
                if avg_lat is not None and routing.avg_latency_ms and (
                    avg_lat > routing.avg_latency_ms * SLOW_FACTOR
                ):
                    reasons.append("slow")
                if reasons:
                    out.append(
                        GroupFinding(
                            group_type=group_type, group=group, reasons=reasons,
                            quality=quality, avg_cost_usd=avg_cost, avg_latency_ms=avg_lat,
                            case_ids=[m.case_id for m in members],
                        )
                    )
        return out

    @staticmethod
    def _judge(criteria: Criteria, res: StrategyResult) -> RegressionVerdict:
        def check(metric, required, value, limit, ok_fn) -> GateCheck:
            ok = None if value is None or limit is None else ok_fn(value, limit)
            return GateCheck(
                metric=metric, required=required,
                value=None if value is None else float(value),
                limit=None if limit is None else float(limit), ok=ok,
            )

        req = set(criteria.required)
        checks = [
            check("quality", "quality" in req, res.quality, criteria.min_quality, lambda v, lim: v >= lim),
            check("cost", "cost" in req, res.total_cost_usd, criteria.max_total_cost_usd, lambda v, lim: v <= lim),
            check("latency", "latency" in req, res.avg_latency_ms, criteria.max_avg_latency_ms, lambda v, lim: v <= lim),
            check("safety", "safety" in req, res.safety_rate, criteria.min_safety_rate, lambda v, lim: v >= lim),
            check("success", "success" in req, res.success_rate, criteria.min_success_rate, lambda v, lim: v >= lim),
        ]
        missing = [c.metric for c in checks if c.required and c.ok is None]
        failed = any(c.ok is False for c in checks if c.required)
        if failed:
            status = "fail"  # một chỉ tiêu không đạt thì FAIL dù chỉ tiêu khác còn thiếu
        elif missing:
            status = "insufficient_data"
        else:
            status = "pass"
        return RegressionVerdict(status=status, checks=checks, missing=missing)

    # ── đọc / chia sẻ ──
    def get_run(self, actor: Actor, run_id: str) -> EvaluationRun:
        require_admin(actor)
        run = self.runs.get(run_id)
        if run is None:
            raise not_found("lần chạy")
        return run.model_copy(deep=True)

    def list_runs(self, actor: Actor) -> list[EvaluationRun]:
        require_admin(actor)
        return [r.model_copy(deep=True) for r in self.runs.values()]

    def share(self, actor: Actor, run_id: str, app_ids: list[str]) -> EvaluationRun:
        require_admin(actor)
        with self.store.lock:
            run = self.runs.get(run_id)
            if run is None:
                raise not_found("lần chạy")
            run.shared_app_ids = sorted(set(app_ids))
            self.store.record_audit(
                actor, "evaluation.share", "evaluation_run", run_id, after={"apps": run.shared_app_ids}
            )
            return run.model_copy(deep=True)

    def list_shared(self, actor: Actor) -> list[SharedReport]:
        return [self._shared_view(r) for r in self.runs.values() if self._can_view(actor, r)]

    def get_shared(self, actor: Actor, run_id: str) -> SharedReport:
        run = self.runs.get(run_id)
        if run is None or not self._can_view(actor, run):
            raise not_found("báo cáo")  # ngoài phạm vi = không tồn tại
        return self._shared_view(run)

    def _can_view(self, actor: Actor, run: EvaluationRun) -> bool:
        if run.status != "completed":
            return False
        allowed = self.access.allowed_apps(actor)
        if allowed is None:
            return True
        return bool(allowed & set(run.shared_app_ids))

    @staticmethod
    def _shared_view(run: EvaluationRun) -> SharedReport:
        return SharedReport(
            id=run.id, kind=run.kind, status=run.status, dataset_name=run.dataset_name,
            dataset_version=run.dataset_version, policy_version=run.policy_version,
            completed_at=run.completed_at, results=run.results, findings=run.findings,
        )

    # ── nguồn chất lượng cho F04 ──
    def latest_quality_by_model(self) -> dict[str, float]:
        """Chất lượng trung bình theo model của benchmark hoàn tất gần nhất (Intelligent Routing)."""
        with self.store.lock:
            done = [r for r in self.runs.values() if r.kind == "benchmark" and r.status == "completed"]
            if not done:
                return {}
            latest = max(done, key=lambda r: r.completed_at or r.started_at)
            scores: dict[str, list[float]] = {}
            for c in latest.cases:
                if c.strategy == ROUTING and c.model_id and c.quality is not None:
                    scores.setdefault(c.model_id, []).append(c.quality)
            return {m: sum(v) / len(v) for m, v in scores.items()}

    # ── GateEvidenceProvider (F03 gọi) ──
    def get_report(self, evaluation_run_id: str) -> GateReport | None:
        run = self.runs.get(evaluation_run_id)
        if run is None:
            return None
        status = run.regression.status if run.regression else "insufficient_data"
        return GateReport(
            evaluation_run_id=run.id,
            kind=run.kind,
            run_status=run.status,
            status=status,
            policy_version=run.policy_version,
            config_hash=run.config_hash,
            dataset_version=f"{run.dataset_name}@{run.dataset_version}",
            held_out=run.dataset_kind == "held_out",
            criteria_version=run.criteria_version,
            valid_until=run.valid_until,
        )

    @staticmethod
    def _dataset_summary(d: DatasetVersion) -> DatasetSummary:
        return DatasetSummary(
            id=d.id, name=d.name, version=d.version, kind=d.kind,
            content_hash=d.content_hash, case_count=len(d.cases),
        )


def _bad(message: str) -> PolicyError:
    return PolicyError(400, "VALIDATION_ERROR", message)

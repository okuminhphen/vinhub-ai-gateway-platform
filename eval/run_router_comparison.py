"""So sánh rule, embedding và LLM routing của F01 (T025–T026).

Ba cách chạy qua cùng `PromptRouter`, cùng policy thử và cùng ngưỡng tin cậy.
Chỉ bước gắn nhãn thay đổi. Generator là bản giả lập, nên số đo chỉ phản ánh
bước định tuyến. Chất lượng câu trả lời lấy từ ma trận đã chấm của 48 ca xác
nhận, không gọi lại model trả lời.

Embedding được chấm bằng kiểm định chéo 5 phần. Mọi câu thuộc cùng một mẫu câu
pilot (hoặc cùng một ca với câu khác) nằm chung một phần, nên câu mẫu của
embedding không bao giờ cùng mẫu câu với câu đang chấm.

    python -m eval.run_router_comparison accuracy
    python -m eval.run_router_comparison load

Mặc định chỉ chạy rule và không gọi mạng. Các chế độ embedding và llm cần
--live, --app-id và --budget-usd. Kết quả chỉ dùng cho nghiên cứu.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import random
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from openai import AsyncOpenAI

from eval.guarded import BudgetedClassifier, BudgetExceededError, BudgetLedger, max_cost, settle_failed_call
from eval.pilot_data import Pilot
from eval.routing_suite import TASK_MAP, RoutingSuite, _normalized
from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.core.config import get_settings
from src.core.db import is_postgres
from src.evaluation.live_execution import parse_external_egress_apps
from src.gateway.active_gateway import ActiveRoutingSettings
from src.gateway.adapters.litellm_provider import input_token_bound
from src.gateway.embedding_classifier import (
    DEFAULT_EMBEDDING_MODEL,
    EmbeddingIndex,
    EmbeddingPromptClassifier,
    Exemplar,
    embed_texts,
)
from src.gateway.prompt_classifier import OpenAIPromptClassifier, PromptClassifier
from src.gateway.prompt_routing import PromptRouter, classify_prompt, contains_pii, redact_pii
from src.models.routing import DIFFICULTIES, CallerContext, ModelCandidate, PolicySnapshot, ProviderCompletion
from src.policy.local_catalog import OPENAI_BASE_URL

EVIDENCE = Path(__file__).parent / "handoff" / "evidence"
MATRIX = EVIDENCE / "pilot-fixed-matrix-48.json"
COHORT = EVIDENCE / "pilot-cohort-48.json"
DOMAINS = ("it-helpdesk", "cskh")
MODES = ("rules", "embedding", "llm")
DATASETS = ("A", "B", "C")
APP_ID = "router_comparison_fixture"
CHEAP, STRONG = "oss120", "mini54"
MATRIX_ARMS = {CHEAP: "oss120_fixed", STRONG: "mini54_quality_fixed"}
CONFIDENCE_THRESHOLD = 0.6
CLASSIFIER_TIMEOUT_MS = 4000
# Giá niêm yết USD cho mỗi triệu token đầu vào của text-embedding-3-small.
EMBEDDING_PRICE_IN = Decimal("0.02")
CALIBRATION_BINS = ((0.0, 0.6), (0.6, 0.8), (0.8, 0.9), (0.9, 1.0001))
BOOTSTRAP_SEED = 135


@dataclass(frozen=True)
class Case:
    case_id: str
    lineage: str
    prompt: str
    difficulty: str
    task_type: str
    source: str
    dataset: str = ""

    @property
    def group(self) -> str:
        """Nhóm không được tách: cùng mẫu câu pilot, hoặc cùng một ca."""
        if self.source.startswith("pilot"):
            return "template:" + self.case_id.split("_", 1)[1]
        return "case:" + self.lineage


def fold_of(case: Case, folds: int) -> int:
    return int(hashlib.sha256(case.group.encode()).hexdigest(), 16) % folds


# ---------------------------------------------------------------------------
# Dữ liệu
# ---------------------------------------------------------------------------


def dataset_a(suite: RoutingSuite | None = None) -> list[Case]:
    """131 câu hỏi công việc ở 13 lĩnh vực, nhãn có sẵn trong file nguồn."""
    suite = suite or RoutingSuite()
    return [
        Case(row["id"], row["id"], row["prompt"], row["expected_difficulty"],
             TASK_MAP.get(row["task_type"], row["task_type"]), "classifier", "A")
        for row in suite.classifier
    ]


def dataset_b() -> list[Case]:
    """80 câu pilot test tổng hợp, nhãn gắn theo mẫu câu."""
    return [
        Case(c.case_id, c.lineage, c.prompt, c.difficulty, c.task_type, f"pilot_test:{domain}", "B")
        for domain in DOMAINS for c in Pilot(domain).cases("test")
    ]


def _dev_cases(suite: RoutingSuite) -> list[Case]:
    cases = [
        Case(c.case_id, c.lineage, c.prompt, c.difficulty, c.task_type, f"pilot_dev:{domain}")
        for domain in DOMAINS for c in Pilot(domain).cases("dev")
    ]
    cases += [
        Case(f"attached_{row['id']}", f"attached_{row['id']}", row["prompt"], row["difficulty_guess"],
             TASK_MAP.get(row["task_type"], row["task_type"]), f"supplement_dev:{row['app']}")
        for row in suite.answers if row["split"] == "dev"
    ]
    return cases


def dataset_c(suite: RoutingSuite | None = None) -> list[Case]:
    """48 ca xác nhận đã có câu trả lời chấm sẵn cho model rẻ và model mạnh."""
    suite = suite or RoutingSuite()
    by_id = {case.case_id: case for case in _dev_cases(suite)}
    cohort = json.loads(COHORT.read_text(encoding="utf-8"))
    return [replace(by_id[row["case_id"]], dataset="C") for domain in DOMAINS for row in cohort["domains"][domain]]


def evaluated_cases(suite: RoutingSuite | None = None) -> list[Case]:
    suite = suite or RoutingSuite()
    return [*dataset_a(suite), *dataset_b(), *dataset_c(suite)]


def exemplar_pool(suite: RoutingSuite | None = None) -> list[Case]:
    """Mọi câu có nhãn được phép làm câu mẫu: A, B, pilot dev và answers dev.

    Không dùng 45 câu held-out của answers.jsonl và 24 ca biên.
    """
    suite = suite or RoutingSuite()
    pool: dict[str, Case] = {}
    for case in [*dataset_a(suite), *dataset_b(), *_dev_cases(suite)]:
        pool.setdefault(case.case_id, case)
    return list(pool.values())


def fold_exemplars(pool: list[Case], evaluated: list[Case], fold: int, folds: int) -> list[Case]:
    """Câu mẫu cho một phần: khác phần, khác nhóm và khác nội dung với mọi câu đang chấm."""
    held = [case for case in evaluated if fold_of(case, folds) == fold]
    groups = {case.group for case in held}
    prompts = {_normalized(case.prompt) for case in held}
    return [case for case in pool
            if fold_of(case, folds) != fold and case.group not in groups and _normalized(case.prompt) not in prompts]


def load_matrix(path: Path = MATRIX) -> dict[tuple[str, str], dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {(row["case_id"], row["arm"]): row for row in data["results"]}


def describe_data(suite: RoutingSuite, pool: list[Case], folds: int) -> dict:
    def counts(cases):
        return {"cases": len(cases), **{d: sum(c.difficulty == d for c in cases) for d in DIFFICULTIES}}

    evaluated = evaluated_cases(suite)
    return {
        "A": counts(dataset_a(suite)), "B": counts(dataset_b()), "C": counts(dataset_c(suite)),
        "exemplar_pool": {**counts(pool), "by_source": dict(Counter(c.source.split(":")[0] for c in pool))},
        "folds": {
            str(k): {
                "evaluated": sum(fold_of(c, folds) == k for c in evaluated),
                "exemplars": len(fold_exemplars(pool, evaluated, k, folds)),
                "pilot_templates": sorted({c.group.split(":", 1)[1] for c in pool
                                           if c.group.startswith("template:") and fold_of(c, folds) == k}),
            }
            for k in range(folds)
        },
    }


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------


class StubGenerator:
    async def invoke(self, _model, _payload):
        return ProviderCompletion("router-comparison fixture")


class Recorder:
    """Bọc classifier: đếm lỗi theo loại và giữ nhãn thô của lượt gần nhất."""

    def __init__(self, inner: PromptClassifier) -> None:
        self.inner = inner
        self.model = getattr(inner, "model", None)
        self.errors: Counter[str] = Counter()
        self.last = None

    async def classify(self, prompt):
        try:
            self.last = await self.inner.classify(prompt)
            return self.last
        except Exception as error:
            self.errors[str(getattr(error, "status_code", None) or type(error).__name__)] += 1
            raise


def comparison_policy(mode: str, app_id: str) -> PolicySnapshot:
    """Policy của pilot: easy/medium đi model rẻ; hard, confidence thấp hoặc lỗi đi model mạnh."""
    models = (ModelCandidate(CHEAP, "stub", True, 10_000, 0), ModelCandidate(STRONG, "stub", True, 10_000, 0))
    routes = {"easy": (CHEAP, STRONG), "medium": (CHEAP, STRONG), "hard": (STRONG, CHEAP)}
    return PolicySnapshot(f"comparison_{mode}", app_id, models, routes, "hard", 30_000, 0,
                          use_rubric_on_classifier_failure=mode == "rules")


def make_router(mode: str, classifier: PromptClassifier | None, app_id: str = APP_ID) -> PromptRouter:
    if (mode == "rules") != (classifier is None):
        raise ValueError("rules mode runs without a classifier; other modes need one")
    return PromptRouter(providers={"stub": StubGenerator()}, policies={app_id: comparison_policy(mode, app_id)},
                        classifier=classifier, confidence_threshold=CONFIDENCE_THRESHOLD,
                        classifier_timeout_ms=CLASSIFIER_TIMEOUT_MS)


async def route_case(router: PromptRouter, case: Case, app_id: str = APP_ID) -> dict:
    caller = CallerContext("router_comparison", "ai_engineer", frozenset({app_id}))
    started = time.perf_counter()
    result = await router.route_prompt(caller, app_id, case.prompt)
    elapsed = (time.perf_counter() - started) * 1000
    trace = router.traces.get(result.request_id)
    usage = trace.classifier_usage
    classifier_ms = None
    if trace.classifier_started_ms is not None and trace.classifier_ended_ms is not None:
        classifier_ms = trace.classifier_ended_ms - trace.classifier_started_ms
    return {
        "id": case.case_id, "dataset": case.dataset, "source": case.source,
        "expected_difficulty": case.difficulty, "expected_task": case.task_type,
        "difficulty": trace.difficulty, "difficulty_source": trace.difficulty_source,
        "task": trace.task_type, "confidence": trace.confidence, "classifier_status": trace.classifier_status,
        "model": trace.attempts[0].model_id if trace.attempts else None,
        "classifier_ms": round(classifier_ms, 1) if classifier_ms is not None else None,
        "request_ms": round(elapsed, 1),
        "input_tokens": usage.prompt_tokens if usage else 0, "output_tokens": usage.completion_tokens if usage else 0,
    }


async def label_case(router: PromptRouter, recorder: Recorder | None, case: Case, app_id: str = APP_ID) -> dict:
    """Route một câu và ghi thêm nhãn thô của classifier, kể cả khi router không dùng nhãn đó."""
    if recorder:
        recorder.last = None
    row = await route_case(router, case, app_id)
    if recorder is None:
        raw = classify_prompt(case.prompt).difficulty
        row.update(raw_difficulty=raw, raw_task=None, raw_confidence=None, confident=raw is not None)
    else:
        label = recorder.last if row["classifier_status"] in ("success", "low_confidence") else None
        row.update(raw_difficulty=label.difficulty if label else None, raw_task=label.task_type if label else None,
                   raw_confidence=label.confidence if label else None,
                   confident=row["classifier_status"] == "success")
    return row


# ---------------------------------------------------------------------------
# Số đo
# ---------------------------------------------------------------------------


def percentile(values: Iterable[float | None], ratio: float) -> float | None:
    values = sorted(v for v in values if v is not None)
    return round(values[max(0, math.ceil(len(values) * ratio) - 1)], 1) if values else None


def ratio(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def classifier_cost(rows: list[dict], price_in: Decimal, price_out: Decimal) -> Decimal:
    tokens_in = sum(row["input_tokens"] for row in rows)
    tokens_out = sum(row["output_tokens"] for row in rows)
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def bootstrap_ci(hits: list[bool], *, resamples: int = 2000, seed: int = BOOTSTRAP_SEED) -> list[float] | None:
    """Khoảng tin cậy 95% của tỷ lệ đúng bằng bootstrap percentile."""
    if not hits:
        return None
    rng = random.Random(seed)
    n = len(hits)
    rates = sorted(sum(hits[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    return [round(rates[int(0.025 * resamples)], 4), round(rates[int(0.975 * resamples) - 1], 4)]


def mcnemar(first: list[bool], second: list[bool]) -> dict:
    """Kiểm định McNemar chính xác trên cùng các câu: chênh lệch có phải do may rủi không."""
    only_first = sum(a and not b for a, b in zip(first, second, strict=True))
    only_second = sum(b and not a for a, b in zip(first, second, strict=True))
    n = only_first + only_second
    tail = sum(math.comb(n, i) for i in range(min(only_first, only_second) + 1)) / 2**n if n else 1.0
    return {"only_first_correct": only_first, "only_second_correct": only_second, "p_value": round(min(1.0, 2 * tail), 4)}


def label_metrics(rows: list[dict]) -> dict:
    """Nhóm 1 và 2: nhãn và quyết định rẻ/mạnh theo nhãn chuẩn."""
    n = len(rows)
    hits = [row["difficulty"] == row["expected_difficulty"] for row in rows]
    confusion = {t: {p: sum(r["expected_difficulty"] == t and r["difficulty"] == p for r in rows) for p in DIFFICULTIES}
                 for t in DIFFICULTIES}
    per_class = {}
    for label in DIFFICULTIES:
        tp = confusion[label][label]
        predicted = sum(confusion[t][label] for t in DIFFICULTIES)
        actual = sum(confusion[label].values())
        precision, recall = ratio(tp, predicted), ratio(tp, actual)
        f1 = round(2 * precision * recall / (precision + recall), 4) if precision and recall else 0.0
        per_class[label] = {"actual": actual, "predicted": predicted, "correct": tp,
                            "precision": precision, "recall": recall, "f1": f1}
    confident = [row for row in rows if row["confident"]]
    tasks = [row for row in rows if row["raw_task"] is not None]
    hard = [row for row in rows if row["expected_difficulty"] == "hard"]
    easy_medium = [row for row in rows if row["expected_difficulty"] != "hard"]
    calibration = []
    if any(row["raw_confidence"] is not None for row in rows):
        for low, high in CALIBRATION_BINS:
            group = [r for r in rows if r["raw_confidence"] is not None and low <= r["raw_confidence"] < high]
            calibration.append({"range": [low, min(high, 1.0)], "cases": len(group),
                                "accuracy": ratio(sum(r["raw_difficulty"] == r["expected_difficulty"] for r in group),
                                                  len(group))})
    return {
        "cases": n, "correct": sum(hits), "accuracy": ratio(sum(hits), n), "accuracy_ci95": bootstrap_ci(hits),
        "per_class": per_class, "macro_f1": round(sum(c["f1"] for c in per_class.values()) / 3, 4),
        "confusion": confusion,
        "unsure": n - len(confident), "unsure_rate": ratio(n - len(confident), n),
        "confident_correct": sum(r["raw_difficulty"] == r["expected_difficulty"] for r in confident),
        "confident_accuracy": ratio(sum(r["raw_difficulty"] == r["expected_difficulty"] for r in confident),
                                    len(confident)),
        "task_correct": sum(r["raw_task"] == r["expected_task"] for r in tasks) if tasks else None,
        "task_accuracy": ratio(sum(r["raw_task"] == r["expected_task"] for r in tasks), n) if tasks else None,
        "calibration": calibration,
        "share_to_strong": ratio(sum(r["model"] == STRONG for r in rows), n),
        "hard_sent_to_cheap": sum(r["model"] == CHEAP for r in hard), "hard_cases": len(hard),
        "easy_medium_sent_to_strong": sum(r["model"] == STRONG for r in easy_medium),
        "easy_medium_cases": len(easy_medium),
    }


def _answer(matrix, case_id: str, model: str) -> dict:
    return matrix[(case_id, MATRIX_ARMS[model])]


def answer_metrics(rows: list[dict], matrix: dict[tuple[str, str], dict], strong_passes: int) -> dict:
    """Nhóm 2.4 và 3: chất lượng câu trả lời của model được chọn trên bộ C."""
    passed, unknown, under, over, cheapest, none_pass = 0, 0, 0, 0, 0, 0
    generator_usd = Decimal(0)
    end_to_end, classifier_share = [], []
    hits = []
    for row in rows:
        chosen = _answer(matrix, row["id"], row["model"])
        cheap_ok = _answer(matrix, row["id"], CHEAP)["answer_pass"] is True
        strong_ok = _answer(matrix, row["id"], STRONG)["answer_pass"] is True
        unknown += chosen["answer_pass"] is None
        passed += chosen["answer_pass"] is True
        hits.append(chosen["answer_pass"] is True)
        under += row["model"] == CHEAP and not cheap_ok and strong_ok
        over += row["model"] == STRONG and cheap_ok
        best = CHEAP if cheap_ok else STRONG if strong_ok else None
        none_pass += best is None
        cheapest += best is not None and row["model"] == best
        generator_usd += Decimal(chosen["usd"] or "0")
        total = (row["classifier_ms"] or 0) + chosen["latency_ms"]
        end_to_end.append(total)
        classifier_share.append((row["classifier_ms"] or 0) / total if total else 0)
    return {
        "cases": len(rows), "selected_model_passes": passed, "pass_rate": ratio(passed, len(rows)),
        "pass_ci95": bootstrap_ci(hits), "unknown": unknown,
        "quality_retained_vs_strong": ratio(passed, strong_passes),
        "under_routed": under, "over_routed": over,
        "cheapest_passing_model_chosen": cheapest, "no_model_passes": none_pass,
        "generator_usd": str(generator_usd),
        "end_to_end_p50_ms": percentile(end_to_end, .5), "end_to_end_p95_ms": percentile(end_to_end, .95),
        "classifier_share_of_time": round(sum(classifier_share) / len(classifier_share), 4) if rows else None,
    }


def baseline_summary(cases: list[Case], matrix: dict[tuple[str, str], dict]) -> dict:
    def arm(model: str) -> dict:
        rows = [_answer(matrix, case.case_id, model) for case in cases]
        return {"selected_model_passes": sum(row["answer_pass"] is True for row in rows),
                "generator_usd": str(sum(Decimal(row["usd"] or "0") for row in rows)),
                "p50_ms": percentile([row["latency_ms"] for row in rows], .5),
                "p95_ms": percentile([row["latency_ms"] for row in rows], .95)}

    oracle = sum(any(_answer(matrix, case.case_id, m)["answer_pass"] is True for m in MATRIX_ARMS) for case in cases)
    return {"fixed_cheap": arm(CHEAP), "fixed_strong": arm(STRONG), "oracle_passes": oracle, "cases": len(cases)}


def stability(runs: list[list[dict]]) -> dict:
    """Nhóm 7: nhãn có đổi giữa các lượt chạy lại không, và tỷ lệ lỗi provider."""
    by_case: dict[str, set] = {}
    for rows in runs:
        for row in rows:
            by_case.setdefault(row["id"], set()).add(row["difficulty"])
    calls = sum(len(rows) for rows in runs)
    failed = sum(row["classifier_status"] in ("error", "timeout") for rows in runs for row in rows)
    return {"runs": len(runs), "cases": len(by_case),
            "same_label_every_run": sum(len(labels) == 1 for labels in by_case.values()),
            "consistency": ratio(sum(len(labels) == 1 for labels in by_case.values()), len(by_case)),
            "classifier_calls": calls, "failed_calls": failed, "failure_rate": ratio(failed, calls)}


# ---------------------------------------------------------------------------
# Thiết lập classifier thật
# ---------------------------------------------------------------------------


@dataclass
class Method:
    mode: str
    price_in: Decimal
    price_out: Decimal
    detail: dict
    classifier_for_fold: Callable[[int], Recorder | None]
    app_id: str = APP_ID
    ledger: BudgetLedger | None = None

    def check_budget(self) -> None:
        if self.ledger is not None and self.ledger.exhausted:
            raise BudgetExceededError("Không thể hoàn tất trong ngân sách đã cấp")


class BudgetedEmbeddings:
    """Biên gọi embedding cho cả kho câu mẫu và từng ca đang chấm."""

    def __init__(self, create, ledger: BudgetLedger, price_in: Decimal, **detail: str) -> None:
        self._create = create
        self._ledger = ledger
        self._price = (price_in, Decimal(0))
        self._detail = detail

    async def create(self, *, model: str, input: list[str], **options):
        cleaned = [redact_pii(item) for item in input]
        if any(contains_pii(item) for item in cleaned):
            raise ValueError("Không xác minh được PII đã được che trong dữ liệu embedding")
        bound = input_token_bound([{"content": item} for item in cleaned])
        call_id = self._ledger.reserve(max_cost(bound, 0, self._price), kind="embedding", model=model, **self._detail)
        try:
            result = await self._create(model=model, input=cleaned, **options)
        except Exception as error:
            settle_failed_call(self._ledger, call_id, error, self._price)
            raise
        if result.usage is not None:
            self._ledger.settle(call_id, max_cost(result.usage.prompt_tokens, 0, self._price))
        return result


def require_egress_app(app_id: str, settings, config: ActiveRoutingSettings) -> None:
    if app_id not in parse_external_egress_apps(config.external_egress_app_ids):
        raise SystemExit("App chưa được cấp egress qua F01_EXTERNAL_EGRESS_APP_IDS")
    if not is_postgres(settings.database_url):
        raise SystemExit("Cần PostgreSQL để xác minh app đang hoạt động")
    application = PostgresApplicationStore(settings.database_url).get_app(app_id)
    if application is None or application.status != "active":
        raise SystemExit("App nghiên cứu phải tồn tại và đang hoạt động")


async def setup_methods(args, stack, pool: list[Case], evaluated: list[Case]) -> list[Method]:
    client = ledger = None
    app_id = APP_ID
    if set(args.modes) - {"rules"}:
        if not args.live or not args.app_id or args.budget_usd is None:
            raise SystemExit("Cần --live, --app-id và --budget-usd để chạy embedding hoặc llm")
        settings, active = get_settings(), ActiveRoutingSettings()
        app_id = args.app_id
        await asyncio.to_thread(require_egress_app, app_id, settings, active)
        if "llm" in args.modes:
            llm_model = args.llm_model or active.classifier_model
            price = (args.llm_price_in or active.classifier_price_in, args.llm_price_out or active.classifier_price_out)
            if not llm_model or min(price) <= 0:
                raise SystemExit("Cần model LLM và cả hai đơn giá dương để giữ ngân sách")
        key = settings.openai_api_key.strip()
        if not key:
            raise SystemExit("Cần OPENAI_API_KEY để chạy embedding hoặc llm")
        ledger = BudgetLedger(args.output / "budget_ledger.jsonl", args.budget_usd)
        client = AsyncOpenAI(api_key=key, base_url=OPENAI_BASE_URL, max_retries=0, timeout=CLASSIFIER_TIMEOUT_MS / 1000)
        stack.push_async_callback(client.close)
    methods = []
    for mode in args.modes:
        if mode == "rules":
            methods.append(Method(mode, Decimal(0), Decimal(0), {"classifier": "keyword_rubric"}, lambda _fold: None))
        elif mode == "embedding":
            embeddings = SimpleNamespace(embeddings=BudgetedEmbeddings(client.embeddings.create, ledger,
                                                                       args.embedding_price))
            texts = [redact_pii(case.prompt) for case in pool]
            vectors, usage = await embed_texts(embeddings, args.embedding_model, texts, dimensions=args.dimensions)
            if ledger.exhausted:
                raise BudgetExceededError("Chi phí thực của lượt dựng chỉ mục vượt mức dự phòng")
            by_id = dict(zip((case.case_id for case in pool), vectors, strict=True))
            recorders: dict[int, Recorder] = {}
            for fold in range(args.folds):
                chosen = fold_exemplars(pool, evaluated, fold, args.folds) if args.folds > 1 else pool
                index = EmbeddingIndex(args.embedding_model, args.dimensions,
                                       tuple(Exemplar(redact_pii(c.prompt), c.difficulty, c.task_type) for c in chosen),
                                       tuple(by_id[c.case_id] for c in chosen))
                recorders[fold] = Recorder(EmbeddingPromptClassifier(embeddings, index, k=args.k,
                                                                     min_similarity=args.min_similarity))
            index_tokens = usage.prompt_tokens if usage else 0
            detail = {"model": args.embedding_model, "dimensions": args.dimensions, "k": args.k,
                      "min_similarity": args.min_similarity, "pool": len(pool), "index_tokens": index_tokens,
                      "index_usd": str(index_tokens * args.embedding_price / 1_000_000)}
            methods.append(Method(mode, args.embedding_price, Decimal(0), detail, recorders.__getitem__, app_id, ledger))
        else:
            model = llm_model
            reasoning = model.startswith(("gpt-5", "o"))
            classifier = OpenAIPromptClassifier(client, model, max_output_tokens=512 if reasoning else 64,
                                                reasoning_effort="minimal" if reasoning else None)
            recorder = Recorder(BudgetedClassifier(classifier, ledger, price))
            methods.append(Method(mode, *price, {"model": model, "prompt_version": "v1"}, lambda _fold, r=recorder: r,
                                  app_id, ledger))
    return methods


# ---------------------------------------------------------------------------
# Lệnh
# ---------------------------------------------------------------------------


async def evaluate(method: Method, cases: list[Case], folds: int) -> list[dict]:
    rows: dict[str, dict] = {}
    for fold in range(folds):
        recorder = method.classifier_for_fold(fold)
        router = make_router(method.mode, recorder, method.app_id)
        for case in cases:
            if fold_of(case, folds) == fold:
                key = f"{case.dataset}:{case.case_id}"
                rows[key] = {**await label_case(router, recorder, case, method.app_id), "fold": fold}
                method.check_budget()
    return [rows[f"{case.dataset}:{case.case_id}"] for case in cases]


def method_report(method: Method, runs: list[list[dict]], matrix, strong_passes: int) -> dict:
    rows = runs[0]
    every = [row for run in runs for row in run]
    per_request = classifier_cost(rows, method.price_in, method.price_out) / len(rows)
    report = {**method.detail}
    for name in DATASETS:
        report[name] = label_metrics([row for row in rows if row["dataset"] == name])
    c_rows = [row for row in rows if row["dataset"] == "C"]
    answers = answer_metrics(c_rows, matrix, strong_passes)
    classifier_c = per_request * len(c_rows)
    total = Decimal(answers["generator_usd"]) + classifier_c
    answers.update(classifier_usd=str(classifier_c.quantize(Decimal("1e-8"))), total_usd=str(total.quantize(Decimal("1e-8"))),
                   usd_per_request=str((total / len(c_rows)).quantize(Decimal("1e-8"))),
                   usd_per_pass=str((total / answers["selected_model_passes"]).quantize(Decimal("1e-8")))
                   if answers["selected_model_passes"] else None)
    report["C_answers"] = answers
    report["cost"] = {"classifier_usd_per_1k_requests": str((per_request * 1000).quantize(Decimal("1e-6")))}
    report["latency"] = {
        "classifier_p50_ms": percentile((r["classifier_ms"] for r in every), .5),
        "classifier_p95_ms": percentile((r["classifier_ms"] for r in every), .95),
        "classifier_p99_ms": percentile((r["classifier_ms"] for r in every), .99),
        "samples": len(every),
    }
    report["stability"] = stability(runs)
    return report


async def run_accuracy(args) -> dict:
    from contextlib import AsyncExitStack

    suite = RoutingSuite()
    cases, pool = evaluated_cases(suite), exemplar_pool(suite)
    matrix = load_matrix()
    c_cases = [case for case in cases if case.dataset == "C"]
    baselines = baseline_summary(c_cases, matrix)
    strong_passes = baselines["fixed_strong"]["selected_model_passes"]
    report = {"kind": "accuracy", "started_at": datetime.now(UTC).isoformat(),
              "policy": "easy/medium -> oss120, hard/low-confidence/error -> mini54",
              "confidence_threshold": CONFIDENCE_THRESHOLD, "classifier_timeout_ms": CLASSIFIER_TIMEOUT_MS,
              "repeat": args.repeat, "folds": args.folds,
              "data": describe_data(suite, pool, args.folds), "baselines": baselines, "methods": {}, "pairwise": {}}
    correct: dict[str, dict[str, list[bool]]] = {}
    async with AsyncExitStack() as stack:
        for method in await setup_methods(args, stack, pool, cases):
            runs = []
            for repetition in range(1 if method.mode == "rules" else args.repeat):
                runs.append(await evaluate(method, cases, args.folds))
                print(f"{method.mode} run {repetition + 1}: done", flush=True)
            write_rows(args.output, f"{method.mode}_cases.jsonl", [row for run in runs for row in run])
            report["methods"][method.mode] = method_report(method, runs, matrix, strong_passes)
            rows = runs[0]
            correct[method.mode] = {
                **{name: [r["difficulty"] == r["expected_difficulty"] for r in rows if r["dataset"] == name]
                   for name in DATASETS},
                "C_answers": [_answer(matrix, r["id"], r["model"])["answer_pass"] is True
                              for r in rows if r["dataset"] == "C"],
            }
    modes = list(correct)
    for i, first in enumerate(modes):
        for second in modes[i + 1:]:
            report["pairwise"][f"{first}_vs_{second}"] = {
                key: mcnemar(correct[first][key], correct[second][key]) for key in correct[first]
            }
    return report


async def run_load(args) -> dict:
    from contextlib import AsyncExitStack

    suite = RoutingSuite()
    cases = [*dataset_a(suite), *dataset_b()]
    prompts = [cases[i % len(cases)] for i in range(args.requests)]
    pool = exemplar_pool(suite)
    report = {"kind": "load", "started_at": datetime.now(UTC).isoformat(), "requests_per_level": args.requests,
              "repeat": args.repeat, "generator": "stub", "classifier_timeout_ms": CLASSIFIER_TIMEOUT_MS, "modes": {}}
    args.folds = 1
    async with AsyncExitStack() as stack:
        methods = await setup_methods(args, stack, pool, [])
        runs: dict[tuple[str, int], list[dict]] = {}
        # Độ trễ mạng thay đổi theo thời điểm: chạy xen kẽ mode và mức tải rồi lấy trung vị.
        for repetition in range(args.repeat):
            for method in methods:
                recorder = method.classifier_for_fold(0)
                for concurrency in args.concurrency:
                    if recorder:
                        recorder.errors.clear()
                    router = make_router(method.mode, recorder, method.app_id)
                    result = await load_level(router, prompts, concurrency, recorder, method.app_id)
                    method.check_budget()
                    runs.setdefault((method.mode, concurrency), []).append(result)
                    print(f"#{repetition + 1} {method.mode} x{concurrency}: p50 {result['p50_ms']} ms, "
                          f"{result['requests_per_s']} req/s, errors {result['errors']}", flush=True)
        for method in methods:
            levels = {str(n): summarize_runs(runs[(method.mode, n)]) for n in args.concurrency}
            report["modes"][method.mode] = {**method.detail, "levels": levels}
    return report


def summarize_runs(runs: list[dict]) -> dict:
    def median(key):
        return percentile([run[key] for run in runs], .5)

    errors: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    for run in runs:
        errors.update(run["errors"])
        statuses.update(run["statuses"])
    requests = sum(run["requests"] for run in runs)
    failed = statuses.get("error", 0) + statuses.get("timeout", 0)
    return {
        "concurrency": runs[0]["concurrency"], "runs": len(runs), "requests": requests,
        "median_p50_ms": median("p50_ms"), "median_p95_ms": median("p95_ms"), "median_p99_ms": median("p99_ms"),
        "median_requests_per_s": median("requests_per_s"),
        "statuses": dict(statuses), "errors": dict(errors), "rate_limited": errors.get("429", 0),
        "error_rate": ratio(failed, requests),
        "each_run": runs,
    }


async def load_level(
    router: PromptRouter, cases: list[Case], concurrency: int, recorder: Recorder | None, app_id: str = APP_ID,
) -> dict:
    gate = asyncio.Semaphore(concurrency)

    async def one(case):
        async with gate:
            return await route_case(router, case, app_id)

    started = time.perf_counter()
    rows = await asyncio.gather(*(one(case) for case in cases))
    wall = time.perf_counter() - started
    errors = dict(recorder.errors) if recorder else {}
    return {
        "concurrency": concurrency, "requests": len(rows), "wall_s": round(wall, 2),
        "requests_per_s": round(len(rows) / wall, 1) if wall else None,
        "p50_ms": percentile([row["request_ms"] for row in rows], .5),
        "p95_ms": percentile([row["request_ms"] for row in rows], .95),
        "p99_ms": percentile([row["request_ms"] for row in rows], .99),
        "statuses": dict(Counter(str(row["classifier_status"]) for row in rows)),
        "errors": errors, "rate_limited": errors.get("429", 0),
    }


def write_rows(output: Path, name: str, rows: list[dict]) -> None:
    with (output / name).open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _csv(cast: Callable[[str], object]):
    return lambda raw: [cast(part) for part in raw.split(",") if part]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("accuracy", "load"))
    parser.add_argument("--modes", type=_csv(str), default=["rules"])
    parser.add_argument("--live", action="store_true", help="Cho phép gửi dữ liệu tổng hợp đến OpenAI")
    parser.add_argument("--app-id", help="App đang hoạt động và được phép egress theo F01")
    parser.add_argument("--budget-usd", type=Decimal, help="Trần USD cho cả lượt, gồm cả dựng chỉ mục")
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL)
    parser.add_argument("--embedding-price", type=Decimal, help="USD trên một triệu token")
    parser.add_argument("--dimensions", type=int, default=512, help="Shorter vectors keep the in-process search fast")
    parser.add_argument("--k", type=int, default=7)
    parser.add_argument("--min-similarity", type=float, default=0.3)
    parser.add_argument("--folds", type=int, default=5, help="Cross-validation folds for embedding exemplars")
    parser.add_argument("--llm-model", help="Defaults to F01_CLASSIFIER_MODEL")
    parser.add_argument("--llm-price-in", type=Decimal)
    parser.add_argument("--llm-price-out", type=Decimal)
    parser.add_argument("--concurrency", type=_csv(int), default=[1, 10, 25, 50, 100])
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--repeat", type=int, default=3, help="Runs per method (accuracy) or per level (load)")
    parser.add_argument("--output-dir", type=Path, default=Path("eval/results/router-comparison"))
    args = parser.parse_args(argv)
    if unknown := set(args.modes) - set(MODES):
        parser.error(f"Unknown modes: {', '.join(sorted(unknown))}")
    if set(args.modes) - {"rules"} and not (args.live and args.app_id and args.budget_usd is not None):
        parser.error("Cần --live, --app-id và --budget-usd để chạy embedding hoặc llm")
    for amount in (args.budget_usd, args.embedding_price, args.llm_price_in, args.llm_price_out):
        if amount is not None and (not amount.is_finite() or amount <= 0):
            parser.error("Ngân sách và đơn giá phải là số hữu hạn lớn hơn 0")
    if args.embedding_model != DEFAULT_EMBEDDING_MODEL and args.embedding_price is None:
        parser.error("Đổi --embedding-model cần chỉ định --embedding-price")
    args.embedding_price = args.embedding_price or EMBEDDING_PRICE_IN
    if args.llm_model and not (args.llm_price_in and args.llm_price_out):
        parser.error("--llm-model requires --llm-price-in and --llm-price-out")
    if args.folds < 1 or args.repeat < 1:
        parser.error("--folds and --repeat must be positive")
    if args.requests < 1 or not args.concurrency or any(value < 1 for value in args.concurrency):
        parser.error("--requests and --concurrency must be positive")
    args.output = args.output_dir / f"{args.command}_{uuid4().hex[:12]}"
    args.output.mkdir(parents=True)
    runner = run_accuracy if args.command == "accuracy" else run_load
    try:
        report = asyncio.run(runner(args))
    except BudgetExceededError as error:
        parser.exit(1, f"{error}. Xem sổ ngân sách tại {args.output}\n")
    report["finished_at"] = datetime.now(UTC).isoformat()
    report["args"] = {k: (str(v) if isinstance(v, Decimal | Path) else v) for k, v in vars(args).items()}
    (args.output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(args.output / "report.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

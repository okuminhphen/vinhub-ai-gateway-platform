"""Dựng embedding dev theo yêu cầu và huấn luyện Router v2 bằng ma trận đã chấm."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from openai import AsyncOpenAI

from eval.build_clean_suite import normalize_prompt
from eval.guarded import BudgetLedger
from eval.outcomes import SCORED, Outcome
from eval.run_clean_benchmark import build_generator_arms, load_dataset
from eval.run_router_comparison import BudgetedEmbeddings, make_router, require_egress_app, route_case
from src.config import get_settings
from src.services.active_gateway import ActiveRoutingSettings
from src.services.embedding_classifier import DEFAULT_EMBEDDING_MODEL, embed_texts
from src.services.learned_router import MODEL_SCHEMA, CosineKNN, Logistic, features
from src.services.local_catalog import OPENAI_BASE_URL
from src.services.prompt_classifier import LLMClassification
from src.services.prompt_routing import redact_pii

OUTPUT = Path("eval/results/router-v2")
SEED = 20261201
EMBED_PRICE = Decimal(".02")  # USD/1M input, https://developers.openai.com/api/docs/models/text-embedding-3-small
DIMENSIONS = 512
KS = (1, 3, 5, 9)
TAUS = tuple(i / 20 for i in range(1, 21))
DEV_QUALITY_MARGIN = Decimal(".03")


def oracle_label(cheap: Outcome, strong: Outcome) -> int | None:
    if cheap.status not in SCORED or strong.status not in SCORED:
        return None
    return int(cheap.status == "correct" or strong.status == "wrong")


def prompt_hash(text: str) -> str:
    return hashlib.sha256(redact_pii(text).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Sample:
    case_id: str
    lineage: str
    text: str
    cheap: Outcome
    strong: Outcome
    template: str | None = None
    vector: tuple[float, ...] | None = None
    embedding_tokens: int | None = None

    @property
    def label(self) -> int | None:
        return oracle_label(self.cheap, self.strong)


def grouped_folds(samples: list[Sample], n: int = 5) -> list[list[Sample]]:
    """Gom liên thông theo lineage, prompt chuẩn hoặc khuôn pilot, sau đó chia theo nhóm."""
    parents = list(range(len(samples)))

    def root(i: int) -> int:
        while i != parents[i]:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    seen = {}
    for i, sample in enumerate(samples):
        keys = [("lineage", sample.lineage), ("prompt", normalize_prompt(redact_pii(sample.text)))]
        if sample.template:
            keys.append(("template", sample.template))
        for key in keys:
            j = seen.setdefault(key, i)
            parents[root(i)] = root(j)
    groups = defaultdict(list)
    for i, sample in enumerate(samples):
        groups[root(i)].append(sample)
    if len(groups) < n:
        raise ValueError(f"Cần ít nhất {n} nhóm dev độc lập")
    shuffled = list(groups.values())
    random.Random(SEED).shuffle(shuffled)
    folds: list[list[Sample]] = [[] for _ in range(n)]
    for group in sorted(shuffled, key=len, reverse=True):
        min(folds, key=len).extend(group)
    return folds


def train(samples: list[Sample], k: int | None) -> Logistic | CosineKNN:
    if k is None:
        return Logistic.fit([(features(redact_pii(sample.text)), sample.label) for sample in samples])
    return CosineKNN(tuple(sample.vector for sample in samples), tuple(sample.label for sample in samples), k)


def predict(estimator: Logistic | CosineKNN, sample: Sample) -> float:
    vector = sample.vector if isinstance(estimator, CosineKNN) else features(redact_pii(sample.text))
    return estimator.probability(vector)


def cross_validate(
    folds: list[list[Sample]], k: int | None,
) -> list[tuple[Sample, float]]:
    predictions = []
    for index, validation in enumerate(folds):
        training = [sample for i, fold in enumerate(folds) if i != index for sample in fold]
        estimator = train(training, k)
        predictions.extend((sample, predict(estimator, sample)) for sample in validation)
    return predictions


def measure(predictions: list[tuple[Sample, float]], threshold: float, *, knn: bool) -> dict:
    correct, strong_correct, routed_strong = 0, 0, 0
    used, baseline = [], []
    for sample, probability in predictions:
        use_cheap = probability >= threshold
        selected = sample.cheap if use_cheap else sample.strong
        correct += selected.status == "correct"
        strong_correct += sample.strong.status == "correct"
        routed_strong += not use_cheap
        router_cost = Decimal(0) if not knn else (
            sample.embedding_tokens * EMBED_PRICE / 1_000_000 if sample.embedding_tokens is not None else None
        )
        if selected.generator_cost is not None and router_cost is not None:
            used.append(selected.generator_cost + router_cost)
        if sample.strong.generator_cost is not None:
            baseline.append(sample.strong.generator_cost)
    n = len(predictions)
    total, strong_total = sum(used, Decimal(0)), sum(baseline, Decimal(0))
    complete = n and len(used) == n == len(baseline) and strong_total > 0
    return {
        "correct": correct, "fixed_strong_correct": strong_correct, "cases": n,
        "accuracy": correct / n, "strong_share": routed_strong / n,
        "cost_usd": str(total), "cost_cases": len(used), "fixed_strong_cost_usd": str(strong_total),
        "fixed_strong_cost_cases": len(baseline),
        "g_core": ((correct - strong_correct) * 20 >= -n and total <= Decimal(".70") * strong_total)
        if complete else None,
        "passes_dev_quality_margin": correct - strong_correct >= -DEV_QUALITY_MARGIN * n if n else None,
    }


def select_candidate(candidates: list[dict]) -> dict | None:
    feasible = (row for row in candidates if row["g_core"] and row["passes_dev_quality_margin"]
                and row["strong_share"] > 0)
    return min(feasible, key=lambda row: (-row["correct"], Decimal(row["cost_usd"]),
                                         row["k"] or 0, row["threshold"]), default=None)


def fit(samples: list[Sample], *, compare_embeddings: bool) -> tuple[dict, dict | None]:
    scored = [sample for sample in samples if sample.label is not None]
    if compare_embeddings and any(sample.vector is None or sample.embedding_tokens is None for sample in scored):
        raise ValueError("Cần embedding và usage cho đủ ca dev có điểm")
    folds = grouped_folds(scored)
    candidates = []
    for k in (None, *KS) if compare_embeddings else (None,):
        out_of_fold = cross_validate(folds, k)
        for tau in TAUS:
            candidates.append({"kind": "logistic" if k is None else "knn", "k": k, "threshold": tau,
                               **measure(out_of_fold, tau, knn=k is not None)})
    selected = select_candidate(candidates)
    fixed_cheap = measure([(sample, 1.) for sample in scored], 1., knn=False)
    report = {"rows": candidates, "selected": selected, "omitted_without_scores": len(samples) - len(scored),
              "dev_quality_margin": float(DEV_QUALITY_MARGIN), "fixed_cheap_passes_g_core": fixed_cheap["g_core"],
              "fixed_cheap": fixed_cheap,
              "folds": [[sample.case_id for sample in fold] for fold in folds]}
    if selected is None:
        return report, None
    estimator = train(scored, selected["k"])
    artifact = {
        "schema": MODEL_SCHEMA, "kind": selected["kind"], "threshold": selected["threshold"],
        "parameters": asdict(estimator), "embedding_model": DEFAULT_EMBEDDING_MODEL if selected["k"] else None,
        "embedding_dimensions": len(estimator.vectors[0]) if isinstance(estimator, CosineKNN) else None,
    }
    return report, artifact


def load_dev(path: Path) -> list[dict]:
    rows = load_dataset(path)
    if any(row.get("split") != "dev" for row in rows):
        raise ValueError("Fit chỉ nhận ca split=dev")
    return rows


def load_samples(
    cases: list[dict], matrix: Path, cheap: str, strong: str, embeddings: Path | None, *,
    reference_v2: bool = False, judge_version: str = "v1",
) -> list[Sample]:
    stored = json.loads(embeddings.read_bytes()) if embeddings is not None else {}
    arms = build_generator_arms(cases, matrix, reference_v2=reference_v2, judge_version=judge_version)
    for model in (cheap, strong):
        partition = matrix / model
        if (partition / f"answers_{model}.jsonl").is_file():
            arms[model] = build_generator_arms(
                cases, partition, reference_v2=reference_v2, judge_version=judge_version,
            )[model]
    samples = []
    for row in cases:
        case_id = row["case_id"]
        embedded = stored.get(case_id)
        if embedded is not None and embedded["prompt_sha256"] != prompt_hash(row["prompt"]):
            raise ValueError("Hash embedding không khớp dev")
        template = f"{row['domain']}:{row['pilot_template']}" if row.get("pilot_template") else None
        samples.append(Sample(
            case_id, row["lineage"], row["prompt"], arms[cheap][case_id], arms[strong][case_id], template,
            tuple(embedded["vector"]) if embedded else None, embedded["tokens"] if embedded else None,
        ))
    return samples


def write_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as file:
        file.write(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


async def embed_dev(cases: list[dict], app_id: str, out: Path, budget: Decimal) -> None:
    settings = get_settings()
    require_egress_app(app_id, settings, ActiveRoutingSettings())
    if not settings.openai_api_key.strip():
        raise ValueError("Cần OPENAI_API_KEY")
    out.mkdir(parents=True, exist_ok=True)
    path = out / "embeddings.json"
    if path.exists():
        raise ValueError("Đã có embeddings.json")
    ledger = BudgetLedger(out / "embedding_budget.jsonl", budget)
    async with AsyncOpenAI(api_key=settings.openai_api_key, base_url=OPENAI_BASE_URL, max_retries=0, timeout=4) as raw:
        client = SimpleNamespace(embeddings=BudgetedEmbeddings(raw.embeddings.create, ledger, EMBED_PRICE))

        class Capture:
            model = DEFAULT_EMBEDDING_MODEL
            vector = usage = None

            async def classify(self, prompt):
                vectors, self.usage = await embed_texts(client, self.model, [prompt], dimensions=DIMENSIONS)
                self.vector = vectors[0]
                return LLMClassification("general", "easy", 1., self.usage)

        records = {}
        for row in cases:
            capture = Capture()
            router = make_router("embedding", capture, app_id)
            outcome = await route_case(router, SimpleNamespace(
                prompt=row["prompt"], case_id=row["case_id"], dataset="dev", source="dev",
                difficulty=row["difficulty"], task_type=row["task_type"],
            ), app_id)
            if outcome["classifier_status"] != "success" or capture.usage is None or ledger.exhausted:
                raise ValueError("Embedding dev không hoàn tất trong cấu hình egress và ngân sách đã cấp")
            records[row["case_id"]] = {
                "prompt_sha256": prompt_hash(row["prompt"]), "vector": capture.vector, "tokens": capture.usage.prompt_tokens,
            }
        write_json(path, records)


def print_status(message: str) -> None:
    try:
        print(message)
    except (UnicodeError, OSError):
        # Output chẩn đoán không quyết định trạng thái của artifact đã ghi.
        pass


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):
        pass
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("embed", "fit"):
        command = commands.add_parser(name)
        command.add_argument("--dataset", required=True, type=Path)
        command.add_argument("--output-dir", type=Path, default=OUTPUT)
        if name == "embed":
            command.add_argument("--app-id", required=True)
            command.add_argument("--budget-usd", required=True, type=Decimal)
        else:
            command.add_argument("--matrix", required=True, type=Path)
            command.add_argument("--cheap", required=True)
            command.add_argument("--strong", required=True)
            embeddings = command.add_mutually_exclusive_group(required=True)
            embeddings.add_argument("--embeddings", type=Path)
            embeddings.add_argument("--logistic-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        cases = load_dev(args.dataset)
        if args.command == "embed":
            if not args.budget_usd.is_finite() or args.budget_usd <= 0:
                raise ValueError("Ngân sách cần hữu hạn và dương")
            asyncio.run(embed_dev(cases, args.app_id, args.output_dir, args.budget_usd))
            return 0
        report, artifact = fit(load_samples(cases, args.matrix, args.cheap, args.strong, args.embeddings),
                               compare_embeddings=not args.logistic_only)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        if any((args.output_dir / name).exists() for name in ("fit.json", "model.json")):
            raise ValueError("Chọn output mới cho lượt fit")
        write_json(args.output_dir / "fit.json", report | {"dataset_sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
                                                          "cheap": args.cheap, "strong": args.strong})
        if report["fixed_cheap_passes_g_core"]:
            print_status("Cảnh báo: app này có thể không cần router")
        if artifact is None:
            print_status("Không có cấu hình Router v2 đạt G-Core và biên 3 điểm phần trăm ngoài fold")
            return 1
        write_json(args.output_dir / "model.json", artifact | {"cheap": args.cheap, "strong": args.strong})
        print_status("Đã ghi model.json và fit.json")
        return 0
    except (OSError, ValueError, KeyError) as error:
        print_status(f"Router v2 · {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

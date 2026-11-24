"""Import and score the user-supplied corpora alongside the routing pilot."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from eval.pilot_data import Pilot, PilotCase, catalog, score_answer
from src.models.evaluation import EvaluationCase, QualityMeasurement, RubricVersion
from src.models.policy import PolicyVersion
from src.services.evaluation_datasets import sanitize_text
from src.services.prompt_routing import redact_pii

ROOT = Path(__file__).parent / "datasets" / "routing_supplement"
APP_MAP = {"it_helpdesk": "it-helpdesk", "customer_support": "cskh", "sales": "sales"}
TASK_MAP = {
    "faq": "question_answering", "qa": "question_answering", "classification": "general", "format": "general",
    "calculation": "conversion", "math": "conversion", "data_transform": "conversion", "security": "reasoning",
    "incident_analysis": "reasoning", "analysis": "reasoning", "planning": "reasoning", "architecture": "reasoning",
    "code_generation": "coding", "code_debug": "coding", "code_review": "coding", "sql": "coding",
    "writing": "creative_writing", "rewrite": "rewriting",
}
VERSION = "combined_v1"
RUBRIC_VERSION = "combined_rules_v1"
_PHONE = re.compile(r"(?<!\w)(?:\+84|0)[ .-]?[35789](?:[ .-]?\d){8}(?!\w)")
_QUANTITY = re.compile(r"([+-]?\d(?:[\d., ]*\d)?)\s*([%₫\w ]*)")
_UNIT = {
    "đ": ("vnd", 1), "₫": ("vnd", 1), "vnd": ("vnd", 1), "vnđ": ("vnd", 1), "đồng": ("vnd", 1),
    "giờ": ("minutes", 60), "h": ("minutes", 60), "phút": ("minutes", 1), "min": ("minutes", 1),
}


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def combined_catalog() -> dict:
    return {**catalog(), "fixed_strong": "gemini-3.6-flash"}


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _safe_text(text: str) -> str:
    return _PHONE.sub("[PHONE]", redact_pii(sanitize_text(text)))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def scoped_candidate(candidate: PolicyVersion | None, app_id: str) -> PolicyVersion | None:
    if candidate and candidate.snapshot.scope == "application" and candidate.snapshot.application_id == app_id:
        return candidate
    return None


def import_suite(source: Path, destination: Path = ROOT) -> None:
    filenames = ("routing_dataset.jsonl", "routing_prompts.jsonl", "routing_edge_cases.jsonl")
    answers, prompts, edges = (read_jsonl(source / name) for name in filenames)
    for rows in (answers, prompts, edges):
        if len({row["id"] for row in rows}) != len(rows):
            raise ValueError("Duplicate ID in source")
    edge_keys = {_normalized(row["prompt"]) for row in edges}
    duplicates = [row for row in prompts if _normalized(row["prompt"]) in edge_keys]
    classifier = [row for row in prompts if row not in duplicates]
    if any(row.get("category") == "edge" for row in classifier):
        raise ValueError("Edge prompt without a corresponding edge case")
    for rows in (answers, classifier, edges):
        for row in rows:
            for key in ("prompt", "reference_answer"):
                if isinstance(row.get(key), str):
                    row[key] = _safe_text(row[key])
            if row.get("rubric"):
                row["rubric"] = [_safe_text(item) for item in row["rubric"]]
    destination.mkdir(parents=True, exist_ok=True)
    for name, rows in (("answers", answers), ("classifier", classifier), ("edge_cases", edges)):
        (destination / f"{name}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8", newline="\n"
        )
    manifest = {"version": VERSION, "edge_duplicates": len(duplicates),
                "source_sha256": {name: hashlib.sha256((source / name).read_bytes()).hexdigest() for name in filenames}}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def _quantity(value: str) -> tuple[Decimal, str] | None:
    match = _QUANTITY.fullmatch(value)
    if not match:
        return None
    number, unit = match.groups()
    unit = unit.strip()
    if re.fullmatch(r"[+-]?\d{1,3}([ .]\d{3})+(,\d+)?", number):
        number = number.replace(" ", "").replace(".", "")
    if not re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?", number):
        return None
    canonical_unit, factor = _UNIT.get(unit, (unit, 1))
    return Decimal(number.replace(",", ".")) * factor, canonical_unit


def score_reference(response: str, reference: str) -> bool:
    actual, expected = (_normalized(item).rstrip(".!?") for item in (response, reference))
    if actual == expected:
        return True
    expected_quantity = _quantity(expected)
    return expected_quantity is not None and _quantity(actual) == expected_quantity


@dataclass(frozen=True)
class SupplementalCase(PilotCase):
    grading: str = "reference"

    def fixture_response(self) -> str:
        return self.answer["reference"] if self.grading == "reference" else "Phản hồi giả lập chờ rà soát rubric."


class RoutingSuite:
    def __init__(self, root: Path = ROOT) -> None:
        self.answers = read_jsonl(root / "answers.jsonl")
        self.classifier = read_jsonl(root / "classifier.jsonl")
        self.edges = read_jsonl(root / "edge_cases.jsonl")
        self.duplicates = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["edge_duplicates"]

    def supplemental(self, domain: str, split: str) -> tuple[SupplementalCase, ...]:
        source_split = {"dev": "dev", "test": "heldout"}[split]
        return tuple(
            SupplementalCase(
                case_id=f"attached_{row['id']}", lineage=f"attached_{row['id']}", topic=row["task_type"],
                task_type=TASK_MAP.get(row["task_type"], row["task_type"]), difficulty=row["difficulty_guess"],
                prompt=row["prompt"], answer={"grading": row["grading"], "reference": row["reference_answer"],
                                             "criteria": row["rubric"]}, grading=row["grading"],
            )
            for row in self.answers if APP_MAP[row["app"]] == domain and row["split"] == source_split
        )

    def payload(self, domain: str, split: str, app_id: str, limit: int | None = None) -> dict:
        pilot = Pilot(domain)
        payload = pilot.f05_payload(split, app_id)
        added = [
            {"case_id": row.case_id, "lineage_group": row.lineage, "application_id": app_id,
             "messages": [{"role": "user", "content": row.prompt}], "reference": json.dumps(row.answer, ensure_ascii=False),
             "task_type": row.task_type, "difficulty": row.difficulty}
            for row in self.supplemental(domain, split)
        ]
        pilot_cases = payload["cases"]
        reference = next(row for row in added if json.loads(row["reference"])["grading"] == "reference")
        rubric = next(row for row in added if json.loads(row["reference"])["grading"] == "rubric")
        cases = [pilot_cases[0], reference, rubric, *pilot_cases[1:], *(row for row in added if row not in (reference, rubric))]
        return {**payload, "version": f"{split}_{VERSION}", "source_ref": "routing_pilot+supplied_routing_dataset",
                "license_ref": "user_supplied_and_internal_synthetic", "cases": cases[:limit]}


def review_queue(cases: tuple[EvaluationCase, ...], rows: list[dict]) -> list[dict]:
    by_id = {case.case_id: case for case in cases}
    result = {}
    for row in rows:
        case = by_id.get(row["case_id"])
        if case is None or not row.get("response") or row["quality"]["value"] is not None:
            continue
        contract = json.loads(case.reference)
        if contract.get("grading") != "rubric":
            continue
        response, criteria = row["response"], contract["criteria"]
        key = case.case_id, _sha(response), _sha(json.dumps(criteria, ensure_ascii=False))
        result[key] = {"case_id": case.case_id, "response_sha256": key[1], "rubric_sha256": key[2],
                       "question": case.messages[-1].content, "response": response, "criteria": criteria,
                       "criteria_passed": [None] * len(criteria)}
    return list(result.values())


class CombinedScorer:
    """Keep missing rubric reviews distinct from wrong answers."""

    def __init__(self, reviews: tuple[dict, ...] = ()) -> None:
        self.reviews = {(r["case_id"], r["response_sha256"], r["rubric_sha256"]): r["criteria_passed"] for r in reviews}
        if len(self.reviews) != len(reviews):
            raise ValueError("Duplicate review of the same response and rubric")

    def verdict(self, case_id: str, answer: dict, response: str) -> bool | None:
        if answer.get("grading") == "reference":
            return score_reference(response, answer["reference"])
        if answer.get("grading") == "rubric":
            criteria = answer["criteria"]
            key = case_id, _sha(response), _sha(json.dumps(criteria, ensure_ascii=False))
            grades = self.reviews.get(key)
            if not isinstance(grades, list) or len(grades) != len(criteria) or not all(type(g) is bool for g in grades):
                return None
            return all(grades)
        return score_answer(response, answer)

    def score(self, case: EvaluationCase, response: str | None, rubric: RubricVersion) -> QualityMeasurement:
        if response is None:
            return QualityMeasurement(value=None, source=rubric.scorer_version, reason="NO_RESPONSE")
        verdict = self.verdict(case.case_id, json.loads(case.reference), response)
        if verdict is None:
            return QualityMeasurement(value=None, source=rubric.scorer_version, reason="NOT_MEASURED")
        return QualityMeasurement(value=Decimal(verdict), source=rubric.scorer_version)


def cheapest_fixed(left: dict, right: dict) -> str | None:
    """Assign a label only when both outcomes and candidate costs can support the comparison."""
    choices = []
    for row in (left, right):
        if row["outcome"] != "success":
            continue
        quality = row["quality"]["value"]
        if quality is None:
            return None
        if Decimal(quality) == 1:
            cost = row["cost"]["value"]
            if cost is None or row["actual_model"] is None:
                return None
            choices.append((Decimal(cost), row["actual_model"]))
    if not choices or (len(choices) == 2 and choices[0][0] == choices[1][0]):
        return None
    return min(choices)[1]


def _effective_config(snapshot: dict) -> dict:
    stored = snapshot["effective_config"]
    config = json.loads(stored) if isinstance(stored, str) else stored
    if not isinstance(config, dict):
        raise ValueError("Invalid effective config in live report")
    return config


def compare_live(first: Path, second: Path) -> tuple[dict, list[dict]]:
    directories = (first, second)
    reports = [json.loads((path / "report.json").read_text(encoding="utf-8")) for path in directories]
    for field in ("dataset_hash", "scope", "execution_settings", "policy_id", "policy_version"):
        if reports[0][field] != reports[1][field]:
            raise ValueError(f"Live run pair differs in {field}")
    candidate_configs = [_effective_config(report["candidate"]) for report in reports]
    classifiers = {config.get("classifier_model_id") for config in candidate_configs}
    model_prices = [sorted(json.dumps(price, sort_keys=True) for price in report["price_snapshot"]
                           if price["model_id"] not in classifiers) for report in reports]
    if model_prices[0] != model_prices[1]:
        raise ValueError("Live run pair differs in generation model prices")
    summaries, fixed = {}, []
    for path, report, config in zip(directories, reports, candidate_configs, strict=True):
        if (report["execution_mode"] != "live" or report["rubric_version"] != RUBRIC_VERSION
                or config.get("f03_config_hash") is None):
            raise ValueError("Comparison requires two combined live runs")
        role = _effective_config(report["baseline"])["pilot_role"]
        router = {"rules": "rules-only", "llm": "llm-router"}[config["router_mode"]]
        for summary in report["results"]:
            name = role if summary["strategy"] == "fixed_model" else router
            count = summary.get("total_cases", 0)
            cost = summary.get("total_cost_usd")
            measured = summary.get("coverage", {}).get("cost", {}).get("available")
            per_thousand = str(Decimal(cost) * 1000 / count) if count and measured == count and cost is not None else None
            summaries[name] = {**summary, "strategy": name, "run_id": report["run_id"],
                               "usd_per_1000_requests": per_thousand}
            if name == "llm-router":
                summaries[name].update(
                    classifier_provider=config.get("classifier_provider"),
                    classifier_model_id=config.get("classifier_model_id"),
                    classifier_prompt_version=config.get("classifier_prompt_version"),
                )
        rows = json.loads((path / "cases.json").read_text(encoding="utf-8"))
        fixed.append({(row["case_id"], row["repetition"], row["input_hash"]): row
                      for row in rows if row["strategy"] == "fixed_model" and row["run_id"] == report["run_id"]})
    snapshot_hashes = {config["f03_config_hash"] for config in candidate_configs}
    if len(snapshot_hashes) != 1 or len(summaries) != 4 or not fixed[0] or fixed[0].keys() != fixed[1].keys():
        raise ValueError("Require all four arms on the same cases and F03 snapshot")
    labels = [{"case_id": key[0], "repetition": key[1], "input_hash": key[2],
               "label_cheapest_correct_model": cheapest_fixed(fixed[0][key], fixed[1][key])} for key in fixed[0]]
    return {"source": "live", "dataset_hash": reports[0]["dataset_hash"], "results": list(summaries.values()),
            "cost_labels_available": sum(row["label_cheapest_correct_model"] is not None for row in labels)}, labels

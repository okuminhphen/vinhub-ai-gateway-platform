"""Kiểm tra schema, trùng lặp và PII của bộ benchmark router."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from eval.build_clean_suite import DOMAINS, normalize_prompt, sha256_bytes
from src.services.prompt_classifier import TASK_TYPES
from src.services.prompt_routing import PII_RULE_PATTERNS, redact_pii

TEMPLATE_LIMIT = 2
PILOT_TEXT = "routing_pilot_dev_text"
PILOT_TOOL = "routing_pilot_dev_tool"
GRADINGS = ("json", "reference", "rubric", "tool")
EMAIL_PATTERN = next(pattern for name, pattern in PII_RULE_PATTERNS if name == "email")
# Giá trị fixture đang dùng trong tests/test_services/test_prompt_routing.py.
# Chỉ miễn chính xác hai số này. Không miễn cả dải đầu số hay token bí mật.
FIXTURE_NUMBERS = re.compile(r"(?<!\d)(?:001099012345|4111(?:[ -]?1111){3})(?!\d)")


@dataclass(frozen=True)
class Dataset:
    records: list[tuple[int, dict]]
    malformed: tuple[int, ...] = ()
    sha256: str | None = None


def read_dataset(path: Path, *, canonical_eol: bool = False) -> Dataset:
    """Một lần đọc cho cả kiểm tra và checksum. Lỗi parse chỉ giữ số dòng."""
    raw = path.read_bytes()
    checksum = sha256_bytes(raw.replace(b"\r\n", b"\n") if canonical_eol else raw)
    try:
        lines = raw.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        return Dataset([], (1,), checksum)
    records, malformed = [], []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            malformed.append(number)
            continue
        if isinstance(row, dict):
            records.append((number, row))
        else:
            malformed.append(number)
    return Dataset(records, tuple(malformed), checksum)


def nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def contains_unapproved_pii(prompt: str) -> bool:
    if redact_pii(prompt) == prompt:
        return False
    exempted = EMAIL_PATTERN.sub(
        lambda match: "[FIXTURE_EMAIL]" if match.group().casefold().endswith(".test") else match.group(),
        prompt,
    )
    exempted = FIXTURE_NUMBERS.sub("[FIXTURE_NUMBER]", exempted)
    return redact_pii(exempted) != exempted


def is_pilot_source(source: object) -> bool:
    return isinstance(source, str) and (source == "pilot" or source.startswith(("pilot_", "routing_pilot")))


def pilot_template(row: dict) -> tuple[str, str] | None:
    domain = row.get("domain")
    if domain not in DOMAINS:
        return None
    template = row.get("pilot_template")
    if not nonempty(template) and is_pilot_source(row.get("source")):
        case_id = row.get("case_id")
        template = case_id.partition("_")[2] if isinstance(case_id, str) else ""
    return (domain, template) if nonempty(template) else None


def capped_template(row: dict) -> tuple[str, str] | None:
    if row.get("source") in (PILOT_TEXT, "routing_pilot_dev", "pilot", "pilot_dev") and row.get("grading") != "tool":
        return pilot_template(row)
    return None


def distinct_tool_fixtures(left: dict, right: dict) -> bool:
    """Khuôn tool có câu hỏi giống nhau nhưng dùng hồ sơ synthetic khác."""
    return all(
        row.get("source") == PILOT_TOOL and row.get("grading") == "tool"
        and row.get("domain") in DOMAINS
        and row.get("db") == f"eval/datasets/routing_pilot/{row['domain']}/db.json"
        for row in (left, right)
    ) and left.get("calls") != right.get("calls")


def lineage_key(row: dict) -> tuple[str, str]:
    return ("tool" if row.get("source") == PILOT_TOOL and row.get("grading") == "tool" else "text", row["lineage"])


def case_issues(row: dict) -> list[str]:
    errors = []
    if not all(nonempty(row.get(name)) for name in ("case_id", "lineage", "prompt")):
        errors.append("schema_identity")
    if row.get("domain") not in DOMAINS:
        errors.append("schema_domain")
    task = row.get("task_type")
    if not isinstance(task, str) or task not in TASK_TYPES:
        errors.append("schema_task_type")
    if is_pilot_source(row.get("source")) and pilot_template(row) is None:
        errors.append("schema_template")

    grading = row.get("grading")
    rubric, calls = row.get("rubric"), row.get("calls")
    if grading == "json" and not isinstance(row.get("answer"), dict):
        errors.append("schema_json")
    if grading == "reference" and not nonempty(row.get("answer")):
        errors.append("schema_reference")
    if grading == "rubric" and (
        not isinstance(rubric, list) or not 2 <= len(rubric) <= 4 or not all(map(nonempty, rubric))
    ):
        errors.append("schema_rubric")
    if grading == "tool" and (
        not nonempty(row.get("db")) or not isinstance(calls, list) or not calls or
        not all(isinstance(call, dict) and nonempty(call.get("name")) and isinstance(call.get("arguments"), dict)
                for call in calls)
    ):
        errors.append("schema_tool")
    if grading not in GRADINGS:
        errors.append("schema_grading")
    if nonempty(row.get("prompt")) and contains_unapproved_pii(row["prompt"]):
        errors.append("pii")
    return errors


def char_grams(text: str) -> set[str]:
    return {text[i:i + 5] for i in range(len(text) - 4)} if len(text) >= 5 else {text}


class PromptIndex:
    def __init__(self) -> None:
        self.entries: list[tuple[int, str, set[str]]] = []

    def add(self, index: int, normalized: str) -> None:
        self.entries.append((index, normalized, char_grams(normalized)))

    def matches(self, normalized: str):
        grams = char_grams(normalized)
        for index, prior, prior_grams in self.entries:
            if prior == normalized:
                yield index, "duplicate_prompt"
            elif 5 * min(len(grams), len(prior_grams)) >= 4 * max(len(grams), len(prior_grams)):
                common = len(grams & prior_grams)
                if 5 * common >= 4 * (len(grams) + len(prior_grams) - common):
                    yield index, "near_prompt"


@dataclass
class IndexedDataset:
    dataset: Dataset
    allow_tool_fixtures: bool = False

    def __post_init__(self) -> None:
        self.issues: dict[str, set[int]] = defaultdict(set)
        self.ids: dict[str, list[int]] = defaultdict(list)
        self.lineages: dict[str, list[int]] = defaultdict(list)
        self.within_lineages: dict[tuple[str, str], list[int]] = defaultdict(list)
        self.prompts = PromptIndex()
        self.templates: dict[tuple[str, str], list[int]] = defaultdict(list)
        if self.dataset.malformed:
            self.issues["invalid_jsonl"].update(self.dataset.malformed)
        if not self.dataset.records and not self.dataset.malformed:
            self.issues["empty_dataset"].add(0)
        self.rows_by_line = dict(self.dataset.records)
        for line, row in self.dataset.records:
            self.add(line, row)
        for key, groups, limit in (
            ("duplicate_case_id", self.ids, 1), ("duplicate_lineage", self.within_lineages, 1),
            ("template_limit", self.templates, TEMPLATE_LIMIT),
        ):
            for lines in groups.values():
                if len(lines) > limit:
                    self.issues[key].update(lines)

    def add(self, line: int, row: dict) -> None:
        for key in case_issues(row):
            self.issues[key].add(line)
        for field, groups in (("case_id", self.ids), ("lineage", self.lineages)):
            if nonempty(row.get(field)):
                groups[row[field]].append(line)
        if nonempty(row.get("lineage")):
            key = lineage_key(row) if self.allow_tool_fixtures else ("sealed", row["lineage"])
            self.within_lineages[key].append(line)
        template = capped_template(row)
        if template is not None:
            self.templates[template].append(line)
        if nonempty(row.get("prompt")):
            prompt = normalize_prompt(row["prompt"])
            for prior, code in self.prompts.matches(prompt):
                if self.allow_tool_fixtures and code == "near_prompt" and distinct_tool_fixtures(self.rows_by_line[prior], row):
                    continue
                self.issues[code].update((prior, line))
            self.prompts.add(line, prompt)


def validate(dev: Dataset, sealed: Dataset | None = None) -> tuple[IndexedDataset, IndexedDataset | None]:
    a = IndexedDataset(dev, allow_tool_fixtures=True)
    if sealed is None:
        return a, None
    b = IndexedDataset(sealed)
    for key, left, right in (("cross_case_id", a.ids, b.ids), ("cross_lineage", a.lineages, b.lineages)):
        for common in left.keys() & right.keys():
            a.issues[key].update(left[common])
            b.issues[key].update(right[common])
    for line, prompt, _ in b.prompts.entries:
        for dev_line, code in a.prompts.matches(prompt):
            key = "cross_near_prompt" if code == "near_prompt" else "cross_exact_prompt"
            a.issues[key].add(dev_line)
            b.issues[key].add(line)
    return a, b


def print_summary(line: str) -> None:
    try:
        print(line)
    except UnicodeEncodeError:
        print(line.encode("ascii", errors="backslashreplace").decode("ascii"))


def print_validation(dev: IndexedDataset, sealed: IndexedDataset | None = None) -> bool:
    sealed_ids = sealed.ids if sealed is not None else {}
    dev_ids = {
        line: redact_pii(row["case_id"]) for line, row in dev.dataset.records
        if nonempty(row.get("case_id")) and row["case_id"] not in sealed_ids
    }
    print_summary(f"Dev · {len(dev.dataset.records)} ca · {sum(map(len, dev.issues.values()))} lỗi theo loại")
    for code, lines in sorted(dev.issues.items()):
        names = [dev_ids.get(line, f"dòng {line}" if line else "tập rỗng") for line in sorted(lines)]
        print_summary(f"  {code} ({len(lines)}) {json.dumps(names, ensure_ascii=False)}")
    if sealed is not None:
        print_summary(f"Test niêm phong · {len(sealed.dataset.records)} ca · {sum(map(len, sealed.issues.values()))} lỗi theo loại")
        for code, lines in sorted(sealed.issues.items()):
            print_summary(f"  {code} ({len(lines)})")
    return not dev.issues and (sealed is None or not sealed.issues)


def sealed_counts(dataset: Dataset) -> dict:
    # Chỉ xuất nhóm đã kiểm tra theo tập nhãn cố định. Source có thể chứa thông tin tùy ý.
    groups = Counter(
        f"{row['domain']}:{row['task_type']}:{row['grading']}" for _, row in dataset.records
    )
    return {"total": len(dataset.records), "by_domain_task_grading": dict(sorted(groups.items()))}


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):
        # Streams injected by callers and some Windows consoles cannot reconfigure.
        pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev", required=True, type=Path)
    parser.add_argument("--sealed-test", type=Path)
    try:
        args = parser.parse_args(argv)
    except SystemExit as error:
        return 1 if error.code else 0
    try:
        dev = read_dataset(args.dev)
    except OSError:
        print_summary("Dev · lỗi đọc tệp (1)")
        return 1
    try:
        sealed = read_dataset(args.sealed_test) if args.sealed_test is not None else None
    except OSError:
        print_summary("Test niêm phong · lỗi đọc tệp (1)")
        return 1
    return 0 if print_validation(*validate(dev, sealed)) else 1


if __name__ == "__main__":
    raise SystemExit(main())

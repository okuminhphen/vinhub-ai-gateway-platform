"""Dựng clean_v2 từ các tập đã có và câu dev do nhóm cung cấp."""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from itertools import zip_longest
from pathlib import Path

from eval.build_clean_suite import (
    DATASETS,
    DOMAINS,
    ROOT,
    SEED,
    SUPP_APP_TO_DOMAIN,
    _convert_pilot_row,
    _convert_supp_row,
    normalize_prompt,
    sha256_bytes,
)
from eval.validate_dataset import (
    PILOT_TEXT,
    PILOT_TOOL,
    TEMPLATE_LIMIT,
    Dataset,
    PromptIndex,
    capped_template,
    case_issues,
    distinct_tool_fixtures,
    lineage_key,
    pilot_template,
    print_validation,
    read_dataset,
    sealed_counts,
    validate,
)

OUT = DATASETS / "clean_v2"
NEW_CASES = "new_dev_cases.jsonl"
DEV_TARGET = 350
TEST_TARGET = (150, 200)
TOOL_TARGET = 30


def read_public_sources(out: Path) -> tuple[list[dict], dict[str, str]]:
    old_dev = DATASETS / "clean_v1/dev.jsonl"
    supplement_path = DATASETS / "routing_supplement/answers.jsonl"
    cohort_path = ROOT / "handoff/evidence/pilot-cohort-48.json"
    answers_path = ROOT / "results/f05-heldout-e2e/answers_mini54.jsonl"
    heldout_manifest_path = answers_path.with_name("manifest.json")
    checksums = {}

    def data_at(path: Path, source_key: str | None = None) -> list[dict]:
        dataset = read_dataset(path, canonical_eol=True)
        if dataset.malformed:
            raise ValueError(f"Nguồn dev không phải JSONL hợp lệ: {path.name} ({len(dataset.malformed)} dòng)")
        checksums[source_key or path.relative_to(ROOT.parent).as_posix()] = dataset.sha256
        return [row for _, row in dataset.records]

    def json_at(path: Path, *, parse: bool = True):
        payload = path.read_bytes()
        checksums[path.relative_to(ROOT.parent).as_posix()] = sha256_bytes(payload.replace(b"\r\n", b"\n"))
        return json.loads(payload) if parse else None

    heldout_ids = list(dict.fromkeys(row["case_id"] for row in data_at(answers_path)))
    heldout_manifest = json_at(heldout_manifest_path)
    if len(heldout_ids) != heldout_manifest["cases"]:
        raise ValueError("Số ID trong ma trận 25/11 lệch manifest")
    cohort = json_at(cohort_path)
    cohort_ids = [row["case_id"] for rows in cohort["domains"].values() for row in rows]
    if len(set(cohort_ids)) != cohort["case_count"]:
        raise ValueError("Số ID trong cohort lệch manifest")

    pilot, population = {}, {}
    for domain in DOMAINS:
        db = DATASETS / "routing_pilot" / domain / "db.json"
        json_at(db, parse=False)
        for split in ("dev", "test"):
            path = db.with_name(f"{split}.jsonl")
            for original in data_at(path):
                calls = original["calls"]
                row = _convert_pilot_row(original, domain)
                row.update(
                    prompt=original["prompt"], pilot_template=original["case_id"].partition("_")[2],
                    source=PILOT_TOOL if calls else PILOT_TEXT,
                )
                if calls:
                    row.update(grading="tool", calls=calls, db=db.relative_to(ROOT.parent).as_posix())
                population[row["case_id"]] = row
                if split == "dev":
                    pilot[row["case_id"]] = row

    supp_dev = []
    for original in data_at(supplement_path):
        if original["app"] not in SUPP_APP_TO_DOMAIN:
            continue
        row = _convert_supp_row(original, "dev")
        row["prompt"] = original["prompt"]
        population[row["case_id"]] = row
        if original["split"] == "dev":
            supp_dev.append(row)

    # Khuôn gốc đi theo metadata dù ca được nhập qua một tập đã đo trước đó.
    base = []
    for row in data_at(old_dev):
        raw = population.get(row["case_id"], {})
        base.append(row | {key: raw[key] for key in ("pilot_template",) if key in raw} | {"source": "clean_v1_dev"})
    heldout = [population[case_id] | {"source": "heldout_25nov"} for case_id in heldout_ids]
    cohort_rows = [population[case_id] | {"source": "cohort_48"} for case_id in cohort_ids]

    rng = random.Random(SEED)
    pilot_candidates = sorted(pilot.values(), key=lambda row: row["case_id"])
    rng.shuffle(pilot_candidates)
    text = [row for row in pilot_candidates if row["source"] == PILOT_TEXT]
    tools_by_domain = [
        [row for row in pilot_candidates if row["source"] == PILOT_TOOL and row["domain"] == domain]
        for domain in sorted(DOMAINS)
    ]
    tools = [row for batch in zip_longest(*tools_by_domain) for row in batch if row is not None]
    new_path = out / NEW_CASES
    new = []
    if new_path.exists():
        new = [row | {"source": "codex_synthetic_v2"}
               for row in data_at(new_path, f"eval/datasets/clean_v2/{NEW_CASES}")]
    return [*base, *heldout, *cohort_rows, *supp_dev, *text, *tools, *new], checksums


def select_cases(rows: list[dict]) -> tuple[list[dict], dict]:
    selected, ids, lineages = [], set(), set()
    prompts = PromptIndex()
    templates: Counter = Counter()
    tool_counts: Counter = Counter()
    counts_in: Counter = Counter()
    counts_out: Counter = Counter()
    rejected: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        source = row["source"]
        counts_in[source] += 1
        identity, lineage = row["case_id"], lineage_key(row)
        normalized = normalize_prompt(row["prompt"])
        template = capped_template(row)
        domain = row["domain"]
        matches = {code for i, code in prompts.matches(normalized)
                   if code == "duplicate_prompt" or not distinct_tool_fixtures(row, selected[i])}
        reason = next((code for code, blocked in (
            ("duplicate_case_id", identity in ids),
            ("duplicate_lineage", lineage in lineages),
            ("duplicate_prompt", "duplicate_prompt" in matches),
            ("near_prompt", "near_prompt" in matches),
            ("template_limit", template is not None and templates[template] >= TEMPLATE_LIMIT),
            ("tool_limit", source == PILOT_TOOL and tool_counts[domain] >= TOOL_TARGET),
        ) if blocked), None)
        if reason is not None:
            rejected[source][reason] += 1
            continue
        ids.add(identity)
        lineages.add(lineage)
        prompts.add(len(selected), normalized)
        if template is not None:
            templates[template] += 1
        if source == PILOT_TOOL:
            tool_counts[domain] += 1
        selected.append(row | {"split": "dev", "input_hash": sha256_bytes(normalized.encode("utf-8"))})
        counts_out[source] += 1
    selection = {
        source: {"input": count, "selected": counts_out[source], "excluded": dict(sorted(rejected[source].items()))}
        for source, count in counts_in.items()
    }
    return selected, selection


def dev_counts(rows: list[dict]) -> dict:
    fields = ("domain", "task_type", "grading", "source")
    return {
        "total": len(rows),
        **{f"by_{field}": dict(sorted(Counter(row[field] for row in rows).items())) for field in fields},
        "by_domain_task_grading_source": dict(sorted(Counter(
            ":".join(row[field] for field in fields) for row in rows
        ).items())),
    }


def build_dataset(
    candidates: list[dict], out: Path = OUT, *,
    sealed_test: Path | None = None, source_sha256: dict[str, str] | None = None,
) -> dict:
    invalid = [(index, row) for index, row in enumerate(candidates, start=1)
               if not isinstance(row.get("source"), str) or case_issues(row)]
    if invalid:
        errors, _ = validate(Dataset(invalid))
        print_validation(errors)
        raise ValueError("Nguồn dev có lỗi schema hoặc PII")

    selected, selection = select_cases(candidates)
    if sealed_test is not None and sealed_test.resolve() in {
        (out / "dev.jsonl").resolve(), (out / "manifest.json").resolve(), (out / NEW_CASES).resolve(),
    }:
        raise ValueError("Tệp test niêm phong trùng với đầu vào hoặc đầu ra công khai của clean_v2")
    try:
        sealed = read_dataset(sealed_test) if sealed_test is not None else None
    except OSError as error:
        raise ValueError("Test niêm phong · lỗi đọc tệp (1)") from error
    checks = validate(Dataset(list(enumerate(selected, start=1))), sealed)
    if not print_validation(*checks):
        raise ValueError("Bộ dữ liệu có lỗi kiểm tra")

    dev_bytes = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in selected).encode("utf-8")
    templates = Counter(":".join(key) for row in selected if (key := pilot_template(row)) is not None)
    tools = Counter(row["domain"] for row in selected if row["source"] == PILOT_TOOL)
    new = selection.get("codex_synthetic_v2", {"input": 0, "selected": 0})
    manifest = {
        "version": "clean_v2", "seed": SEED, "domains": list(DOMAINS), "test_sealed": sealed is not None,
        "test_size_in_target": TEST_TARGET[0] <= len(sealed.records) <= TEST_TARGET[1] if sealed else None,
        "new_dev_cases": new["selected"], "new_dev_input_cases": new["input"],
        "targets": {"dev_cases": DEV_TARGET, "test_cases": list(TEST_TARGET), "tool_per_domain": TOOL_TARGET},
        "counts": {"dev": dev_counts(selected), "test": sealed_counts(sealed) if sealed is not None else None},
        "templates": {
            "limit": TEMPLATE_LIMIT, "limit_source": PILOT_TEXT, "total": len(templates),
            "by_domain_template": dict(sorted(templates.items())),
            "capped_by_domain_template": dict(sorted(Counter(
                ":".join(key) for row in selected if (key := capped_template(row)) is not None
            ).items())),
        },
        "pilot_tool_cases": {domain: tools[domain] for domain in DOMAINS},
        "selection": selection,
        "input_hashes": {row["case_id"]: row["input_hash"] for row in selected},
        "sha256": {"dev.jsonl": sha256_bytes(dev_bytes), **({"sealed_test": sealed.sha256} if sealed else {})},
        "source_sha256_line_endings": "lf",
        "source_sha256": dict(sorted((source_sha256 or {}).items())),
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "dev.jsonl").write_bytes(dev_bytes)
    (out / "manifest.json").write_bytes((json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    print(f"Câu dev mới · {new['selected']}/{new['input']} ca được chọn")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sealed-test", type=Path)
    args = parser.parse_args(argv)
    try:
        candidates, source_sha256 = read_public_sources(OUT)
        manifest = build_dataset(candidates, sealed_test=args.sealed_test, source_sha256=source_sha256)
    except (OSError, ValueError, KeyError) as error:
        print(f"Lỗi build clean_v2 · {error}")
        return 1
    print(f"Dev · {manifest['counts']['dev']['total']}/{DEV_TARGET} ca mục tiêu · {manifest['counts']['dev']['by_source']}")
    print(f"Tool pilot · {manifest['pilot_tool_cases']} · mục tiêu {TOOL_TARGET}/app")
    if not manifest["test_sealed"]:
        print("Chưa có tệp test niêm phong")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

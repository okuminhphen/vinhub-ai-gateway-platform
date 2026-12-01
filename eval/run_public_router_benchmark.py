"""Thu ma trận qua Gateway F01 theo yêu cầu và tổng hợp báo cáo public offline."""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import time
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from eval.fit_router_v2 import Sample, fit, predict, train
from eval.guarded import BudgetLedger
from eval.outcomes import SCORED, Outcome, append_row, read_rows, summarize
from eval.public_benchmark_data import DATA_ROOT, OUTPUT_CAPS, SEED, public_output, read_jsonl, write_json
from eval.public_benchmark_grading import HUMANEVAL_IMAGE, grade_answer, grade_humaneval, resolve_sandbox
from src.services.prompt_routing import classify_prompt, redact_pii

ARMS = ("cheap", "strong")
TITLES = {
    "fixed_cheap": "Fixed-cheap", "fixed_strong": "Fixed-strong", "rules_only": "Rules-only",
    "classifier_v1": "Classifier v1", "router_v2_in_domain": "Router v2 trong bộ",
    "router_v2_transfer": "Router v2 chuyển giao", "router_v2_combined": "Router v2 kết hợp",
    "oracle": "Oracle", "random": "Random",
}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _rows(dataset: str, split: str) -> list[dict]:
    root = public_output(DATA_ROOT / dataset)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    payload = (root / f"{split}.json").read_bytes()
    if sha256(payload).hexdigest() != manifest[f"{split}_sha256"]:
        raise ValueError("SHA-256 của split công khai không khớp manifest")
    return json.loads(payload)


def _gateway_request(
    url: str, key: str, model: str, prompt: str, *, endpoint: str = "/v1/chat/completions",
) -> dict:
    request = Request(url + endpoint, data=json.dumps({
        "model": model, "messages": [{"role": "user", "content": redact_pii(prompt)}], "temperature": 0,
    }).encode(), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Gateway-Cache": "bypass",
    })
    with build_opener(_NoRedirect()).open(request, timeout=60) as response:
        return json.load(response)


def _positive_decimal(text: str) -> Decimal:
    try:
        result = Decimal(text)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("Cần số USD hợp lệ") from exc
    if not result.is_finite() or result <= 0:
        raise argparse.ArgumentTypeError("Cần số USD hữu hạn lớn hơn 0")
    return result


def _check_gateway_url(url: str) -> None:
    remote = urlsplit(url)
    if remote.scheme not in ("https", "http") or not remote.hostname or remote.username or remote.query or remote.fragment:
        raise ValueError("Cần URL Gateway hợp lệ")
    if remote.scheme == "http" and remote.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Gateway ngoài máy phải dùng HTTPS")


def collect(args: argparse.Namespace) -> None:
    _check_gateway_url(args.gateway)
    if args.cheap_model == args.strong_model or "auto" in (args.cheap_model, args.strong_model):
        raise ValueError("Cần hai ID model cố định khác nhau")
    cap = OUTPUT_CAPS[args.dataset]
    if args.configured_output_cap != cap:
        raise ValueError(f"Đặt giới hạn output trên Gateway cho bộ này thành {cap} token")
    key = os.environ.get("P135_PUBLIC_EVAL_GATEWAY_KEY")
    if not key:
        raise ValueError("Cần P135_PUBLIC_EVAL_GATEWAY_KEY trong môi trường của lệnh")
    image, humaneval = None, {}
    if args.dataset == "humaneval-plus":
        if args.humaneval_source is None:
            raise ValueError("Cần --humaneval-source trỏ đến tệp HumanEval+ đã tải")
        image = resolve_sandbox(args.sandbox_image)
        manifest = json.loads((DATA_ROOT / args.dataset / "manifest.json").read_text(encoding="utf-8"))
        if sha256(args.humaneval_source.read_bytes()).hexdigest() != manifest["input_sha256"]:
            raise ValueError("SHA-256 nguồn HumanEval+ không khớp manifest")
        humaneval = {row["task_id"]: row for row in read_jsonl(args.humaneval_source)}
    rows = _rows(args.dataset, args.split)
    run_dir = public_output(DATA_ROOT / args.dataset / "matrix" / args.split)
    config_path = run_dir / "profile.json"
    config = {"cheap": args.cheap_model, "strong": args.strong_model, "output_cap": cap, "sandbox_image": image}
    _pin_profile(config_path, config)
    ledger = BudgetLedger(run_dir / "budget.jsonl", args.budget)
    for arm in ARMS:
        path = run_dir / f"{arm}.jsonl"
        completed = read_rows(path)
        for case in rows:
            if case["id"] in completed:
                continue
            call_id = ledger.reserve(args.max_cost_per_request, arm=arm, case_id=case["id"])
            try:
                response = _gateway_request(args.gateway.rstrip("/"), key, config[arm], case["prompt"])
            except (HTTPError, URLError, TimeoutError, ValueError):
                append_row(path, {"case_id": case["id"], "status": "provider_error"})
                time.sleep(args.interval_seconds)
                continue
            metadata = response["gateway_metadata"]
            value = metadata.get("estimated_cost_usd")
            cost = Decimal(value) if value is not None else None
            if cost is not None:
                ledger.settle(call_id, cost)
            usage = response.get("usage")
            if response.get("model") != config[arm] or (usage and usage["completion_tokens"] > cap):
                raise ValueError("Model hoặc trần token thực tế lệch cấu hình benchmark")
            if ledger.exhausted:
                raise ValueError("Chi phí thực vượt mức dự phòng. Lượt thu dừng để đối soát.")
            answer = response["choices"][0]["message"]["content"]
            correct = (
                grade_humaneval(answer, humaneval[case["id"]], image) if image
                else grade_answer(args.dataset, answer, case["reference"])
            )
            append_row(path, {
                "case_id": case["id"], "status": "correct" if correct else "wrong",
                "cost_usd": str(cost) if cost is not None else None, "latency_ms": metadata.get("latency_ms"),
            })
            time.sleep(args.interval_seconds)
    print(json.dumps(ledger.totals(), default=str))


def _pin_profile(path: Path, profile: dict) -> None:
    if path.exists() and json.loads(path.read_text(encoding="utf-8")) != profile:
        raise ValueError("Ma trận đã ghim cấu hình khác")
    write_json(path, profile)


def collect_classifier(args: argparse.Namespace) -> None:
    _check_gateway_url(args.gateway)
    if args.cheap_model == args.strong_model or not re.fullmatch(r"[A-Za-z0-9_-]+", args.app_id):
        raise ValueError("Cần hai model cố định khác nhau và ID app hợp lệ")
    token = os.environ.get("P135_PUBLIC_EVAL_DASHBOARD_TOKEN")
    if not token:
        raise ValueError("Cần P135_PUBLIC_EVAL_DASHBOARD_TOKEN từ phiên có quyền Playground")
    root = public_output(DATA_ROOT / args.dataset)
    path = root / "classifier_v1_public-test.jsonl"
    profile = {
        "profile": "classifier_v1", "cheap": args.cheap_model,
        "strong": args.strong_model, "app_id": args.app_id,
    }
    _pin_profile(root / "classifier_v1_profile.json", profile)
    ledger = BudgetLedger(root / "classifier_v1_budget.jsonl", args.budget)
    rows = _rows(args.dataset, "public-test")
    previous = read_rows(path)
    endpoint = f"/api/v1/applications/{quote(args.app_id, safe='')}/playground"
    for case in rows:
        if case["id"] in previous:
            continue
        call_id = ledger.reserve(args.max_cost_per_request, strategy="classifier_v1", case_id=case["id"])
        try:
            response = _gateway_request(args.gateway.rstrip("/"), token, "auto", case["prompt"], endpoint=endpoint)
        except (HTTPError, URLError, TimeoutError, ValueError):
            append_row(path, {"case_id": case["id"], "status": "provider_error"})
            time.sleep(args.interval_seconds)
            continue
        metadata = response["gateway_metadata"]
        charged = metadata.get("estimated_cost_usd")
        if charged is not None:
            ledger.settle(call_id, Decimal(charged))
        if ledger.exhausted:
            raise ValueError("Chi phí thực vượt mức dự phòng. Lượt thu dừng để đối soát.")
        selected = metadata.get("selected_model")
        tiers = {args.cheap_model: "cheap", args.strong_model: "strong"}
        calls = metadata.get("call_costs", {}).get("classifier", [])
        if selected not in tiers or len(calls) != 1:
            raise ValueError("Trace cần ghi một lượt classifier v1 và chọn một trong hai model đã ghim")
        append_row(path, {
            "case_id": case["id"], "tier": tiers[selected], "cost_usd": calls[0].get("estimated_cost_usd"),
        })
        time.sleep(args.interval_seconds)
    print(json.dumps(ledger.totals(), default=str))


def _matrix(dataset: str, split: str, rows: list[dict]) -> dict[str, dict[str, Outcome]]:
    root = public_output(DATA_ROOT / dataset / "matrix" / split)
    arms = {}
    for arm in ARMS:
        saved = read_rows(root / f"{arm}.jsonl")
        arms[arm] = {}
        for row in rows:
            value = saved.get(row["id"], {})
            cost = value.get("cost_usd")
            arms[arm][row["id"]] = Outcome(
                value.get("status", "not_run"), arm, Decimal(cost) if cost is not None else None,
                latency_ms=value.get("latency_ms"),
            )
    return arms


def _samples(dataset: str, rows: list[dict], arms: dict[str, dict[str, Outcome]]) -> list[Sample]:
    return [
        Sample(f"{dataset}/{row['id']}", f"{dataset}/{row['id']}", row["prompt"],
               arms["cheap"][row["id"]], arms["strong"][row["id"]])
        for row in rows
    ]


def _fit_route(dev: list[Sample], test: list[Sample]) -> tuple[list[str | None], dict | None]:
    scored = [sample for sample in dev if sample.label is not None]
    try:
        report, _ = fit(scored, compare_embeddings=False)
    except ValueError:
        return [None] * len(test), None
    selected = report["selected"]
    if selected is None:
        # Báo cả kết quả ứng viên thua, dùng cấu hình tốt nhất theo dev ngoài fold.
        selected = min(report["rows"], key=lambda row: (-row["correct"], Decimal(row["cost_usd"]), row["threshold"]))
    fitted = train(scored, None)
    choices = ["cheap" if predict(fitted, sample) >= selected["threshold"] else "strong" for sample in test]
    return choices, {
        "dev_gate": report["selected"] is not None, "threshold": selected["threshold"],
        "dev_scored": len(scored), "selection": "dev_out_of_fold",
    }


def _oracle(cheap: Outcome, strong: Outcome) -> Outcome:
    if cheap.status not in SCORED or strong.status not in SCORED:
        return Outcome("not_run")
    correct = [row for row in (cheap, strong) if row.status == "correct"]
    eligible = correct or [cheap, strong]
    return min(eligible, key=lambda row: row.generator_cost if row.generator_cost is not None else Decimal("Infinity"))


def _g_core(metrics: dict, strong: dict, size: int) -> bool | None:
    if (size < 60 or metrics["scored_cases"] != size or strong["scored_cases"] != size
            or metrics["total_cost_cases"] != size or strong["total_cost_cases"] != size):
        return None
    baseline = Decimal(strong["total_cost_usd"])
    if baseline <= 0:
        return None
    return (metrics["correct"] - strong["correct"]) * 20 >= -size and Decimal(metrics["total_cost_usd"]) <= baseline * Decimal(".70")


def build_report(dataset: str, dev: list[Sample], transfer: list[Sample]) -> dict:
    rows = _rows(dataset, "public-test")
    ids = [row["id"] for row in rows]
    matrix = _matrix(dataset, "public-test", rows)
    samples = _samples(dataset, rows, matrix)
    choices = {
        "rules_only": ["strong" if classify_prompt(redact_pii(s.text)).difficulty == "hard" else "cheap" for s in samples],
    }
    label_path = public_output(DATA_ROOT / dataset / "classifier_v1_public-test.jsonl")
    labels = read_rows(label_path)
    decisions = {
        "fixed_cheap": matrix["cheap"], "fixed_strong": matrix["strong"],
        "oracle": {i: _oracle(matrix["cheap"][i], matrix["strong"][i]) for i in ids},
        "classifier_v1": {},
    }
    fit_info = {}
    for strategy, training in (
        ("router_v2_in_domain", dev), ("router_v2_transfer", transfer), ("router_v2_combined", dev + transfer),
    ):
        # Không nhân bản nhánh trong bộ khi chưa có dữ liệu chuyển giao.
        choices[strategy], fit_info[strategy] = _fit_route(training if strategy != "router_v2_combined" or transfer else [], samples)
    random_reference = choices["router_v2_in_domain"] if fit_info["router_v2_in_domain"] else choices["rules_only"]
    p_strong = random_reference.count("strong") / len(ids)
    rng = random.Random(SEED)
    choices["random"] = ["strong" if rng.random() < p_strong else "cheap" for _ in ids]
    for i in ids:
        entry = labels.get(i, {})
        tier, cost = entry.get("tier"), entry.get("cost_usd")
        if tier not in ARMS:
            decisions["classifier_v1"][i] = Outcome(entry.get("status", "not_run"), uses_classifier=True)
        else:
            decisions["classifier_v1"][i] = replace(
                matrix[tier][i], uses_classifier=True, classifier_cost=Decimal(cost) if cost is not None else None,
            )
    for key, tiers in choices.items():
        decisions[key] = {i: matrix[tier][i] if tier in ARMS else Outcome("not_run") for i, tier in zip(ids, tiers, strict=True)}
    metrics = {key: summarize(arms, ids) for key, arms in decisions.items()}
    for row in metrics.values():
        row["g_core"] = _g_core(row, metrics["fixed_strong"], len(ids))
    return {"dataset": dataset, "public_test_cases": len(ids), "random_strong_probability": p_strong,
            "fit": fit_info, "strategies": metrics}


def report() -> None:
    available = [name for name in OUTPUT_CAPS if (DATA_ROOT / name / "manifest.json").is_file()]
    if not available:
        raise ValueError("Chưa chuẩn bị bộ dữ liệu công khai")
    training = {}
    for name in available:
        dev = _rows(name, "dev")
        training[name] = _samples(name, dev, _matrix(name, "dev", dev))
    reports = [
        build_report(name, training[name], [sample for key in available if key != name for sample in training[key]])
        for name in available
    ]
    root = public_output(DATA_ROOT)
    write_json(root / "router-report.json", {"seed": SEED, "datasets": reports})
    lines = [
        "# Đối chiếu định tuyến trên các bộ công khai", "",
        "| Bộ | Chiến lược | Đúng / chấm được | Tổng phí USD | Cổng G-Core |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in reports:
        for key, label in TITLES.items():
            row = item["strategies"][key]
            gate = {True: "PASS", False: "FAIL", None: "Thiếu số đo"}[row["g_core"]]
            cost = row["total_cost_usd"] or "—"
            lines.append(f"| {item['dataset']} | {label} | {row['correct']}/{row['scored_cases']} | {cost} | {gate} |")
    (root / "ROUTER_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("collect")
    runner.add_argument("dataset", choices=OUTPUT_CAPS)
    runner.add_argument("--split", choices=("dev", "public-test"), required=True)
    runner.add_argument("--gateway", required=True)
    runner.add_argument("--cheap-model", required=True)
    runner.add_argument("--strong-model", required=True)
    runner.add_argument("--configured-output-cap", type=int, required=True)
    runner.add_argument("--budget", type=_positive_decimal, required=True)
    runner.add_argument("--max-cost-per-request", type=_positive_decimal, required=True)
    runner.add_argument("--interval-seconds", type=float, default=6.5)
    runner.add_argument("--humaneval-source", type=Path)
    runner.add_argument("--sandbox-image", default=HUMANEVAL_IMAGE)
    classifier = commands.add_parser("collect-classifier")
    classifier.add_argument("dataset", choices=OUTPUT_CAPS)
    classifier.add_argument("--gateway", required=True)
    classifier.add_argument("--app-id", required=True)
    classifier.add_argument("--cheap-model", required=True)
    classifier.add_argument("--strong-model", required=True)
    classifier.add_argument("--budget", type=_positive_decimal, required=True)
    classifier.add_argument("--max-cost-per-request", type=_positive_decimal, required=True)
    classifier.add_argument("--interval-seconds", type=float, default=6.5)
    commands.add_parser("report")
    args = parser.parse_args(argv)
    if args.command == "report":
        report()
        return
    if not math.isfinite(args.interval_seconds) or args.interval_seconds < 0:
        parser.error("--interval-seconds phải là số hữu hạn không âm")
    action = collect if args.command == "collect" else collect_classifier
    action(args)


if __name__ == "__main__":
    main()

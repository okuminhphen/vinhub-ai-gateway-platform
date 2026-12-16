"""So sánh classifier theo chất lượng chọn tuyến trên 48 ca xác nhận và ma trận model cố định đã bàn giao.

Hai bước tách riêng để tiết kiệm API:
  label    gọi classifier live qua F01 (egress theo app, che PII, trần ngân sách), lưu nhãn/usage/latency.
  compute  không gọi API; ghép nhãn với ma trận trả lời, đối chứng và khoảng tin cậy theo cặp.
Lượt dừng giữa chừng vẫn compute được: ca thiếu nhãn là `not_run`, không bị đẩy sang model mạnh.
"""
import argparse
import asyncio
import hashlib
import json
from decimal import Decimal
from pathlib import Path

import httpx
from openai import AsyncOpenAI, omit

from eval.guarded import EGRESS_ENV, BudgetedClassifier, BudgetLedger, egress_apps, open_ledger, usage_cost
from eval.outcomes import Outcome, append_row, build_report, label_state, percentile, read_rows
from eval.routing_suite import ROOT, read_jsonl
from eval.run_classifier_eval import CLASSIFIER_TIMEOUT_MS, CONFIDENCE_THRESHOLD, MODELS, LocalCompletion
from src.core.config import get_settings
from src.gateway.prompt_classifier import OpenAIPromptClassifier, load_classifier_prompt
from src.gateway.prompt_routing import PromptRouter, classify_prompt
from src.models.evaluation import content_hash
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot

EVIDENCE = Path("eval/handoff/evidence")
PILOT = Path("eval/datasets/routing_pilot")
CHEAP, STRONG, FIXED_CHEAP = "oss120_fixed", "mini54_quality_fixed", "oss20_fixed"
ARMS = (FIXED_CHEAP, CHEAP, STRONG)
LABEL_MODELS = {"nano54": "gpt-5.4-nano-2026-03-17", "nano": "gpt-5-nano-2025-08-07",
                "qwen": "qwen/qwen3.8-27b", "gemini": "gemini-3.5-flash-lite"}
BASELINE = "nano54"
# Mỗi miền là một app: quyền egress được cấp theo app, không theo lượt chạy.
DOMAIN_APPS = {domain: app["id"] for domain, app in
               json.loads((PILOT / "apps.json").read_text(encoding="utf-8"))["apps"].items()}


def load_cases() -> list[dict]:
    cohort = json.loads((EVIDENCE / "pilot-cohort-48.json").read_text(encoding="utf-8"))
    wanted = {item["case_id"]: (domain, item["input_hash"]) for domain, rows in cohort["domains"].items() for item in rows}
    prompts = {}
    for path in PILOT.glob("*/dev.jsonl"):
        for row in read_jsonl(path):
            prompts[row["case_id"]] = row["prompt"]
    for row in read_jsonl(ROOT / "answers.jsonl"):
        prompts[f"attached_{row['id']}"] = row["prompt"]
    missing = [case_id for case_id in wanted if case_id not in prompts]
    if missing:
        raise SystemExit(f"Không tìm thấy prompt cho: {missing[:5]}")
    return [{"case_id": case_id, "prompt": prompts[case_id], "domain": domain, "app_id": DOMAIN_APPS[domain],
             "input_hash": digest,
             "hash_match": content_hash([{"role": "user", "content": prompts[case_id]}]) == digest}
            for case_id, (domain, digest) in wanted.items()]


def classifier_client(name: str, http_client: httpx.AsyncClient | None = None):
    profile = MODELS[LABEL_MODELS[name]]
    key = getattr(get_settings(), f"{profile.provider}_api_key").strip()
    if not key:
        raise SystemExit(f"Thiếu {profile.provider.upper()}_API_KEY")
    return AsyncOpenAI(
        api_key=key, base_url=profile.base_url, timeout=CLASSIFIER_TIMEOUT_MS / 1000, max_retries=0,
        http_client=http_client or httpx.AsyncClient(trust_env=False, follow_redirects=False),
        default_headers={"OpenAI-Organization": omit, "OpenAI-Project": omit},
    )


async def label(
    name: str, out: Path, ledger: BudgetLedger, pause: float, cases: list[dict], *,
    retry_errors: bool = False, client: AsyncOpenAI | None = None, retry_wait: float = 20,
) -> str:
    """Gán nhãn các ca còn thiếu. Trả `completed`, `budget_stopped` hoặc `provider_stopped`."""
    profile = MODELS[LABEL_MODELS[name]]
    price = (profile.input_price, profile.output_price)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"labels_{name}.jsonl"
    done = {case_id for case_id, row in read_rows(path).items()
            if label_state(row) == "label" or (label_state(row) == "failed" and not retry_errors)}
    allowed = egress_apps()
    pending = [case for case in cases if case["case_id"] not in done]
    if pending and not any(case["app_id"] in allowed for case in pending):
        apps = sorted({case["app_id"] for case in pending})
        print(f"Không app nào được phép egress. Thêm {apps} vào {EGRESS_ENV} khi đã được cấp quyền.", flush=True)
    owned = client is None
    client = client or classifier_client(name)
    try:
        inner = OpenAIPromptClassifier(client, LABEL_MODELS[name], reasoning_effort=profile.reasoning_effort,
                                       max_output_tokens=profile.max_output_tokens, prompt_version="v1")
        consecutive_429 = 0
        for case in pending:
            app_id = case["app_id"]
            classifier = BudgetedClassifier(inner, ledger, price, case_id=case["case_id"], app_id=app_id)
            local = ModelCandidate("local", "local", False, 1000, 0)
            policy = PolicySnapshot("classifier_fixture_v1", app_id, (local,),
                                    {level: ("local",) for level in ("easy", "medium", "hard")}, "hard", 5000, 0,
                                    allow_external_egress=app_id in allowed, use_rubric_on_classifier_failure=False)
            router = PromptRouter(providers={"local": LocalCompletion()}, policies={app_id: policy},
                                  classifier=classifier, confidence_threshold=CONFIDENCE_THRESHOLD,
                                  classifier_timeout_ms=CLASSIFIER_TIMEOUT_MS)
            caller = CallerContext("synthetic_eval", "ai_engineer", frozenset({app_id}))
            trace = None
            for attempt in range(2):  # một lần thử lại có giới hạn sau 429, giữ tiền riêng
                sent_before = classifier.calls
                result = await router.route_prompt(caller, app_id, case["prompt"])
                if ledger.exhausted and classifier.calls == sent_before:
                    break  # lượt này bị chặn trước khi gửi; giữ kết quả lượt trước nếu có
                trace = router.traces.get(result.request_id)
                if ledger.exhausted or classifier.error != 429 or attempt:
                    break
                await asyncio.sleep(retry_wait)
            if trace is None:
                print(f"{name}: dừng ở trần chi phí trước ca {case['case_id']}", flush=True)
                return "budget_stopped"
            prediction = classifier.result
            usage = prediction.usage if prediction else None
            status = trace.classifier_status if app_id in allowed else "egress_denied"
            row = {"case_id": case["case_id"], "app_id": app_id,
                   "task": prediction.task_type if prediction else None,
                   "difficulty": prediction.difficulty if prediction else None,
                   "confidence": prediction.confidence if prediction else None,
                   "status": status, "error": classifier.error,
                   "latency_ms": round(trace.classifier_ended_ms - trace.classifier_started_ms)
                   if classifier.calls and trace.classifier_ended_ms is not None else None,
                   "cost_usd": str(usage_cost(usage, price)) if usage else None,
                   "calls": classifier.calls}
            append_row(path, row)
            if ledger.exhausted:
                print(f"{name}: dừng ở trần chi phí sau ca {case['case_id']}", flush=True)
                return "budget_stopped"
            consecutive_429 = consecutive_429 + 1 if classifier.error == 429 else 0
            if classifier.error in (401, 403, 404) or consecutive_429 >= 8:
                print(f"{name}: dừng sớm vì lỗi {classifier.error}, các ca còn lại chưa chạy", flush=True)
                return "provider_stopped"
            if classifier.calls:
                await asyncio.sleep(pause)
    finally:
        if owned:
            await client.close()
    print(f"{name}: xong", flush=True)
    return "completed"


def route_label(row: dict | None, cheap: str, strong: str) -> tuple[str | None, str]:
    """Policy pilot: nhãn easy/medium đủ confidence đi model rẻ; còn lại, kể cả classifier lỗi, đi model mạnh."""
    state = label_state(row)
    if state in ("not_run", "egress_denied"):
        return None, state
    confident = row["status"] == "success" and row["difficulty"] in ("easy", "medium")
    return (cheap if confident else strong), state


def label_cost(row: dict) -> Decimal | None:
    # Dữ liệu cũ ghi "0" cho lượt không có usage: đó là chưa biết chi phí, không phải miễn phí.
    if row.get("cost_usd") is None or (row.get("task") is None and Decimal(row["cost_usd"]) == 0):
        return None
    return Decimal(row["cost_usd"])


def classifier_strategy(
    labels: dict[str, dict], arms: dict[str, dict[str, Outcome]], ids: list[str], cheap: str, strong: str,
) -> dict[str, Outcome]:
    outcomes = {}
    for case_id in ids:
        row = labels.get(case_id)
        arm, state = route_label(row, cheap, strong)
        if arm is None:
            outcomes[case_id] = Outcome(state, uses_classifier=True)
            continue
        answer = arms[arm][case_id]
        latency = (answer.latency_ms + row["latency_ms"]
                   if answer.latency_ms is not None and row.get("latency_ms") is not None else None)
        outcomes[case_id] = Outcome(answer.status, arm, answer.generator_cost, label_cost(row), latency,
                                    uses_classifier=True, classifier_fallback=state == "failed")
    return outcomes


def label_summary(labels: dict[str, dict], ids: list[str], expected: dict[str, str]) -> dict:
    rows = [labels.get(case_id) for case_id in ids]
    present = [row for row in rows if row is not None]
    valid = [row for row in present if label_state(row) == "label"]
    latencies = [row["latency_ms"] for row in present if row.get("latency_ms") is not None]
    errors = [str(row["error"]) for row in present if row.get("error") is not None]
    return {
        "cases": len(ids), "labelled_cases": len(present), "not_run": len(ids) - len(present),
        "valid_labels": len(valid), "confident_labels": sum(row["status"] == "success" for row in valid),
        "failed": sum(label_state(row) == "failed" for row in present),
        "egress_denied": sum(label_state(row) == "egress_denied" for row in present),
        "difficulty_match": sum(row["difficulty"] == expected[row["case_id"]] for row in valid),
        "difficulty_match_cases": len(valid),
        "errors": {error: errors.count(error) for error in sorted(set(errors))},
        "p50_ms": percentile(latencies, .5), "p95_ms": percentile(latencies, .95), "latency_cases": len(latencies),
    }


def matrix_arms(matrix: dict, ids: list[str]) -> dict[str, dict[str, Outcome]]:
    cells = {(row["case_id"], row["arm"]): row for row in matrix["results"]}
    arms: dict[str, dict[str, Outcome]] = {}
    for arm in ARMS:
        arms[arm] = {}
        for case_id in ids:
            cell = cells.get((case_id, arm))
            if cell is None:
                arms[arm][case_id] = Outcome("not_run")
                continue
            if cell["outcome"] != "success":
                status = "provider_error"
            elif cell["answer_pass"] is None:
                status = "unscored"
            else:
                status = "correct" if cell["answer_pass"] else "wrong"
            arms[arm][case_id] = Outcome(status, arm, Decimal(cell["usd"]) if cell["usd"] else None,
                                         latency_ms=cell["latency_ms"])
    return arms


def compute(out: Path) -> dict:
    matrix = json.loads((EVIDENCE / "pilot-fixed-matrix-48.json").read_text(encoding="utf-8"))
    cases = load_cases()
    ids = [case["case_id"] for case in cases]
    expected = {row["case_id"]: row["expected_difficulty"] for row in matrix["results"]}
    arms = matrix_arms(matrix, ids)
    strategies = {"fixed_cheap(oss20)": arms[FIXED_CHEAP], "policy_cheap(oss120)": arms[CHEAP],
                  "fixed_strong(mini54)": arms[STRONG]}
    rules = {case["case_id"]: CHEAP if classify_prompt(case["prompt"]).difficulty in ("easy", "medium") else STRONG
             for case in cases}
    strategies["rules_only"] = {case_id: arms[rules[case_id]][case_id] for case_id in ids}
    # Baseline luôn có mặt: thiếu cả file thì mọi ca là not_run thay vì biến mất khỏi report.
    labels = {name: read_rows(out / f"labels_{name}.jsonl") for name in LABEL_MODELS
              if name == BASELINE or (out / f"labels_{name}.jsonl").exists()}
    for name, rows in labels.items():
        strategies[f"classifier_{name}"] = classifier_strategy(rows, arms, ids, CHEAP, STRONG)
    report = build_report(
        strategies, ids, bases=(f"classifier_{BASELINE}", "fixed_strong(mini54)"),
        groups={"expected_medium": [i for i in ids if expected[i] == "medium"],
                **{domain: [c["case_id"] for c in cases if c["domain"] == domain] for domain in DOMAIN_APPS}},
        cheap=arms[CHEAP], strong=arms[STRONG],
    )
    report["source"] = {"kind": "recomputed_from_stored_answer_matrix", "matrix_run": matrix["source_run"]}
    report["hash_match"] = sum(case["hash_match"] for case in cases)
    report["labels"] = {name: label_summary(rows, ids, expected) for name, rows in labels.items()}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def write_manifest(out: Path, ledger: BudgetLedger) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").write_text(json.dumps({
        "cohort_cases": 48, "classifier_prompt": "v1",
        "classifier_prompt_sha256": hashlib.sha256(load_classifier_prompt("v1").encode()).hexdigest(),
        "confidence_threshold": CONFIDENCE_THRESHOLD, "timeout_ms": CLASSIFIER_TIMEOUT_MS,
        "models": LABEL_MODELS, "budget_usd": str(ledger.limit), "egress_apps": sorted(egress_apps()),
        "matrix": json.loads((EVIDENCE / "pilot-fixed-matrix-48.json").read_text(encoding="utf-8"))["source_run"],
    }, indent=2) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    lab = sub.add_parser("label")
    lab.add_argument("--model", choices=tuple(LABEL_MODELS), required=True)
    lab.add_argument("--budget-usd", type=Decimal, required=True, help="Trần cho mọi lượt gọi dùng chung output-dir")
    lab.add_argument("--pause", type=float, default=2.2)
    lab.add_argument("--retry-errors", action="store_true")
    for command in (lab, sub.add_parser("compute")):
        command.add_argument("--output-dir", type=Path, default=Path("eval/results/f05-route-quality"))
    args = parser.parse_args(argv)
    if args.cmd == "label":
        ledger = open_ledger(args.output_dir, args.budget_usd)
        write_manifest(args.output_dir, ledger)
        status = asyncio.run(label(args.model, args.output_dir, ledger, args.pause, load_cases(),
                                   retry_errors=args.retry_errors))
        print(json.dumps({key: str(value) for key, value in ledger.totals().items()}))
        return 0 if status == "completed" else 1
    print(json.dumps(compute(args.output_dir), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""End-to-end trên held-out: classifier -> model được chọn -> câu trả lời đã chấm.

Các bước (mỗi bước tách riêng để kiểm soát chi phí):
  calibrate  gọi 3 model trả lời trên 10 ca cohort đã có trong ma trận, so điểm và chi phí để kiểm tra cài đặt gọi.
  answers    sinh câu trả lời một lần cho mỗi cặp case/model trên held-out, chấm bằng chương trình.
  label      gán nhãn classifier cho held-out (dùng lại run_route_quality.label).
  compute    ghép nhãn với ma trận, đối chứng, khoảng tin cậy theo cặp. Không gọi API, chạy được khi thiếu dòng.
Mọi lượt gọi đi qua `PromptRouter` và `LiteLLMProvider`: egress theo app, che PII ở mỗi lượt, trần ngân sách.
Held-out gồm ca text của routing_pilot/*/test.jsonl và ca có đáp án tham chiếu trong split heldout của bộ người dùng gửi.
Ca rubric và ca tool không thuộc vòng này. Không lưu nội dung câu trả lời, chỉ hash, điểm, usage và latency.
"""
import argparse
import asyncio
import hashlib
import json
import uuid
from decimal import Decimal
from pathlib import Path

from eval.guarded import BudgetedProvider, BudgetLedger, egress_apps, open_ledger
from eval.outcomes import Outcome, append_row, build_report, read_rows
from eval.pilot_data import score_answer
from eval.routing_suite import ROOT as SUPP
from eval.routing_suite import read_jsonl, score_reference
from eval.run_route_quality import (
    BASELINE,
    DOMAIN_APPS,
    EVIDENCE,
    LABEL_MODELS,
    PILOT,
    classifier_strategy,
    label,
    label_summary,
)
from src.core.config import get_settings
from src.gateway.adapters.litellm_provider import LiteLLMProvider, ModelBinding
from src.gateway.prompt_routing import PromptRouter, classify_prompt
from src.models.f02 import ChatMessage
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot

OUT = Path("eval/results/f05-heldout-e2e")
CHEAP, STRONG, FIXED_CHEAP = "oss120", "mini54", "oss20"
GENERATORS = {
    "oss20": ("openai/gpt-oss-20b", "groq", "low"),
    "oss120": ("openai/gpt-oss-120b", "groq", "low"),
    "mini54": ("gpt-5.4-mini", "openai", "low"),
}
MATRIX_ARM = {"oss20": "oss20_fixed", "oss120": "oss120_fixed", "mini54": "mini54_quality_fixed"}
MAX_OUTPUT = 1024
MAX_INPUT = 8192
TIMEOUT_MS = 60_000
CLASSIFIERS = ("nano54", "qwen")
# Giá niêm yết USD/triệu token. oss: bảng giá Groq. mini54 là ước tính, được kiểm bằng calibrate.
PRICES = {"oss20": (Decimal("0.075"), Decimal("0.30")), "oss120": (Decimal("0.15"), Decimal("0.60")),
          "mini54": (Decimal("0.75"), Decimal("4.50"))}


def pool() -> dict[str, dict]:
    """Mọi ca text có thể chấm tự động, khóa theo case_id."""
    cases = {}
    for path in PILOT.glob("*/*.jsonl"):
        split = path.stem
        for row in read_jsonl(path):
            if not row["calls"]:
                cases[row["case_id"]] = {"case_id": row["case_id"], "prompt": row["prompt"], "difficulty": row["difficulty"],
                                         "domain": path.parent.name, "split": split, "scorer": ("json", row["answer"])}
    for row in read_jsonl(SUPP / "answers.jsonl"):
        if row["grading"] == "reference" and row["app"] in ("it_helpdesk", "customer_support"):
            cases[f"attached_{row['id']}"] = {
                "case_id": f"attached_{row['id']}", "prompt": row["prompt"], "difficulty": row["difficulty_guess"],
                "domain": "it-helpdesk" if row["app"] == "it_helpdesk" else "cskh",
                "split": "heldout" if row["split"] == "heldout" else "dev", "scorer": ("reference", row["reference_answer"])}
    for case in cases.values():
        case["app_id"] = DOMAIN_APPS[case["domain"]]
    return cases


def heldout_cases() -> list[dict]:
    cases = pool()
    dev = {c["prompt"] for c in cases.values() if c["split"] == "dev"}
    held = [c for c in cases.values() if c["split"] in ("test", "heldout")]
    overlap = [c["case_id"] for c in held if c["prompt"] in dev]
    if overlap:
        raise SystemExit(f"Held-out trùng prompt với dev: {overlap[:5]}")
    return sorted(held, key=lambda c: c["case_id"])


def score(case: dict, response: str | None) -> bool:
    if response is None:
        return False
    kind, answer = case["scorer"]
    return score_answer(response, answer) if kind == "json" else score_reference(response, answer)


def live_provider(arm: str) -> LiteLLMProvider:
    model, vendor, effort = GENERATORS[arm]
    key = getattr(get_settings(), f"{vendor}_api_key").strip()
    if not key:
        raise SystemExit(f"Thiếu {vendor.upper()}_API_KEY")
    return LiteLLMProvider({arm: ModelBinding(vendor, model, key, MAX_OUTPUT, TIMEOUT_MS / 1000, MAX_INPUT,
                                              reasoning_effort=effort)})


async def generate(
    arm: str, cases: list[dict], path: Path, ledger: BudgetLedger, pause: float, *,
    provider=None, retry_errors: bool = False, retry_wait: float = 20,
) -> str:
    """Sinh và chấm các ca còn thiếu. Trả `completed`, `budget_stopped` hoặc `provider_stopped`."""
    done = {case_id for case_id, row in read_rows(path).items()
            if row["outcome"] == "success" or (row["outcome"] != "egress_denied" and not retry_errors)}
    provider = provider or live_provider(arm)
    allowed = egress_apps()
    path.parent.mkdir(parents=True, exist_ok=True)
    consecutive = 0
    for case in cases:
        if case["case_id"] in done:
            continue
        app_id = case["app_id"]
        budgeted = BudgetedProvider(provider, ledger, lambda _model: (PRICES[arm], MAX_OUTPUT),
                                    case_id=case["case_id"], app_id=app_id)
        candidate = ModelCandidate(arm, "eval", True, TIMEOUT_MS, 0)
        # Deadline của request rộng hơn timeout một lượt, nếu không router bỏ qua model vì thiếu thời gian.
        policy = PolicySnapshot(f"eval_fixed_{arm}", app_id, (candidate,),
                                {level: (arm,) for level in ("easy", "medium", "hard")}, "hard", TIMEOUT_MS + 5000, 0,
                                allow_external_egress=app_id in allowed)
        router = PromptRouter(providers={"eval": budgeted}, policies={app_id: policy})
        caller = CallerContext("synthetic_eval", "ai_engineer", frozenset({app_id}))
        waited = 0.0
        result = trace = error_code = None
        for attempt in range(2):  # một lần thử lại sau 429; mỗi lượt giữ tiền và che PII riêng
            sent_before = budgeted.dispatched
            latest = await router.route_prompt(
                caller, app_id, case["prompt"], messages=(ChatMessage(role="user", content=case["prompt"]),),
                model_id=arm, request_id=f"eval_{uuid.uuid4().hex}",
            )
            if ledger.exhausted and budgeted.dispatched == sent_before:
                break  # lượt này bị chặn trước khi gửi; giữ kết quả lượt trước nếu có
            result, trace, error_code = latest, router.traces.get(latest.request_id), budgeted.last_error
            if ledger.exhausted or error_code != 429 or attempt:
                break
            waited += retry_wait
            await asyncio.sleep(retry_wait)
        if result is None:
            print(f"{arm}: dừng ở trần chi phí trước ca {case['case_id']}", flush=True)
            return "budget_stopped"
        attempts = budgeted.dispatched
        sent = trace.attempts[-1] if trace.attempts else None
        usage = sent.usage if sent else None
        if app_id not in allowed or any(item.reason == "egress_denied" for item in trace.skipped):
            outcome, error = "egress_denied", None
        elif result.status == "success":
            outcome, error = "success", None
        else:
            outcome, error = "provider_error", error_code or result.error_code
        row = {"case_id": case["case_id"], "app_id": app_id, "arm": arm, "request_id": result.request_id,
               "outcome": outcome, "error": error,
               "response_sha256": hashlib.sha256(result.answer.encode()).hexdigest() if outcome == "success" else None,
               "answer_pass": score(case, result.answer) if outcome == "success" else None,
               # latency của lượt cuối, không gồm thời gian chờ retry.
               "latency_ms": round(sent.ended_ms - sent.started_ms) if sent else None,
               "retry_wait_ms": round(waited * 1000), "calls": attempts,
               "prompt_tokens": usage.prompt_tokens if usage else None,
               "completion_tokens": usage.completion_tokens if usage else None}
        append_row(path, row)
        if ledger.exhausted:
            print(f"{arm}: dừng ở trần chi phí sau ca {case['case_id']}", flush=True)
            return "budget_stopped"
        consecutive = consecutive + 1 if error == 429 else 0
        if error in (401, 403, 404) or consecutive >= 8:
            print(f"{arm}: dừng sớm vì lỗi {error}, các ca còn lại chưa chạy", flush=True)
            return "provider_stopped"
        if attempts:
            await asyncio.sleep(pause)
    print(f"{arm}: xong", flush=True)
    return "completed"


def answer_cost(arm: str, row: dict) -> Decimal | None:
    tokens = row.get("prompt_tokens"), row.get("completion_tokens")
    # Dữ liệu cũ ghi 0 token cho lượt lỗi: đó là thiếu usage.
    if None in tokens or (row["outcome"] != "success" and not any(tokens)):
        return None
    return (tokens[0] * PRICES[arm][0] + tokens[1] * PRICES[arm][1]) / 1_000_000


def answer_arms(out: Path, ids: list[str]) -> dict[str, dict[str, Outcome]]:
    arms: dict[str, dict[str, Outcome]] = {}
    for arm in GENERATORS:
        rows = read_rows(out / f"answers_{arm}.jsonl")
        arms[arm] = {}
        for case_id in ids:
            row = rows.get(case_id)
            if row is None:
                arms[arm][case_id] = Outcome("not_run")
                continue
            if row["outcome"] == "egress_denied":
                status = "egress_denied"
            elif row["outcome"] != "success":
                status = "provider_error"
            else:
                status = "correct" if row["answer_pass"] else "wrong"
            arms[arm][case_id] = Outcome(status, arm, answer_cost(arm, row), latency_ms=row.get("latency_ms"))
    return arms


async def calibrate(out: Path, ledger: BudgetLedger) -> None:
    matrix = json.loads((EVIDENCE / "pilot-fixed-matrix-48.json").read_text(encoding="utf-8"))
    cell = {(r["case_id"], r["arm"]): r for r in matrix["results"]}
    allcases = pool()
    ids = [i for i in sorted(allcases) if (i, MATRIX_ARM[CHEAP]) in cell][:10]
    report = {}
    for arm in GENERATORS:
        path = out / f"calibration_{arm}.jsonl"
        await generate(arm, [allcases[i] for i in ids], path, ledger, 1.0)
        rows = read_rows(path)
        measured = [(i, answer_cost(arm, row), row) for i, row in rows.items()]
        priced = [(i, cost) for i, cost, _ in measured if cost is not None and cell[(i, MATRIX_ARM[arm])]["usd"]]
        mine = sum((cost for _, cost in priced), Decimal(0))
        theirs = sum((Decimal(cell[(i, MATRIX_ARM[arm])]["usd"]) for i, _ in priced), Decimal(0))
        answered = [(i, row) for i, _, row in measured if row["outcome"] == "success"]
        report[arm] = {
            "cases": len(ids), "answered_cases": len(answered), "priced_cases": len(priced),
            "pass_agreement_with_matrix": sum(
                bool(row["answer_pass"]) == bool(cell[(i, MATRIX_ARM[arm])]["answer_pass"]) for i, row in answered),
            "my_cost_usd": str(mine), "matrix_cost_usd": str(theirs),
            "cost_ratio_mine_over_matrix": round(float(mine / theirs), 3) if theirs else None}
    (out / "calibration.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


def compute(out: Path = OUT) -> dict:
    cases = heldout_cases()
    ids = [c["case_id"] for c in cases]
    by_id = {c["case_id"]: c for c in cases}
    arms = answer_arms(out, ids)
    strategies = {"fixed_cheap(oss20)": arms[FIXED_CHEAP], "policy_cheap(oss120)": arms[CHEAP],
                  "fixed_strong(mini54)": arms[STRONG]}
    rules = {i: CHEAP if classify_prompt(by_id[i]["prompt"]).difficulty in ("easy", "medium") else STRONG for i in ids}
    strategies["rules_only"] = {i: arms[rules[i]][i] for i in ids}
    labels = {name: read_rows(out / f"labels_{name}.jsonl") for name in CLASSIFIERS}
    for name, rows in labels.items():
        strategies[f"classifier_{name}"] = classifier_strategy(rows, arms, ids, CHEAP, STRONG)
    expected = {i: by_id[i]["difficulty"] for i in ids}
    report = build_report(
        strategies, ids, bases=("fixed_strong(mini54)", f"classifier_{BASELINE}"),
        groups={"expected_medium": [i for i in ids if expected[i] == "medium"],
                **{domain: [i for i in ids if by_id[i]["domain"] == domain] for domain in DOMAIN_APPS}},
        cheap=arms[CHEAP], strong=arms[STRONG],
    )
    report["source"] = {"kind": "recomputed_from_stored_rows", "directory": out.as_posix()}
    report["labels"] = {name: label_summary(rows, ids, expected) for name, rows in labels.items()}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def write_manifest(out: Path, cases: list[dict], ledger: BudgetLedger) -> None:
    manifest = {"cases": len(cases), "case_ids_sha256": hashlib.sha256("\n".join(c["case_id"] for c in cases).encode()).hexdigest(),
                "sources": {"pilot_test_text": sum(c["split"] == "test" for c in cases),
                            "supplement_heldout_reference": sum(c["split"] == "heldout" for c in cases)},
                "generators": {k: v[0] for k, v in GENERATORS.items()}, "max_output_tokens": MAX_OUTPUT,
                "classifiers": {k: LABEL_MODELS[k] for k in CLASSIFIERS}, "classifier_prompt": "v1",
                "budget_usd": str(ledger.limit), "egress_apps": sorted(egress_apps()),
                "execution": "PromptRouter + LiteLLMProvider", "excluded": "ca rubric (chưa có người duyệt) và ca tool"}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    cal = sub.add_parser("calibrate")
    ans = sub.add_parser("answers")
    ans.add_argument("--arm", choices=tuple(GENERATORS), required=True)
    lab = sub.add_parser("label")
    lab.add_argument("--model", choices=CLASSIFIERS, required=True)
    for command in (cal, ans, lab):
        command.add_argument("--budget-usd", type=Decimal, required=True, help="Trần cho mọi lượt gọi dùng chung output-dir")
    for command in (ans, lab):
        command.add_argument("--retry-errors", action="store_true")
    for command in (cal, ans, lab, sub.add_parser("compute")):
        command.add_argument("--output-dir", type=Path, default=OUT)
    args = parser.parse_args(argv)
    out = args.output_dir
    if args.cmd == "compute":
        print(json.dumps(compute(out), indent=2, ensure_ascii=False))
        return 0
    ledger = open_ledger(out, args.budget_usd)
    cases = heldout_cases()
    out.mkdir(parents=True, exist_ok=True)
    status = "completed"
    if args.cmd == "calibrate":
        asyncio.run(calibrate(out, ledger))
    else:
        write_manifest(out, cases, ledger)
        if args.cmd == "answers":
            status = asyncio.run(generate(args.arm, cases, out / f"answers_{args.arm}.jsonl", ledger, 1.0,
                                          retry_errors=args.retry_errors))
        else:
            status = asyncio.run(label(args.model, out, ledger, 2.2, cases, retry_errors=args.retry_errors))
    print(json.dumps({key: str(value) for key, value in ledger.totals().items()}))
    return 0 if status == "completed" and not ledger.exhausted else 1


if __name__ == "__main__":
    raise SystemExit(main())

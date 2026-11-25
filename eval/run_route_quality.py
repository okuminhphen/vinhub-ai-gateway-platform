"""So sánh classifier theo chất lượng chọn tuyến trên 48 ca xác nhận và ma trận model cố định đã bàn giao.

Hai bước tách riêng để tiết kiệm API:
  label   gọi classifier live cho 48 ca, lưu nhãn/usage/latency (resume được, có trần chi phí).
  compute không gọi API; ghép nhãn với ma trận trả lời, đối chứng và khoảng tin cậy theo cặp.
"""
import argparse
import asyncio
import hashlib
import json
import math
import os
import random
import time
from decimal import Decimal
from pathlib import Path

import httpx
from openai import AsyncOpenAI, omit

from eval.routing_suite import ROOT, read_jsonl
from eval.run_classifier_eval import (
    APP_ID,
    CLASSIFIER_TIMEOUT_MS,
    CONFIDENCE_THRESHOLD,
    MODELS,
    ClassifierCapture,
    LocalCompletion,
)
from src.config import get_settings
from src.models.evaluation import content_hash
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot
from src.services.evaluation_live import parse_external_egress_apps
from src.services.prompt_classifier import load_classifier_prompt
from src.services.prompt_routing import PromptRouter, classify_prompt

EVIDENCE = Path("eval/handoff/evidence")
PILOT = Path("eval/datasets/routing_pilot")
CHEAP, STRONG, FIXED_CHEAP = "oss120_fixed", "mini54_quality_fixed", "oss20_fixed"
ARMS = (FIXED_CHEAP, CHEAP, STRONG)
LABEL_MODELS = {"nano54": "gpt-5.4-nano-2026-03-17", "nano": "gpt-5-nano-2025-08-07", "qwen": "qwen/qwen3.8-27b", "gemini": "gemini-3.5-flash-lite"}


def load_cases() -> list[dict]:
    cohort = json.loads((EVIDENCE / "pilot-cohort-48.json").read_text(encoding="utf-8"))
    wanted = [item["case_id"] for rows in cohort["domains"].values() for item in rows]
    hashes = {item["case_id"]: item["input_hash"] for rows in cohort["domains"].values() for item in rows}
    prompts = {}
    for path in PILOT.glob("*/dev.jsonl"):
        for row in read_jsonl(path):
            prompts[row["case_id"]] = row["prompt"]
    for row in read_jsonl(ROOT / "answers.jsonl"):
        prompts[f"attached_{row['id']}"] = row["prompt"]
    missing = [case_id for case_id in wanted if case_id not in prompts]
    if missing:
        raise SystemExit(f"Không tìm thấy prompt cho: {missing[:5]}")
    return [{"case_id": c, "prompt": prompts[c], "input_hash": hashes[c],
             "hash_match": content_hash([{"role": "user", "content": prompts[c]}]) == hashes[c]} for c in wanted]


def spent(path: Path) -> Decimal:
    total = Decimal(0)
    for file in path.glob("labels_*.jsonl"):
        for line in file.read_text(encoding="utf-8").splitlines():
            total += Decimal(json.loads(line).get("cost_usd", "0"))
    return total


async def label(name: str, out: Path, budget: Decimal, pause: float, cases: list[dict] | None = None) -> None:
    if APP_ID not in parse_external_egress_apps(os.environ.get("F01_EXTERNAL_EGRESS_APP_IDS", "")):
        raise SystemExit("Cần F01_EXTERNAL_EGRESS_APP_IDS=app_qwen_classifier_fixture")
    model = LABEL_MODELS[name]
    profile = MODELS[model]
    settings = get_settings()
    key = {"openai": settings.openai_api_key, "gemini": settings.gemini_api_key,
           "groq": settings.groq_api_key}[profile.provider].strip()
    if not key:
        raise SystemExit(f"Thiếu {profile.provider.upper()}_API_KEY")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"labels_{name}.jsonl"
    done = {json.loads(line)["case_id"] for line in path.read_text(encoding="utf-8").splitlines()} if path.exists() else set()
    custom = cases is not None
    cases = [case for case in (cases if custom else load_cases()) if case["case_id"] not in done]
    prompt_sha = hashlib.sha256(load_classifier_prompt("v1").encode()).hexdigest()
    if not custom:
      (out / "manifest.json").write_text(json.dumps({
        "cohort_cases": 48, "classifier_prompt": "v1", "classifier_prompt_sha256": prompt_sha,
        "confidence_threshold": CONFIDENCE_THRESHOLD, "timeout_ms": CLASSIFIER_TIMEOUT_MS,
        "models": LABEL_MODELS, "budget_usd": str(budget),
        "matrix": json.loads((EVIDENCE / "pilot-fixed-matrix-48.json").read_text(encoding="utf-8"))["source_run"],
    }, indent=2) + "\n", encoding="utf-8")
    http_client = httpx.AsyncClient(trust_env=False, follow_redirects=False)
    async with AsyncOpenAI(api_key=key, base_url=profile.base_url, timeout=CLASSIFIER_TIMEOUT_MS / 1000, max_retries=0,
                           http_client=http_client, default_headers={"OpenAI-Organization": omit, "OpenAI-Project": omit}) as client:
        classifier = ClassifierCapture(client, model, profile, "v1")
        policy = PolicySnapshot("classifier_fixture_v1", APP_ID, (ModelCandidate("local", "local", False, 1000, 0),),
                                {d: ("local",) for d in ("easy", "medium", "hard")}, "hard", 5000, 0,
                                use_rubric_on_classifier_failure=False)
        router = PromptRouter(providers={"local": LocalCompletion()}, policies={APP_ID: policy}, classifier=classifier,
                              confidence_threshold=CONFIDENCE_THRESHOLD, classifier_timeout_ms=CLASSIFIER_TIMEOUT_MS)
        caller = CallerContext("synthetic_eval", "ai_engineer", frozenset({APP_ID}))
        consecutive_429 = 0
        for case in cases:
            if spent(out) >= budget:
                print("Dừng: chạm trần chi phí", flush=True)
                return
            for attempt in range(2):  # một lần thử lại có giới hạn sau 429
                classifier.result = classifier.error = None
                attempt_started = time.monotonic()
                result = await router.route_prompt(caller, APP_ID, case["prompt"])
                trace = router.traces.get(result.request_id)
                if classifier.error != 429 or attempt:
                    break
                await asyncio.sleep(20)
            prediction, usage = classifier.result, (classifier.result.usage if classifier.result else None)
            cost = ((usage.prompt_tokens * profile.input_price + usage.completion_tokens * profile.output_price) / 1_000_000
                    if usage else Decimal(0))
            row = {"case_id": case["case_id"], "task": prediction.task_type if prediction else None,
                   "difficulty": prediction.difficulty if prediction else None,
                   "confidence": prediction.confidence if prediction else None,
                   "status": trace.classifier_status if trace else None, "error": classifier.error,
                   "latency_ms": round(trace.classifier_ended_ms - trace.classifier_started_ms)
                   if trace and trace.classifier_ended_ms is not None and trace.classifier_started_ms is not None else None,
                   "cost_usd": str(cost)}
            with path.open("a", encoding="utf-8") as saved:
                saved.write(json.dumps(row, ensure_ascii=False) + "\n")
            consecutive_429 = consecutive_429 + 1 if classifier.error == 429 else 0
            if classifier.error in (401, 403, 404) or consecutive_429 >= 8:
                print(f"Dừng sớm: lỗi {classifier.error}, đã ghi {len(done) + 1} ca", flush=True)
                return
            await asyncio.sleep(max(0, pause - (time.monotonic() - attempt_started)))
    print(f"{name}: xong", flush=True)


def percentile(values, ratio):
    values = sorted(values)
    return values[max(0, math.ceil(len(values) * ratio) - 1)] if values else None


def bootstrap_diff(a: list[int], b: list[int], rounds: int = 10000, seed: int = 20261125) -> tuple[float, float]:
    rng = random.Random(seed)
    n = len(a)
    diffs = []
    for _ in range(rounds):
        idx = [rng.randrange(n) for _ in range(n)]
        diffs.append(sum(a[i] - b[i] for i in idx) / n)
    diffs.sort()
    return round(diffs[int(.025 * rounds)], 4), round(diffs[int(.975 * rounds)], 4)


def compute(out: Path) -> dict:
    matrix = json.loads((EVIDENCE / "pilot-fixed-matrix-48.json").read_text(encoding="utf-8"))
    cell = {(r["case_id"], r["arm"]): r for r in matrix["results"]}
    cases = load_cases()
    ids = [c["case_id"] for c in cases]
    expected = {i: cell[(i, CHEAP)]["expected_difficulty"] for i in ids}
    passes = {arm: {i: bool(cell[(i, arm)]["answer_pass"]) for i in ids} for arm in ARMS}
    unknown = [i for i in ids if any(cell[(i, a)]["outcome"] != "success" and cell[(i, a)]["answer_pass"] is None for a in ARMS)]
    strong_only = [i for i in ids if passes[STRONG][i] and not passes[CHEAP][i]]
    labels = {}
    for name in LABEL_MODELS:
        path = out / f"labels_{name}.jsonl"
        if path.exists():
            labels[name] = {json.loads(line)["case_id"]: json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()}
    prompt = {c["case_id"]: c["prompt"] for c in cases}

    def route_for(name: str, i: int) -> str:
        if name == "rules":
            difficulty = classify_prompt(prompt[i]).difficulty
            return CHEAP if difficulty in ("easy", "medium") else STRONG
        row = labels[name].get(i)
        confident = row and row["status"] == "success"
        return CHEAP if confident and row["difficulty"] in ("easy", "medium") else STRONG

    def arm_cost(arm: str, i: int) -> Decimal:
        return Decimal(cell[(i, arm)]["usd"] or "0")

    arms = {"fixed_cheap(oss20)": lambda i: FIXED_CHEAP, "policy_cheap(oss120)": lambda i: CHEAP,
            "fixed_strong(mini54)": lambda i: STRONG, "rules_only": lambda i: route_for("rules", i)}
    for name in labels:
        arms[f"classifier_{name}"] = (lambda n: lambda i: route_for(n, i))(name)
    report = {"cases": len(ids), "hash_match": sum(c["hash_match"] for c in cases), "unknown_reference_cases": unknown,
              "strong_only_cases": len(strong_only), "arms": {}, "paired_vs_baseline": {}, "coverage": {}}
    per_case = {}
    for arm_name, fn in arms.items():
        picked = {i: fn(i) for i in ids}
        ok = {i: int(passes[picked[i]][i]) for i in ids}
        per_case[arm_name] = ok
        entry = {"route_pass": sum(ok.values()), "route_pass_rate": round(sum(ok.values()) / len(ids), 4),
                 "strong_only_missed": sum(picked[i] == CHEAP for i in strong_only),
                 "generator_cost_usd": str(sum(arm_cost(picked[i], i) for i in ids)),
                 "generator_p50_ms": percentile([cell[(i, picked[i])]["latency_ms"] for i in ids if cell[(i, picked[i])]["latency_ms"] is not None], .5),
                 "generator_p95_ms": percentile([cell[(i, picked[i])]["latency_ms"] for i in ids if cell[(i, picked[i])]["latency_ms"] is not None], .95)}
        name = arm_name.removeprefix("classifier_")
        if name in labels:
            rows = [labels[name][i] for i in ids if i in labels[name]]
            valid = [r for r in rows if r["task"] is not None]
            confident = [r for r in rows if r["status"] == "success"]
            ids_valid = [r["case_id"] for r in valid]
            entry |= {"labelled_cases": len(rows), "valid_labels": len(valid), "confident_labels": len(confident),
                      "difficulty_match": sum(r["difficulty"] == expected[r["case_id"]] for r in valid),
                      "errors": {str(e): sum(1 for r in rows if r["error"] == e) for e in {r["error"] for r in rows if r["error"]}},
                      "route_pass_valid_labels_only": sum(ok[i] for i in ids_valid), "valid_label_n": len(ids_valid),
                      "classifier_cost_usd": str(sum(Decimal(r["cost_usd"]) for r in rows)),
                      "classifier_p50_ms": percentile([r["latency_ms"] for r in rows if r["latency_ms"] is not None], .5),
                      "classifier_p95_ms": percentile([r["latency_ms"] for r in rows if r["latency_ms"] is not None], .95)}
            entry["total_cost_usd"] = str(Decimal(entry["generator_cost_usd"]) + Decimal(entry["classifier_cost_usd"]))
        report["arms"][arm_name] = entry
    base = "nano54"
    nano = per_case.get(f"classifier_{base}")
    if nano:
        for arm_name, ok in per_case.items():
            if arm_name == f"classifier_{base}":
                continue
            name = arm_name.removeprefix("classifier_")
            common = ([i for i in ids if i in labels[name] and labels[name][i]["task"] is not None and
                       i in labels[base] and labels[base][i]["task"] is not None]
                      if name in labels else ids)
            a = [ok[i] for i in common]
            b = [nano[i] for i in common]
            lo, hi = bootstrap_diff(a, b) if common else (None, None)
            report["paired_vs_baseline"][arm_name] = {
                "common_cases": len(common), "candidate_only": sum(x > y for x, y in zip(a, b)),
                "nano_only": sum(y > x for x, y in zip(a, b)), "both": sum(x and y for x, y in zip(a, b)),
                "neither": sum(not x and not y for x, y in zip(a, b)),
                "diff_candidate_minus_nano": round((sum(a) - sum(b)) / len(common), 4) if common else None,
                "bootstrap95": [lo, hi]}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    lab = sub.add_parser("label")
    lab.add_argument("--model", choices=tuple(LABEL_MODELS), required=True)
    lab.add_argument("--budget-usd", type=Decimal, default=Decimal("1.00"))
    lab.add_argument("--pause", type=float, default=2.2)
    for command in (lab, sub.add_parser("compute")):
        command.add_argument("--output-dir", type=Path, default=Path("eval/results/f05-route-quality"))
    args = parser.parse_args()
    if args.cmd == "label":
        asyncio.run(label(args.model, args.output_dir, args.budget_usd, args.pause))
        return 0
    print(json.dumps(compute(args.output_dir), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

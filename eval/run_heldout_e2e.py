"""End-to-end trên held-out chưa dùng để chỉnh: classifier -> model được chọn -> câu trả lời đã chấm.

Các bước (mỗi bước tách riêng để kiểm soát chi phí):
  calibrate  gọi 3 model trả lời trên 10 ca cohort đã có trong ma trận, so điểm và chi phí để kiểm tra cài đặt gọi.
  answers    sinh câu trả lời một lần cho mỗi cặp case/model trên held-out, chấm bằng chương trình.
  label      gán nhãn classifier cho held-out (dùng lại run_route_quality.label).
  compute    ghép nhãn với ma trận, đối chứng, khoảng tin cậy theo cặp. Không gọi API.
Held-out gồm ca text của routing_pilot/*/test.jsonl và ca có đáp án tham chiếu trong split heldout của bộ người dùng gửi.
Ca rubric và ca tool không thuộc vòng này. Không lưu nội dung câu trả lời, chỉ hash, điểm, usage và latency.
"""
import argparse
import asyncio
import hashlib
import json
import time
from decimal import Decimal
from pathlib import Path

import httpx
from openai import AsyncOpenAI, omit

from eval.pilot_data import score_answer
from eval.routing_suite import ROOT as SUPP
from eval.routing_suite import read_jsonl, score_reference
from eval.run_route_quality import EVIDENCE, LABEL_MODELS, PILOT, bootstrap_diff, label, percentile
from src.config import get_settings
from src.services.litellm_provider import GROQ_ENDPOINT, OPENAI_ENDPOINT
from src.services.prompt_routing import classify_prompt

OUT = Path("eval/results/f05-heldout-e2e")
CHEAP, STRONG, FIXED_CHEAP = "oss120", "mini54", "oss20"
GENERATORS = {
    "oss20": ("openai/gpt-oss-20b", "groq", GROQ_ENDPOINT, "low"),
    "oss120": ("openai/gpt-oss-120b", "groq", GROQ_ENDPOINT, "low"),
    "mini54": ("gpt-5.4-mini", "openai", OPENAI_ENDPOINT, "low"),
}
MATRIX_ARM = {"oss20": "oss20_fixed", "oss120": "oss120_fixed", "mini54": "mini54_quality_fixed"}
MAX_OUTPUT = 1024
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


def client_for(arm: str) -> tuple[AsyncOpenAI, str, str]:
    model, provider, endpoint, effort = GENERATORS[arm]
    settings = get_settings()
    key = (settings.groq_api_key if provider == "groq" else settings.openai_api_key).strip()
    if not key:
        raise SystemExit(f"Thiếu {provider.upper()}_API_KEY")
    http = httpx.AsyncClient(trust_env=False, follow_redirects=False)
    return (AsyncOpenAI(api_key=key, base_url=endpoint, timeout=60, max_retries=0, http_client=http,
                        default_headers={"OpenAI-Organization": omit, "OpenAI-Project": omit}), model, effort)


async def generate(arm: str, cases: list[dict], path: Path, budget: Decimal, pause: float) -> None:
    done = {json.loads(line)["case_id"] for line in path.read_text(encoding="utf-8").splitlines()} if path.exists() else set()
    client, model, effort = client_for(arm)
    path.parent.mkdir(parents=True, exist_ok=True)
    spent = Decimal(0)
    consecutive = 0
    async with client:
        for case in cases:
            if case["case_id"] in done:
                continue
            if spent >= budget:
                print(f"{arm}: chạm trần {budget} USD", flush=True)
                return
            started = time.monotonic()
            row = {"case_id": case["case_id"], "arm": arm, "response_sha256": None, "answer_pass": False,
                   "outcome": "error", "error": None, "latency_ms": None, "prompt_tokens": 0, "completion_tokens": 0}
            for attempt in range(2):
                try:
                    result = await client.chat.completions.create(
                        model=model, messages=[{"role": "user", "content": case["prompt"]}],
                        max_completion_tokens=MAX_OUTPUT, reasoning_effort=effort)
                    text = result.choices[0].message.content
                    row |= {"outcome": "success", "latency_ms": round((time.monotonic() - started) * 1000),
                            "response_sha256": hashlib.sha256((text or "").encode()).hexdigest(),
                            "answer_pass": score(case, text), "prompt_tokens": result.usage.prompt_tokens,
                            "completion_tokens": result.usage.completion_tokens}
                    break
                except Exception as error:  # lưu mã lỗi, thử lại một lần sau 429
                    row["error"] = getattr(error, "status_code", None) or type(error).__name__
                    row["latency_ms"] = round((time.monotonic() - started) * 1000)
                    if row["error"] != 429 or attempt:
                        break
                    await asyncio.sleep(20)
            price = PRICES[arm]
            spent += (row["prompt_tokens"] * price[0] + row["completion_tokens"] * price[1]) / 1_000_000
            with path.open("a", encoding="utf-8") as saved:
                saved.write(json.dumps(row) + "\n")
            consecutive = consecutive + 1 if row["error"] == 429 else 0
            if row["error"] in (401, 403, 404) or consecutive >= 8:
                print(f"{arm}: dừng sớm, lỗi {row['error']}", flush=True)
                return
            await asyncio.sleep(max(0, pause - (time.monotonic() - started)))
    print(f"{arm}: xong, chi phí ước tính {spent:.5f} USD", flush=True)


async def calibrate() -> None:
    matrix = json.loads((EVIDENCE / "pilot-fixed-matrix-48.json").read_text(encoding="utf-8"))
    cell = {(r["case_id"], r["arm"]): r for r in matrix["results"]}
    allcases = pool()
    ids = [i for i in sorted(allcases) if (i, MATRIX_ARM[CHEAP]) in cell][:10]
    report = {}
    for arm in GENERATORS:
        path = OUT / f"calibration_{arm}.jsonl"
        await generate(arm, [allcases[i] for i in ids], path, Decimal("0.5"), 1.0)
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        mine = sum((r["prompt_tokens"] * PRICES[arm][0] + r["completion_tokens"] * PRICES[arm][1]) / 1_000_000 for r in rows)
        theirs = sum(Decimal(cell[(r["case_id"], MATRIX_ARM[arm])]["usd"] or "0") for r in rows)
        agree = sum(bool(r["answer_pass"]) == bool(cell[(r["case_id"], MATRIX_ARM[arm])]["answer_pass"]) for r in rows)
        report[arm] = {"cases": len(rows), "pass_agreement_with_matrix": agree, "my_cost_usd": str(mine),
                       "matrix_cost_usd": str(theirs), "cost_ratio_mine_over_matrix": round(float(mine / theirs), 3) if theirs else None}
    (OUT / "calibration.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


def compute() -> dict:
    cases = heldout_cases()
    ids = [c["case_id"] for c in cases]
    by_id = {c["case_id"]: c for c in cases}
    answers = {}
    for arm in GENERATORS:
        path = OUT / f"answers_{arm}.jsonl"
        answers[arm] = {json.loads(line)["case_id"]: json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()}
    labels = {name: {json.loads(line)["case_id"]: json.loads(line) for line in (OUT / f"labels_{name}.jsonl").read_text(encoding="utf-8").splitlines()}
              for name in CLASSIFIERS if (OUT / f"labels_{name}.jsonl").exists()}

    def cost(arm, row):
        return (Decimal(row["prompt_tokens"]) * PRICES[arm][0] + Decimal(row["completion_tokens"]) * PRICES[arm][1]) / 1_000_000

    def pick(name, i):
        if name == "rules_only":
            return CHEAP if classify_prompt(by_id[i]["prompt"]).difficulty in ("easy", "medium") else STRONG
        row = labels[name].get(i)
        return CHEAP if row and row["status"] == "success" and row["difficulty"] in ("easy", "medium") else STRONG

    fixed = {"fixed_cheap(oss20)": FIXED_CHEAP, "policy_cheap(oss120)": CHEAP, "fixed_strong(mini54)": STRONG}
    strategies = {k: (lambda arm: lambda i: arm)(v) for k, v in fixed.items()}
    strategies["rules_only"] = lambda i: pick("rules_only", i)
    for name in labels:
        strategies[f"classifier_{name}"] = (lambda n: lambda i: pick(n, i))(name)
    strong_only = [i for i in ids if answers[STRONG][i]["answer_pass"] and not answers[CHEAP][i]["answer_pass"]]
    unavailable = [i for i in ids if any(answers[a].get(i, {}).get("outcome") != "success" for a in GENERATORS)]
    report = {"cases": len(ids), "domains": {d: sum(by_id[i]["domain"] == d for i in ids) for d in ("it-helpdesk", "cskh")},
              "strong_only_cases": len(strong_only), "generator_failures": {a: sum(answers[a].get(i, {}).get("outcome") != "success" for i in ids) for a in GENERATORS},
              "strategies": {}, "paired": {}, "by_domain": {}}
    oks = {}
    for strategy, fn in strategies.items():
        picked = {i: fn(i) for i in ids}
        ok = {i: int(answers[picked[i]][i]["answer_pass"]) for i in ids}
        oks[strategy] = ok
        name = strategy.removeprefix("classifier_")
        classifier_rows = [labels[name][i] for i in ids if i in labels.get(name, {})] if name in labels else []
        gen_cost = sum(cost(picked[i], answers[picked[i]][i]) for i in ids)
        clf_cost = sum(Decimal(r["cost_usd"]) for r in classifier_rows)
        e2e_latency = [(answers[picked[i]][i]["latency_ms"] or 0) + ((labels[name][i]["latency_ms"] or 0) if name in labels else 0) for i in ids]
        report["strategies"][strategy] = {
            "pass": sum(ok.values()), "rate": round(sum(ok.values()) / len(ids), 4),
            "strong_only_missed": sum(picked[i] == CHEAP for i in strong_only),
            "to_cheap": sum(v == CHEAP for v in picked.values()),
            "generator_cost_usd": str(gen_cost), "classifier_cost_usd": str(clf_cost), "total_cost_usd": str(gen_cost + clf_cost),
            "e2e_p50_ms": percentile(e2e_latency, .5), "e2e_p95_ms": percentile(e2e_latency, .95),
            **({"valid_labels": sum(r["task"] is not None for r in classifier_rows),
                "confident": sum(r["status"] == "success" for r in classifier_rows)} if classifier_rows else {})}
        report["by_domain"][strategy] = {d: f"{sum(ok[i] for i in ids if by_id[i]['domain'] == d)}/{sum(by_id[i]['domain'] == d for i in ids)}"
                                         for d in ("it-helpdesk", "cskh")}
    for base in ("fixed_strong(mini54)", "classifier_nano54"):
        for strategy, ok in oks.items():
            if strategy == base:
                continue
            a, b = [ok[i] for i in ids], [oks[base][i] for i in ids]
            lo, hi = bootstrap_diff(a, b)
            report["paired"][f"{strategy} vs {base}"] = {
                "only_left": sum(x > y for x, y in zip(a, b)), "only_right": sum(y > x for x, y in zip(a, b)),
                "diff": round((sum(a) - sum(b)) / len(ids), 4), "bootstrap95": [lo, hi]}
    report["unavailable_generator_cases"] = unavailable
    (OUT / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("calibrate")
    ans = sub.add_parser("answers")
    ans.add_argument("--arm", choices=tuple(GENERATORS), required=True)
    ans.add_argument("--budget-usd", type=Decimal, default=Decimal("1.00"))
    lab = sub.add_parser("label")
    lab.add_argument("--model", choices=CLASSIFIERS, required=True)
    sub.add_parser("compute")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cases = heldout_cases()
    manifest = {"cases": len(cases), "case_ids_sha256": hashlib.sha256("\n".join(c["case_id"] for c in cases).encode()).hexdigest(),
                "sources": {"pilot_test_text": sum(c["split"] == "test" for c in cases),
                            "supplement_heldout_reference": sum(c["split"] == "heldout" for c in cases)},
                "generators": {k: v[0] for k, v in GENERATORS.items()}, "max_output_tokens": MAX_OUTPUT,
                "classifiers": {k: LABEL_MODELS[k] for k in CLASSIFIERS}, "classifier_prompt": "v1",
                "excluded": "ca rubric (chưa có người duyệt) và ca tool"}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.cmd == "calibrate":
        asyncio.run(calibrate())
    elif args.cmd == "answers":
        asyncio.run(generate(args.model if False else args.arm, cases, OUT / f"answers_{args.arm}.jsonl", args.budget_usd, 1.0))
    elif args.cmd == "label":
        asyncio.run(label(args.model, OUT, Decimal("1.00"), 2.2, cases=[{"case_id": c["case_id"], "prompt": c["prompt"]} for c in cases]))
    else:
        print(json.dumps(compute(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Gán nhãn lại bộ eval thật của dự án bằng cặp model của gateway.

Cheap = oss120 (openai/gpt-oss-120b, Groq), strong = mini54 (gpt-5.4-mini, OpenAI), cả hai
reasoning_effort=low, max_completion_tokens=1024, đúng cấu hình của eval/run_heldout_e2e.py.
Classifier hiện tại = nano54 v1 (dùng lại `label` của run_route_quality, có sổ ngân sách).
Chạy trên mọi ca text chấm tự động được (pool(): 294 ca). Chấm bằng chính hàm chấm của repo.
Không lưu nội dung câu trả lời, chỉ hash, điểm, usage, latency.

Khác eval/run_heldout_e2e.py ở một điểm: gọi trực tiếp qua SDK openai (Groq/OpenAI) thay vì qua PromptRouter +
LiteLLMProvider, vì LiteLLM (module native `_native.pyd`) bị Application Control chặn trên máy này.
Prompt là dữ liệu tổng hợp của pilot nên không cần che PII; điểm khác này được kiểm bằng đối chiếu
với kết quả đã lưu trên 64 ca held-out (cuối lần chạy in `agreement_with_stored`).

Chạy từ gốc repo (cần GROQ_API_KEY và OPENAI_API_KEY trong môi trường):
  python -m eval.difficulty_classifier.indomain_label --output-dir <thư_mục_mới> --budget-usd 1.5
"""
import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

from openai import APIConnectionError, APIStatusError, OpenAI

from eval.guarded import open_ledger
from eval.outcomes import append_row, read_rows
from eval.run_heldout_e2e import CHEAP, GENERATORS, MAX_OUTPUT, PRICES, STRONG, pool, score
from eval.run_heldout_e2e import OUT as STORED
from eval.run_route_quality import label

ENDPOINTS = {"groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
             "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY")}
_CLIENTS = {}


def client_for(vendor):
    """SDK openai chính thức (Groq cung cấp endpoint tương thích OpenAI), dùng User-Agent mặc định của SDK."""
    if vendor not in _CLIENTS:
        base, env = ENDPOINTS[vendor]
        _CLIENTS[vendor] = OpenAI(api_key=os.environ[env], base_url=base, timeout=60, max_retries=0)
    return _CLIENTS[vendor]


def call(arm, prompt):
    model, vendor, effort = GENERATORS[arm]
    waited = 0.0
    for attempt in range(4):
        start = time.monotonic()
        try:
            r = client_for(vendor).chat.completions.create(
                model=model, messages=[{"role": "user", "content": prompt}],
                max_completion_tokens=MAX_OUTPUT, reasoning_effort=effort)
            usage = r.usage
            return {"text": r.choices[0].message.content or "",
                    "usage": {"prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens} if usage else {},
                    "latency_ms": round((time.monotonic() - start) * 1000), "waited": waited, "error": None}
        except APIStatusError as e:
            if e.status_code in (429, 500, 502, 503) and attempt < 3:
                waited += 8 * (attempt + 1)
                time.sleep(8 * (attempt + 1))
                continue
            return {"text": None, "usage": {}, "latency_ms": None, "waited": waited, "error": e.status_code}
        except APIConnectionError:
            waited += 3
            time.sleep(3)
    return {"text": None, "usage": {}, "latency_ms": None, "waited": waited, "error": "network"}


def generate_direct(arm, cases, path, limit_usd, spent):
    done = {cid for cid, row in read_rows(path).items() if row["outcome"] == "success"}
    todo = [c for c in cases if c["case_id"] not in done]
    price = PRICES[arm]

    def work(case):
        if spent[0] >= limit_usd:
            return None
        r = call(arm, case["prompt"])
        u = r["usage"]
        pt, ct = u.get("prompt_tokens"), u.get("completion_tokens")
        if pt is not None:
            spent[0] += float((pt * price[0] + (ct or 0) * price[1]) / Decimal(1_000_000))
        ok = r["text"] is not None
        return {"case_id": case["case_id"], "app_id": case["app_id"], "arm": arm,
                "request_id": f"eval_{uuid.uuid4().hex}", "outcome": "success" if ok else "provider_error",
                "error": None if ok else r["error"],
                "response_sha256": hashlib.sha256(r["text"].encode()).hexdigest() if ok else None,
                "answer_pass": score(case, r["text"]) if ok else None, "latency_ms": r["latency_ms"],
                "retry_wait_ms": round(r["waited"] * 1000), "calls": 1, "prompt_tokens": pt, "completion_tokens": ct}

    stopped = False
    with ThreadPoolExecutor(3) as ex:
        for row in ex.map(work, todo):
            if row is None:
                stopped = True
                continue
            append_row(path, row)
    print(f"{arm}: xong, đã chi khoảng {spent[0]:.4f} USD", flush=True)
    return "budget_stopped" if stopped else "completed"


def agreement(out):
    result = {}
    for arm in (CHEAP, STRONG):
        mine, theirs = read_rows(out / f"answers_{arm}.jsonl"), read_rows(STORED / f"answers_{arm}.jsonl")
        both = [i for i in theirs if i in mine and mine[i]["outcome"] == "success" and theirs[i]["outcome"] == "success"]
        result[arm] = {"cases": len(both), "same_pass": sum(bool(mine[i]["answer_pass"]) == bool(theirs[i]["answer_pass"]) for i in both)}
    return result


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--budget-usd", type=Decimal, required=True)
    parser.add_argument("--skip-labels", action="store_true", help="Không gán nhãn classifier nano54")
    args = parser.parse_args(argv)
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    cases = sorted(pool().values(), key=lambda c: c["case_id"])
    (out / "cases.json").write_text(json.dumps(
        [{k: c[k] for k in ("case_id", "domain", "split", "difficulty", "prompt")} for c in cases],
        ensure_ascii=False, indent=1), encoding="utf-8")
    limit, spent = float(args.budget_usd), [0.0]
    statuses = [generate_direct(arm, cases, out / f"answers_{arm}.jsonl", limit, spent) for arm in (CHEAP, STRONG)]
    if not args.skip_labels:
        (out / "labels").mkdir(exist_ok=True)
        ledger = open_ledger(out / "labels", args.budget_usd)  # sổ riêng: open_ledger từ chối thư mục đã có câu trả lời mà thiếu sổ
        statuses.append(asyncio.run(label("nano54", out / "labels", ledger, 2.2, cases, retry_errors=True)))
    print(json.dumps({"statuses": statuses, "spent_generation_usd": round(spent[0], 4),
                      "agreement_with_stored": agreement(out)}))
    return 0 if all(s == "completed" for s in statuses) else 1


if __name__ == "__main__":
    raise SystemExit(main())

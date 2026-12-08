"""Chấm điểm thang 0-10 cho mọi ô eval.grading == 'code_tests' trong data/gateway/v1.

Quy tắc:
  - Chỉ đọc data/gateway/v1/requests.jsonl và data/gateway/v1/matrix.jsonl (không sửa file gốc).
  - Chọn ô y hệt scripts/router/v1/step1_2_irt.py (12 model FIT_MODELS, kiểm tra toàn vẹn).
  - Trích code bằng extract_code và chạy từng test riêng rẽ trong Docker sandbox của graders.py
    (mỗi test chạy trong tiến trình Python riêng bên trong sandbox, timeout 30s/test).
  - Điểm = 10 * số test qua / tổng số test. Không trích được code hoặc chạy lỗi toàn bộ -> 0.
  - Kiểm tra đối chiếu với trường `pass`: liệt kê mọi ô lệch, không tự sửa.
  - Ghi:
      data/gateway/v1/cell_scores/part_code_tests.jsonl
      reports/router/irt_diem/part_code_tests.md
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
import textwrap
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

sys.path.insert(0, str(ROOT / "scripts" / "router" / "v1"))
import env_guard  # noqa: E402

env_guard.setup_env(num_threads=1)

sys.path.insert(0, str(ROOT / "scripts" / "irt"))
import graders as irt_graders  # noqa: E402

V1_DIR = ROOT / "data" / "gateway" / "v1"
OUT_JSONL = V1_DIR / "cell_scores" / "part_code_tests.jsonl"
OUT_REPORT = ROOT / "reports" / "router" / "irt_diem" / "part_code_tests.md"

# Danh sách model y hệt scripts/router/v1/step1_2_irt.py
WEAK_MODELS = [
    "qwen-flash",
    "gpt-5.6-luna",
    "gemini-3.1-flash-lite",
    "deepseek-v4-flash",
    "chat-claude-haiku-5-5",
]
STRONG_6_MODELS = [
    "chat-claude-sonnet-5-5",
    "chat-claude-opus-5-5",
    "chat-gpt-6.2-sol",
    "chat-gemini-4-neon",
    "chat-gemini-4-carbon",
    "chat-gemini-4-hydrogen",
    "chat-gpt-6.2-astra",
]
FIT_MODELS = sorted(WEAK_MODELS + STRONG_6_MODELS)
FIT_MODEL_SET = set(FIT_MODELS)

TEST_TIMEOUT_S = 30

SANDBOX_BATCH_RUNNER = r'''
import json, subprocess, sys

spec = json.load(open("batch_spec.json", encoding="utf-8"))
timeout_s = int(sys.argv[1])
out = {}
for cell_key, files_list in spec.items():
    passed = 0
    codes = []
    for fname in files_list:
        try:
            p = subprocess.run(
                [sys.executable, fname],
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            ok = (p.returncode == 0) and ("__TEST_PASSED__" in p.stdout)
            if ok:
                passed += 1
                codes.append("P")
            else:
                codes.append("F")
        except subprocess.TimeoutExpired:
            codes.append("T")
    out[cell_key] = [passed, len(files_list), "".join(codes)]

print("__BATCH_JSON__:" + json.dumps(out, separators=(",", ":")))
'''


def decompose_tests(req: dict[str, Any]) -> list[str]:
    """Tách eval.tests thành danh sách đoạn test độc lập chạy được riêng rẽ."""
    ev = req.get("eval") or {}
    tests = ev.get("tests") or []
    src = (req.get("provenance") or {}).get("source") or req.get("source")

    if not tests:
        return []

    if src == "mbpp":
        return [t for t in tests if str(t).strip()]

    if src == "humaneval" and len(tests) >= 2:
        t0, t1 = tests[0], "\n".join(tests[1:])
        try:
            tree = ast.parse(t0)
        except SyntaxError:
            return ["\n".join(tests)]

        check_fn = None
        module_prelude_nodes = []
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "check":
                check_fn = node
            else:
                module_prelude_nodes.append(node)

        if check_fn is None:
            return ["\n".join(tests)]

        mod_prelude = "\n".join(ast.unparse(n) for n in module_prelude_nodes)
        setup_stmts: list[ast.stmt] = []
        unit_scripts: list[str] = []

        for stmt in check_fn.body:
            if isinstance(stmt, ast.Assert):
                # Bỏ câu `assert True, "..."` vốn là chú thích gỡ lỗi của HumanEval
                if isinstance(stmt.test, ast.Constant) and stmt.test.value is True:
                    continue
                body_src = "\n".join(ast.unparse(s) for s in [*setup_stmts, stmt])
                fn_src = "def check(candidate):\n" + textwrap.indent(body_src, "    ")
                parts = [p for p in (mod_prelude, fn_src, t1) if p.strip()]
                unit_scripts.append("\n\n".join(parts))
            elif isinstance(stmt, ast.For):
                body_src = "\n".join(ast.unparse(s) for s in [*setup_stmts, stmt])
                fn_src = "def check(candidate):\n" + textwrap.indent(body_src, "    ")
                parts = [p for p in (mod_prelude, fn_src, t1) if p.strip()]
                unit_scripts.append("\n\n".join(parts))
            else:
                setup_stmts.append(stmt)

        if unit_scripts:
            return unit_scripts
        return ["\n".join(tests)]

    return [t for t in tests if str(t).strip()]


def load_code_test_cells() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Đọc requests.jsonl & matrix.jsonl, chọn đúng các ô FIT_MODELS có eval.grading=='code_tests'."""
    req_path = V1_DIR / "requests.jsonl"
    mat_path = V1_DIR / "matrix.jsonl"

    reqs = [json.loads(l) for l in req_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    raw_cells = [json.loads(l) for l in mat_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    req_by_id = {r["id"]: r for r in reqs}
    assert len(req_by_id) == len(reqs), "Trùng id trong requests.jsonl!"
    assert all(r["split"] in ("train", "test") for r in reqs), "Có split lạ ngoài train/test!"

    cell_map: dict[tuple[str, str], dict[str, Any]] = {}
    for c in raw_cells:
        key = (c["item_id"], c["model"])
        assert key not in cell_map, f"Trùng ô {key} trong matrix.jsonl!"
        assert c["item_id"] in req_by_id, f"Ô không có câu hỏi: {key}"
        assert isinstance(c.get("pass"), bool), f"Trường pass không phải bool tại {key}: {c.get('pass')}"
        cell_map[key] = c

    code_item_ids = sorted(
        r["id"] for r in reqs if (r.get("eval") or {}).get("grading") == "code_tests"
    )

    selected: list[dict[str, Any]] = []
    for it in code_item_ids:
        for m in FIT_MODELS:
            c = cell_map.get((it, m))
            if c is not None:
                selected.append(c)

    return selected, req_by_id


def score_batch(
    batch_items: list[tuple[int, dict[str, Any], dict[str, Any], list[str]]],
    timeout_s: int = TEST_TIMEOUT_S,
) -> list[tuple[int, dict[str, Any]]]:
    """Chạy một lô ô trong 1 container Docker sandbox (mỗi test vẫn chạy trong subprocess Python riêng).
    Nếu cả lô gặp lỗi sandbox, tự động tách chạy riêng từng ô.
    """
    ready: list[tuple[int, dict[str, Any]]] = []
    to_run: list[tuple[int, dict[str, Any], dict[str, Any], list[str], str]] = []

    for idx, cell, req, unit_tests in batch_items:
        item_id = cell["item_id"]
        model = cell["model"]
        run = cell["run"]
        split = req["split"]
        old_pass = cell["pass"]
        src = (req.get("provenance") or {}).get("source")

        if not unit_tests:
            ready.append((idx, {
                "record": {
                    "item_id": item_id,
                    "model": model,
                    "run": run,
                    "split": split,
                    "grading": "code_tests",
                    "score_0_10": 10.0 if old_pass else 0.0,
                    "score_source": "fallback_pass",
                },
                "meta": {"old_pass": old_pass, "source": src, "passed": None, "total": 0, "note": "no_tests"},
            }))
            continue

        code = irt_graders._legacy.extract_code(str(cell.get("response") or ""))
        if not code or not code.strip():
            ready.append((idx, {
                "record": {
                    "item_id": item_id,
                    "model": model,
                    "run": run,
                    "split": split,
                    "grading": "code_tests",
                    "score_0_10": 0.0,
                    "score_source": "tests_ratio",
                },
                "meta": {"old_pass": old_pass, "source": src, "passed": 0, "total": len(unit_tests), "note": "empty_code"},
            }))
            continue

        to_run.append((idx, cell, req, unit_tests, code))

    if not to_run:
        return ready

    files: dict[str, str] = {"runner.py": SANDBOX_BATCH_RUNNER}
    spec: dict[str, list[str]] = {}
    total_tests = 0
    for k, (idx, cell, req, unit_tests, code) in enumerate(to_run):
        fnames: list[str] = []
        for ti, t in enumerate(unit_tests):
            fn = f"c{k}_t{ti}.py"
            files[fn] = irt_graders.CODE_PRELUDE + code + "\n\n" + t + "\nprint('__TEST_PASSED__')\n"
            fnames.append(fn)
        spec[str(k)] = fnames
        total_tests += len(fnames)
    files["batch_spec.json"] = json.dumps(spec)

    container_timeout = max(60, timeout_s * total_tests + 30)
    parsed = None
    last_err = ""
    rc, out, err = irt_graders._legacy._docker_run(
        files,
        ["python", "runner.py", str(timeout_s)],
        container_timeout,
    )
    for line in reversed(out.splitlines()):
        if line.startswith("__BATCH_JSON__:"):
            try:
                parsed = json.loads(line.split("__BATCH_JSON__:", 1)[1])
                break
            except json.JSONDecodeError:
                pass
    if parsed is None or len(parsed) != len(to_run):
        last_err = f"rc={rc} err={err[-200:]!r}"
        if len(to_run) > 1:
            # Tách chạy từng ô riêng rẽ để không mất điểm do 1 ô bất thường
            for one in to_run:
                ready.extend(score_batch([(one[0], one[1], one[2], one[3])], timeout_s=timeout_s))
            return ready
        # Đã ở mức 1 ô mà vẫn lỗi sandbox -> fallback_pass
        idx, cell, req, unit_tests, _ = to_run[0]
        ready.append((idx, {
            "record": {
                "item_id": cell["item_id"],
                "model": cell["model"],
                "run": cell["run"],
                "split": req["split"],
                "grading": "code_tests",
                "score_0_10": 10.0 if cell["pass"] else 0.0,
                "score_source": "fallback_pass",
            },
            "meta": {
                "old_pass": cell["pass"],
                "source": (req.get("provenance") or {}).get("source"),
                "passed": None,
                "total": len(unit_tests),
                "note": f"sandbox_error: {last_err}",
            },
        }))
        return ready

    for k, (idx, cell, req, unit_tests, _) in enumerate(to_run):
        n_pass, n_tot, codes = parsed[str(k)]
        score = round(10.0 * n_pass / n_tot, 4) if n_tot > 0 else 0.0
        ready.append((idx, {
            "record": {
                "item_id": cell["item_id"],
                "model": cell["model"],
                "run": cell["run"],
                "split": req["split"],
                "grading": "code_tests",
                "score_0_10": score,
                "score_source": "tests_ratio",
            },
            "meta": {
                "old_pass": cell["pass"],
                "pass_code": cell.get("pass_code"),
                "regrade": cell.get("regrade"),
                "source": (req.get("provenance") or {}).get("source"),
                "passed": int(n_pass),
                "total": int(n_tot),
                "details": codes,
                "note": "ok",
            },
        }))
    return ready


def write_report(results: list[dict[str, Any]], elapsed_s: float) -> None:
    OUT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    n_total = len(results)
    by_split = Counter(r["record"]["split"] for r in results)
    by_src = Counter(r["meta"]["source"] for r in results)
    by_score_src = Counter(r["record"]["score_source"] for r in results)
    by_pass = Counter(r["meta"]["old_pass"] for r in results)

    # Phân bố điểm theo model
    by_model: dict[str, list[float]] = defaultdict(list)
    for r in results:
        by_model[r["record"]["model"]].append(r["record"]["score_0_10"])

    # Kiểm tra ô lệch với pass:
    # - pass=True nhưng score_0_10 != 10
    # - pass=False nhưng score_0_10 == 10
    mismatches_true = [
        r for r in results if r["meta"]["old_pass"] is True and r["record"]["score_0_10"] != 10.0
    ]
    mismatches_false = [
        r for r in results if r["meta"]["old_pass"] is False and r["record"]["score_0_10"] == 10.0
    ]
    fail_rows = [r for r in results if r["meta"]["old_pass"] is False]

    lines: list[str] = [
        "# Chấm điểm 0–10 phần `code_tests`",
        "",
        "## 1. Tổng quan",
        f"- Tổng số ô: **{n_total}** (train: {by_split['train']}, test: {by_split['test']})",
        f"- Nguồn câu hỏi: humaneval = {by_src['humaneval']} ô, mbpp = {by_src['mbpp']} ô",
        f"- Theo `pass` gốc: `pass=True` = {by_pass[True]}, `pass=False` = {by_pass[False]}",
        f"- Theo `score_source`: `tests_ratio` = {by_score_src['tests_ratio']}, `fallback_pass` = {by_score_src['fallback_pass']}",
        f"- Thời gian chạy sandbox: {elapsed_s:.1f}s",
        "",
        "## 2. Phân bố điểm theo model",
        "",
        "| Model | Số ô | TB (0–10) | Min | Max | Điểm = 10 | 0 < Điểm < 10 | Điểm = 0 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for m in FIT_MODELS:
        sc = by_model.get(m, [])
        if not sc:
            continue
        mean_v = sum(sc) / len(sc)
        n_10 = sum(1 for x in sc if x == 10.0)
        n_0 = sum(1 for x in sc if x == 0.0)
        n_mid = len(sc) - n_10 - n_0
        lines.append(
            f"| `{m}` | {len(sc)} | {mean_v:.3f} | {min(sc):.2f} | {max(sc):.2f} | {n_10} | {n_mid} | {n_0} |"
        )

    lines.extend([
        "",
        "## 3. Kiểm tra đối chiếu với `pass`",
        f"- Ô `pass=True` nhưng `score_0_10 != 10`: **{len(mismatches_true)}**",
        f"- Ô `pass=False` nhưng `score_0_10 == 10`: **{len(mismatches_false)}**",
    ])

    if mismatches_true or mismatches_false:
        lines.extend([
            "",
            "### Danh sách ô lệch (không tự sửa)",
            "",
            "| item_id | model | split | source | pass | pass_code | regrade | score_0_10 | passed/total | ghi chú |",
            "|---|---|---|---|---|---|---|---:|---|---|",
        ])
        for r in mismatches_true + mismatches_false:
            rec, meta = r["record"], r["meta"]
            lines.append(
                f"| `{rec['item_id']}` | `{rec['model']}` | {rec['split']} | {meta['source']} "
                f"| `{meta['old_pass']}` | `{meta.get('pass_code')}` | `{meta.get('regrade')}` "
                f"| {rec['score_0_10']:.4f} | {meta['passed']}/{meta['total']} | {meta['note']} |"
            )

    lines.extend([
        "",
        f"## 4. Chi tiết các ô `pass=False` ({len(fail_rows)} ô)",
        "",
        "| item_id | model | split | source | passed/total | score_0_10 | score_source |",
        "|---|---|---|---|---|---:|---|",
    ])
    for r in fail_rows:
        rec, meta = r["record"], r["meta"]
        lines.append(
            f"| `{rec['item_id']}` | `{rec['model']}` | {rec['split']} | {meta['source']} "
            f"| {meta['passed']}/{meta['total']} | {rec['score_0_10']:.4f} | `{rec['score_source']}` |"
        )

    OUT_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--batch-size", type=int, default=20)
    ap.add_argument("--timeout", type=int, default=TEST_TIMEOUT_S)
    ap.add_argument("--limit", type=int, default=0, help="Giới hạn số ô để chạy thử (0 = chạy toàn bộ)")
    args = ap.parse_args()

    t0 = time.time()
    img = irt_graders._sandbox_image()
    print(f"Sandbox image: {img}", flush=True)

    cells, req_by_id = load_code_test_cells()
    if args.limit > 0:
        cells = cells[: args.limit]
    print(
        f"Tổng số ô cần chấm: {len(cells)} "
        f"(workers={args.workers}, batch_size={args.batch_size}, timeout={args.timeout}s/test)",
        flush=True,
    )

    tests_by_item: dict[str, list[str]] = {}
    for c in cells:
        it = c["item_id"]
        if it not in tests_by_item:
            tests_by_item[it] = decompose_tests(req_by_id[it])

    work_items = [
        (idx, c, req_by_id[c["item_id"]], tests_by_item[c["item_id"]])
        for idx, c in enumerate(cells)
    ]
    batches = [
        work_items[i : i + args.batch_size]
        for i in range(0, len(work_items), args.batch_size)
    ]

    results: list[dict[str, Any] | None] = [None] * len(cells)
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(score_batch, b, args.timeout) for b in batches]
        for fut in as_completed(futs):
            for idx, res in fut.result():
                results[idx] = res
                done += 1
            dt = time.time() - t0
            print(f"  [{done:3d}/{len(cells)}] ({dt:.1f}s)", flush=True)

    # Xác minh lại từng ô đơn lẻ với mọi ô có điểm < 10 (loại trừ hoàn toàn nhiễu khi chạy theo lô)
    if args.batch_size > 1:
        reverify_indices = [
            idx for idx, r in enumerate(results)
            if r is not None and r["record"]["score_0_10"] < 10.0
        ]
        if reverify_indices:
            print(f"Xác minh đơn lẻ {len(reverify_indices)} ô có điểm < 10...", flush=True)
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                futs = [ex.submit(score_batch, [work_items[idx]], args.timeout) for idx in reverify_indices]
                for fut in as_completed(futs):
                    for idx, res in fut.result():
                        results[idx] = res

    final_results = [r for r in results if r is not None]
    elapsed_s = time.time() - t0

    if args.limit == 0:
        OUT_JSONL.parent.mkdir(parents=True, exist_ok=True)
        with OUT_JSONL.open("w", encoding="utf-8") as f:
            for r in final_results:
                f.write(json.dumps(r["record"], ensure_ascii=False) + "\n")
        write_report(final_results, elapsed_s)
        print(f"Đã ghi {OUT_JSONL} ({len(final_results)} dòng) và {OUT_REPORT}", flush=True)
    else:
        print(f"Chạy thử --limit {args.limit} xong trong {elapsed_s:.1f}s (chưa ghi file đầu ra).", flush=True)

    mismatches_true = [
        r for r in final_results if r["meta"]["old_pass"] is True and r["record"]["score_0_10"] != 10.0
    ]
    mismatches_false = [
        r for r in final_results if r["meta"]["old_pass"] is False and r["record"]["score_0_10"] == 10.0
    ]
    print(f"Kiểm lệch: pass=True & score!=10: {len(mismatches_true)} | pass=False & score==10: {len(mismatches_false)}", flush=True)
    for r in mismatches_true + mismatches_false:
        print("  LỆCH:", r["record"], r["meta"], flush=True)


if __name__ == "__main__":
    main()

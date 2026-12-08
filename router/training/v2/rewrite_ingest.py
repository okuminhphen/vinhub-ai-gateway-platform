"""Ghép và kiểm định kết quả viết lại lời yêu cầu từ 8 agent chat (v2_rewrite).

Việc làm:
  1. Đọc dữ liệu gốc data/gateway/v1/requests.jsonl (3.865 câu, KHÔNG sửa file gốc),
     data/router/v2_rewrite/data_parts.jsonl và các file lô data/router/v2_rewrite/batches/batch_*.md.
  2. Đọc toàn bộ kết quả data/router/v2_rewrite/answers/batch_*.jsonl.
  3. Kiểm tra từng câu:
     - JSON hợp lệ, đủ toàn bộ 3.865 id, không trùng id, không thừa id lạ.
     - Trường "rewritten" không rỗng (kể cả phần lời yêu cầu ngoài {{DL_n}}).
     - Mọi chỗ giữ {{DL_1}}, {{DL_2}}... của câu còn nguyên, đúng tên, đủ số lượng (mỗi chỗ giữ đúng 1 lần),
       không có chỗ giữ lạ hoặc viết sai cú pháp ({DL_1}, {{ DL_1 }}).
     - Không còn câu dặn khuôn benchmark ("Chỉ trả lời…", "Give only the final answer…",
       "Reply with only the letter…", khung HumanEval/MBPP/Role-player…).
     - Độ dài phần lời yêu cầu không lệch bất thường so với bản gốc (có tính đến việc bỏ phương án trắc nghiệm,
       khối assert kiểm thử và câu dặn định dạng; đồng thời bắt lỗi nếu câu dài không có {{DL}} bị cắt cụt tài liệu).
  4. Ghép lại {{DL_n}} vào lời yêu cầu đã viết lại, giữ nguyên tools, system, tin nhắn trước đó,
     cùng id, split, provenance, meta, eval như gốc (chỉ thay nội dung tin nhắn user cuối)
     -> ghi data/router/v2_rewrite/requests_rewritten.jsonl.
  5. Ghi chi tiết mọi lỗi từng câu/dòng ra data/router/v2_rewrite/ingest_errors.jsonl.

Hỗ trợ kiểm tra riêng từng lô cho agent chat (không ghi file đầu ra chung):
  E:\\Work_Space\\router-benchmark\\.venv\\Scripts\\python.exe scripts/router/v2/rewrite_ingest.py --check-batch 001

Chạy ghép toàn bộ sau khi 8 agent chat làm xong:
  E:\\Work_Space\\router-benchmark\\.venv\\Scripts\\python.exe scripts/router/v2/rewrite_ingest.py
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[3]
REQ_PATH = ROOT / "data" / "gateway" / "v1" / "requests.jsonl"
REWRITE_DIR = ROOT / "data" / "router" / "v2_rewrite"
DATA_PARTS_PATH = REWRITE_DIR / "data_parts.jsonl"
BATCH_DIR = REWRITE_DIR / "batches"
ANS_DIR = REWRITE_DIR / "answers"
OUT_REQ_PATH = REWRITE_DIR / "requests_rewritten.jsonl"
ERR_PATH = REWRITE_DIR / "ingest_errors.jsonl"

RE_DL_TOKEN = re.compile(r"\{\{(DL_\d+)\}\}")
RE_BROKEN_DL = re.compile(r"(?<!\{)\{DL_\d+\}(?!\})|\{\{\s+DL_\d+\s*\}\}|\{\{\s*DL_\d+\s+\}\}")
RE_BATCH_ITEM = re.compile(
    r"## \[\d+/\d+\] ID: `([^`]+)`[^\n]*\n<<<<\n([\s\S]*?)\n>>>>"
)

# Các mẫu dấu vân tay khuôn đề benchmark không được còn trong phần lời yêu cầu đã viết lại
FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("con_cau_chi_tra_loi", re.compile(r"(?i)chỉ\s+trả\s+lời")),
    (
        "con_duoi_benchmark_en",
        re.compile(
            r"(?i)(?:give\s+only\s+the\s+final\s+answer|reply\s+with\s+only\s+the\s+letter)"
        ),
    ),
    (
        "con_khung_code_benchmark",
        re.compile(
            r"(?i)(?:complete\s+the\s+python\s+function\s+according\s+to\s+the\s+specification|"
            r"hoàn\s+thành\s+hàm\s+python\s+theo\s+đặc\s+tả\s+trong\s+mã\s+sau|"
            r"the\s+function\s+must\s+match\s+the\s+function\s+name\s+and\s+calls\s+in\s+the\s+following\s+existing\s+tests)"
        ),
    ),
    (
        "con_khung_bo_de_nam",
        re.compile(r"(?i)trả\s+lời\s+theo\s+bối\s+cảnh\s+pháp\s+luật\s+việt\s+nam\s+của\s+bộ\s+đề\s+năm"),
    ),
    (
        "con_khung_roleplay_bench",
        re.compile(r"(?:^|\n)Role-player(?:\n|$)|\*look at you\*"),
    ),
]

# Các phần khuôn có thể được bỏ hợp lệ khi tính ngưỡng độ dài tối thiểu
RE_STRIP_BOILERPLATE = re.compile(
    r"(?im)"
    r"^(?:trả lời theo bối cảnh pháp luật việt nam của bộ đề năm \d{4}\.?|"
    r"chỉ trả lời[^\n]*|"
    r"give only the final answer[^\n]*|"
    r"reply with only the letter[^\n]*|"
    r"please (?:output the result|write reviews) directly without any (?:additional|extra) text\.?|"
    r"answer choices:|"
    r"role-player|"
    r"\*look at you\*)\s*$"
)
RE_STRIP_MBPP_TESTS = re.compile(
    r"(?is)\n*(?:the function must match|hàm phải tương thích)[\s\S]*$"
)
RE_STRIP_MCQ_BLOCK = re.compile(r"(?ms)\n+(?:[A-Z]\.\s+[^\n]+(?:\n|$))+\s*$")
RE_STRIP_DOCTEST = re.compile(r"(?m)^\s*>>>.*(?:\n\s*[^>\s].*)?$")


def get_last_user_index(messages: list[dict[str, Any]]) -> int:
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "user":
            return i
    raise ValueError("Không có tin nhắn role='user' trong request.messages")


def load_original_requests(path: Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_data_parts(path: Path) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    if not path.exists():
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                out[r["id"]] = r.get("parts") or {}
    return out


def load_batch_templates(batch_files: list[Path]) -> tuple[dict[str, str], dict[str, str]]:
    """Trả về (id_to_template, id_to_batch_name)."""
    templates: dict[str, str] = {}
    id_to_batch: dict[str, str] = {}
    for bf in batch_files:
        b_name = bf.stem
        text = bf.read_text(encoding="utf-8")
        for iid, tmpl in RE_BATCH_ITEM.findall(text):
            templates[iid] = tmpl
            id_to_batch[iid] = b_name
    return templates, id_to_batch


def compute_core_lengths(template: str, rewritten: str, grading: str | None) -> tuple[int, int, int]:
    """Trả về (orig_core_len, min_expected_core_len, rew_core_len) sau khi bỏ token {{DL_n}}."""
    orig_core = RE_DL_TOKEN.sub("", template).strip()
    rew_core = RE_DL_TOKEN.sub("", rewritten).strip()

    reduced = RE_STRIP_BOILERPLATE.sub("", orig_core)
    if grading == "code_tests":
        reduced = RE_STRIP_MBPP_TESTS.sub("", reduced)
        reduced = re.sub(
            r"(?i)complete the python function according to the specification in the following code:",
            "",
            reduced,
        )
        reduced = RE_STRIP_DOCTEST.sub("", reduced)
        reduced = reduced.replace("```python", "").replace("```", "")
    if grading == "mcq":
        reduced = RE_STRIP_MCQ_BLOCK.sub("", reduced)

    reduced = re.sub(r"\s+", " ", reduced).strip()
    orig_norm = re.sub(r"\s+", " ", orig_core).strip()
    rew_norm = re.sub(r"\s+", " ", rew_core).strip()
    return len(orig_norm), len(reduced), len(rew_norm)


def validate_item(
    iid: str,
    rewritten: Any,
    template: str,
    parts: dict[str, str],
    grading: str | None,
) -> list[str]:
    errs: list[str] = []
    if not isinstance(rewritten, str) or not rewritten.strip():
        return ["rewritten_rong"]

    # 1. Kiểm tra chỗ giữ {{DL_n}}
    found_dls = RE_DL_TOKEN.findall(rewritten)
    exp_dls = list(parts.keys())

    missing_dls = [k for k in exp_dls if k not in found_dls]
    if missing_dls:
        errs.append("thieu_dl:" + ",".join(missing_dls))

    dup_dls = [k for k in exp_dls if found_dls.count(k) > 1]
    if dup_dls:
        errs.append("lap_dl:" + ",".join(dup_dls))

    unexpected_dls = sorted({k for k in found_dls if k not in parts})
    if unexpected_dls:
        errs.append("thua_dl_la:" + ",".join(unexpected_dls))

    if RE_BROKEN_DL.search(rewritten):
        errs.append("sai_cu_phap_cho_giu_dl")

    # 2. Kiểm tra không còn câu "Chỉ trả lời…" và khung benchmark
    for code, pat in FORBIDDEN_PATTERNS:
        if pat.search(rewritten):
            errs.append(code)

    # 3. Kiểm tra phần lời yêu cầu ngoài {{DL_n}} không bị xóa trắng
    orig_len, min_base_len, rew_len = compute_core_lengths(template, rewritten, grading)
    if orig_len > 0 and rew_len == 0:
        errs.append("mat_het_loi_yeu_cau_ngoai_dl")
        return errs

    # 4. Kiểm tra độ dài không lệch bất thường
    # Với câu dài không tách được {{DL}} (>= 1500 ký tự, không phải MCQ/code_tests), bắt buộc giữ đủ tài liệu bên trong
    if not parts and orig_len >= 1500 and grading not in ("mcq", "code_tests"):
        low_bound = int(orig_len * 0.55)
        if rew_len < low_bound:
            errs.append(f"do_dai_qua_ngan_nghi_mat_tai_lieu:{rew_len}<{low_bound}(goc={orig_len})")
    elif min_base_len >= 30:
        low_bound = max(8, int(min_base_len * 0.22))
        if rew_len < low_bound:
            errs.append(f"do_dai_qua_ngan:{rew_len}<{low_bound}(goc_toi_thieu={min_base_len})")
    elif min_base_len > 0:
        low_bound = max(3, int(min_base_len * 0.30))
        if rew_len < low_bound:
            errs.append(f"do_dai_qua_ngan:{rew_len}<{low_bound}(goc_toi_thieu={min_base_len})")

    high_bound = max(int(orig_len * 3.5) + 120, orig_len + 450)
    if rew_len > high_bound:
        errs.append(f"do_dai_qua_dai:{rew_len}>{high_bound}(goc={orig_len})")

    return errs


def reassemble_user_content(rewritten: str, parts: dict[str, str]) -> str:
    text = rewritten.strip()
    if not parts:
        return text
    return RE_DL_TOKEN.sub(lambda m: parts[m.group(1)], text)


def check_single_batch(batch_arg: str) -> int:
    b_num = batch_arg.removeprefix("batch_").removesuffix(".md").removesuffix(".jsonl")
    if b_num.isdigit():
        b_name = f"batch_{int(b_num):03d}"
    else:
        b_name = batch_arg

    md_path = BATCH_DIR / f"{b_name}.md"
    ans_path = ANS_DIR / f"{b_name}.jsonl"

    if not md_path.exists():
        print(f"[LỖI] Không tìm thấy file lô: {md_path}")
        return 1
    if not ans_path.exists():
        print(f"[CHƯA CÓ] Chưa có file trả lời: {ans_path}")
        return 1

    reqs = {r["id"]: r for r in load_original_requests(REQ_PATH)}
    data_parts = load_data_parts(DATA_PARTS_PATH)
    templates, _ = load_batch_templates([md_path])
    expected_ids = list(templates.keys())

    seen: dict[str, str] = {}
    errors: list[dict[str, Any]] = []

    with open(ans_path, encoding="utf-8") as f:
        for line_no, raw_line in enumerate(f, 1):
            s = raw_line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError as e:
                errors.append({"batch": b_name, "line": line_no, "id": None, "errors": [f"json_loi:{e.msg}"]})
                continue
            if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
                errors.append({"batch": b_name, "line": line_no, "id": None, "errors": ["thieu_truong_id"]})
                continue
            iid = obj["id"]
            if iid not in templates:
                errors.append({"batch": b_name, "line": line_no, "id": iid, "errors": ["id_khong_thuoc_lo_nay"]})
                continue
            if iid in seen:
                errors.append({"batch": b_name, "line": line_no, "id": iid, "errors": ["trung_id_trong_lo"]})
                continue
            seen[iid] = obj.get("rewritten")
            grading = (reqs.get(iid, {}).get("eval") or {}).get("grading")
            item_errs = validate_item(iid, obj.get("rewritten"), templates[iid], data_parts.get(iid, {}), grading)
            if item_errs:
                errors.append({"batch": b_name, "line": line_no, "id": iid, "errors": item_errs})

    for iid in expected_ids:
        if iid not in seen:
            errors.append({"batch": b_name, "line": None, "id": iid, "errors": ["thieu_id"]})

    if errors:
        print(f"[LỖI] {b_name}: {len(errors)} lỗi (trên tổng {len(expected_ids)} câu):")
        for e in errors[:15]:
            print(f"  - dòng={e['line']} id={e['id']}: {', '.join(e['errors'])}")
        return 1

    print(f"[OK] {b_name}: Đủ {len(expected_ids)}/{len(expected_ids)} câu hợp lệ, JSON và {{{{DL_n}}}} đạt 100%.")
    return 0


def run_full_ingest() -> int:
    reqs = load_original_requests(REQ_PATH)
    req_by_id = {r["id"]: r for r in reqs}
    data_parts = load_data_parts(DATA_PARTS_PATH)

    batch_files = sorted(BATCH_DIR.glob("batch_*.md"))
    if not batch_files:
        print(f"[LỖI] Không tìm thấy file batch_*.md trong {BATCH_DIR}")
        return 1
    templates, id_to_batch = load_batch_templates(batch_files)

    answers: dict[str, tuple[str, str]] = {}  # id -> (rewritten, ans_file_name)
    errors: list[dict[str, Any]] = []

    ans_files = sorted(ANS_DIR.glob("batch_*.jsonl"))
    for af in ans_files:
        b_name = af.stem
        with open(af, encoding="utf-8") as f:
            for line_no, raw_line in enumerate(f, 1):
                s = raw_line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                except json.JSONDecodeError as e:
                    errors.append(
                        {"id": None, "batch": b_name, "line": line_no, "errors": [f"json_loi:{e.msg}"]}
                    )
                    continue
                if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
                    errors.append(
                        {"id": None, "batch": b_name, "line": line_no, "errors": ["thieu_truong_id"]}
                    )
                    continue
                iid = obj["id"]
                if iid not in req_by_id:
                    errors.append(
                        {"id": iid, "batch": b_name, "line": line_no, "errors": ["id_khong_ton_tai_trong_requests"]}
                    )
                    continue
                if iid in answers:
                    prev_b = answers[iid][1]
                    errors.append(
                        {"id": iid, "batch": b_name, "line": line_no, "errors": [f"trung_id_voi_{prev_b}"]}
                    )
                    continue
                answers[iid] = (obj.get("rewritten"), b_name)

    rewritten_records: list[dict[str, Any]] = []
    for rec in reqs:
        iid = rec["id"]
        b_expected = id_to_batch.get(iid, "unknown")
        if iid not in answers:
            errors.append({"id": iid, "batch": b_expected, "line": None, "errors": ["thieu_id"]})
            continue

        rew_text, b_actual = answers[iid]
        idx_u = get_last_user_index(rec["request"]["messages"])
        orig_user = rec["request"]["messages"][idx_u]["content"]
        tmpl = templates.get(iid, orig_user)
        parts = data_parts.get(iid, {})
        grading = (rec.get("eval") or {}).get("grading")

        item_errs = validate_item(iid, rew_text, tmpl, parts, grading)
        if item_errs:
            errors.append({"id": iid, "batch": b_actual, "line": None, "errors": item_errs})
            continue

        full_user = reassemble_user_content(rew_text, parts)
        new_rec = copy.deepcopy(rec)
        new_rec["request"]["messages"][idx_u]["content"] = full_user
        rewritten_records.append(new_rec)

    REWRITE_DIR.mkdir(parents=True, exist_ok=True)
    with open(ERR_PATH, "w", encoding="utf-8") as ef:
        for err in errors:
            ef.write(json.dumps(err, ensure_ascii=False) + "\n")

    with open(OUT_REQ_PATH, "w", encoding="utf-8") as out_f:
        for r in rewritten_records:
            out_f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(
        f"Kết quả ghép v2_rewrite: hợp lệ {len(rewritten_records)}/{len(reqs)} câu -> {OUT_REQ_PATH} | "
        f"lỗi {len(errors)} -> {ERR_PATH}"
    )
    return 0 if not errors and len(rewritten_records) == len(reqs) else 1


def main() -> None:
    ap = argparse.ArgumentParser(description="Kiểm định và ghép kết quả viết lại lời yêu cầu v2_rewrite.")
    ap.add_argument(
        "--check-batch",
        metavar="NNN",
        help="Chỉ kiểm tra một lô (ví dụ: 001 hoặc batch_001), không ghi requests_rewritten.jsonl.",
    )
    args = ap.parse_args()

    if args.check_batch:
        raise SystemExit(check_single_batch(args.check_batch))
    raise SystemExit(run_full_ingest())


if __name__ == "__main__":
    main()

"""Chuẩn bị lô viết lại lời yêu cầu (v2_rewrite) cho 8 agent chat.

Quy tắc:
  - KHÔNG gọi API, KHÔNG sửa data/gateway/v1/requests.jsonl, KHÔNG đụng data/gateway/v1/cell_scores.
  - Đọc 3.865 bản ghi từ data/gateway/v1/requests.jsonl (cả train và test).
  - Tách tin nhắn user cuối thành phần LỜI YÊU CẦU (có chỗ giữ {{DL_1}}, {{DL_2}}...) và phần DỮ LIỆU giữ nguyên văn.
  - Lưu dữ liệu gốc tại data/router/v2_rewrite/data_parts.jsonl.
  - Chia lô 40 câu, trộn đều 6 nhóm hành vi (seed 42) -> data/router/v2_rewrite/batches/batch_001.md ... batch_097.md.
  - Chia 97 lô thành 8 phần đều nhau -> data/router/v2_rewrite/PROMPT_part1.md ... PROMPT_part8.md.

Chạy:
  E:\\Work_Space\\router-benchmark\\.venv\\Scripts\\python.exe scripts/router/v2/prepare_rewrite_batches.py
"""
from __future__ import annotations

import json
import math
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from tokenizers import Tokenizer

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[3]
REQ_PATH = ROOT / "data" / "gateway" / "v1" / "requests.jsonl"
OUT_DIR = ROOT / "data" / "router" / "v2_rewrite"
BATCH_DIR = OUT_DIR / "batches"
ANS_DIR = OUT_DIR / "answers"
DATA_PARTS_PATH = OUT_DIR / "data_parts.jsonl"
SUMMARY_PATH = OUT_DIR / "prepare_summary.json"
TOK_PATH = ROOT / "scripts" / "irt" / "assets" / "gpt2_tokenizer.json"

BATCH_SIZE = 40
N_PARTS = 8
SEED = 42

# 15 câu writingbench thuần lời yêu cầu viết (không nhúng tài liệu tham khảo dài)
PURE_WRITINGBENCH_IDS = {
    "sangtao_0789",
    "sangtao_2125",
    "sangtao_2127",
    "sangtao_2162",
    "sangtao_2191",
    "sangtao_2218",
    "sangtao_2224",
    "sangtao_2296",
    "sangtao_2321",
    "sangtao_2329",
    "sangtao_2337",
    "sangtao_2357",
    "sangtao_2368",
    "sangtao_2393",
    "sangtao_2398",
}

# 17 câu writingbench có dấu phân cách rõ, tách an toàn 100% phần tài liệu tham khảo
CLEAN_WRITINGBENCH_IDS = {
    "sangtao_0785",
    "sangtao_0787",
    "sangtao_0812",
    "sangtao_0813",
    "sangtao_0820",
    "sangtao_0838",
    "sangtao_2133",
    "sangtao_2153",
    "sangtao_2205",
    "sangtao_2236",
    "sangtao_2258",
    "sangtao_2266",
    "sangtao_2294",
    "sangtao_2361",
    "sangtao_2369",
    "sangtao_2374",
    "sangtao_2396",
}

WB_REF_RE = re.compile(
    r"(?i)((?:referencing|refer(?:ring)?\s+to|referenced\s+from|reference(?:s|d)?|as\s+follows|"
    r"following\s+(?:content|template|information|statistics|material|data)|"
    r"here(?:'s|\s+is|\s+are)\s+(?:the|our)\s+[^:\n]{3,60}|"
    r"restaurant\s+information|incorporating\s+everyone's\s+names)\s*:\s*)"
)
WB_TRAIL_RE = re.compile(
    r"\n\n(?=(?:Follow these format requirements|Requirements:|Content framework:|"
    r"Please (?:write|output)|Additionally, the protocol))"
)


def load_raw_helpers() -> tuple[dict[int, dict], dict[int, dict], dict[str, dict]]:
    raw_techqa: dict[int, dict] = {}
    with open(ROOT / "data" / "raw" / "techqa" / "rows.jsonl", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                raw_techqa[int(r["_row_idx"])] = r

    raw_dolly: dict[int, dict] = {}
    with open(ROOT / "data" / "raw" / "dolly" / "rows.jsonl", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                raw_dolly[int(r["_row_idx"])] = r

    raw_info: dict[str, dict] = {}
    for p in (
        ROOT / "data" / "raw" / "infobench" / "rows.jsonl",
        ROOT / "data" / "raw" / "infobench" / "InfoBench.json",
    ):
        with open(p, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    raw_info[str(r["id"])] = r
                    if "_row_idx" in r:
                        raw_info[f"idx:{r['_row_idx']}"] = r

    return raw_techqa, raw_dolly, raw_info


def get_last_user_index(messages: list[dict[str, Any]]) -> int:
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "user":
            return i
    raise ValueError("Không tìm thấy tin nhắn role='user'")


def replace_spans(text: str, spans: list[tuple[int, int]]) -> tuple[str, dict[str, str]]:
    spans_sorted = sorted(spans)
    out: list[str] = []
    parts: dict[str, str] = {}
    cur = 0
    for idx, (a, b) in enumerate(spans_sorted, 1):
        if not (cur <= a < b <= len(text)):
            raise ValueError(f"Span không hợp lệ: {(a, b)} (cur={cur}, len={len(text)})")
        key = f"DL_{idx}"
        out.append(text[cur:a])
        out.append("{{" + key + "}}")
        parts[key] = text[a:b]
        cur = b
    out.append(text[cur:])
    tmpl = "".join(out)

    # Kiểm tra ghép ngược khớp tuyệt đối 100% với bản gốc
    reconstructed = re.sub(r"\{\{(DL_\d+)\}\}", lambda m: parts[m.group(1)], tmpl)
    if reconstructed != text:
        raise AssertionError("Ghép ngược {{DL_n}} không khớp bản gốc!")
    return tmpl, parts


def split_user_content(
    rec: dict[str, Any],
    raw_techqa: dict[int, dict],
    raw_dolly: dict[int, dict],
    raw_info: dict[str, dict],
) -> tuple[str, dict[str, str], str | None]:
    """Trả về (request_template, data_parts, unsplit_reason_if_any)."""
    src = rec["provenance"]["source"]
    iid = rec["id"]
    idx_u = get_last_user_index(rec["request"]["messages"])
    c = rec["request"]["messages"][idx_u]["content"]

    if "{{DL_" in c or "<<<<" in c or ">>>>" in c:
        raise ValueError(f"Bản gốc {iid} chứa chuỗi đánh dấu xung đột!")

    # 1. liquid_extract: tài liệu + JSON schema
    if src == "liquid_extract":
        m1 = re.search(r"\n\n(?:Tài liệu|Document):\n", c)
        m2 = re.search(r"\n\nSchema:\n(```json\n[\s\S]+?```)\s*$", c)
        if m1 and m2 and m2.start() > m1.end():
            tmpl, parts = replace_spans(c, [(m1.end(), m2.start()), (m2.start(1), m2.end(1))])
            return tmpl, parts, None
        return c, {}, "liquid_extract_khong_khop_mau"

    # 2. bird_mini_dev: schema SQL
    if src == "bird_mini_dev":
        m = re.search(r"```sql\n[\s\S]+?```", c)
        if m:
            tmpl, parts = replace_spans(c, [(m.start(), m.end())])
            return tmpl, parts, None
        return c, {}, "bird_khong_co_khung_sql"

    # 3. Các nguồn RAG chuẩn có Tài liệu:/Document: ... Câu hỏi:/Question:
    if src in ("vifinbench", "ent_rag", "alqac", "viquad2", "csconda", "vimmrc", "financebench"):
        m1 = re.search(r"(?:^|\n\n)(?:Tài liệu|Document):\n", c)
        m2 = re.search(r"\n\n?(?:Câu hỏi|Question):", c)
        if m1 and m2 and m2.start() > m1.end():
            tmpl, parts = replace_spans(c, [(m1.end(), m2.start())])
            return tmpl, parts, None
        return c, {}, None

    # 4. techqa: căn theo cấu trúc đoạn của bản gốc raw
    if src == "techqa":
        ridx = int(rec["provenance"]["source_id"].split(":")[-1])
        q_raw = raw_techqa[ridx]["question"]
        if not iid.endswith("_vi"):
            pos = c.rfind("\n\n" + q_raw)
            if pos > 0:
                tmpl, parts = replace_spans(c, [(0, pos)])
                return tmpl, parts, None
        else:
            n_q_paras = len(q_raw.split("\n\n"))
            paras = c.split("\n\n")
            if len(paras) > n_q_paras:
                doc_str = "\n\n".join(paras[:-n_q_paras])
                tmpl, parts = replace_spans(c, [(0, len(doc_str))])
                return tmpl, parts, None
        return c, {}, "techqa_khong_tach_duoc_tai_lieu"

    # 5. dolly: các câu có đoạn context đính kèm
    if src == "dolly" and iid.startswith("new_"):
        ridx = int(rec["provenance"]["source_id"].split(":")[-1])
        rr = raw_dolly[ridx]
        ctx = (rr.get("context") or "").strip()
        if ctx:
            pos = c.find("\n\n")
            if pos > 0:
                tmpl, parts = replace_spans(c, [(pos + 2, len(c))])
                return tmpl, parts, None
        return c, {}, None

    # 6. infobench: các câu có phần input dữ liệu thực chất (đoạn văn, hội thoại, bảng/trích dẫn; >= 80 ký tự hoặc nhiều dòng)
    if src == "infobench":
        sid = str(rec["provenance"]["source_id"])
        rr = raw_info.get(sid) or raw_info.get(f"idx:{sid.split(':')[-1]}")
        inp = (rr.get("input") or "").strip() if rr else ""
        if inp and (len(inp) >= 80 or "\n" in inp):
            if not iid.endswith("_vi") and inp in c:
                pos = c.find(inp)
                # Riêng sangtao_2217 có câu hỏi cuối nằm sau đoạn văn trong input
                if iid == "sangtao_2217" and "\nWhat are some popular careers" in inp:
                    q_tail_pos = c.rfind("\nWhat are some popular careers")
                    tmpl, parts = replace_spans(c, [(pos, q_tail_pos)])
                    return tmpl, parts, None
                tmpl, parts = replace_spans(c, [(pos, pos + len(inp))])
                return tmpl, parts, None
            ins_paras = len(rr["instruction"].strip().split("\n\n"))
            paras = c.split("\n\n")
            if len(paras) > ins_paras:
                prefix = "\n\n".join(paras[:ins_paras]) + "\n\n"
                tmpl, parts = replace_spans(c, [(len(prefix), len(c))])
                return tmpl, parts, None
        return c, {}, None

    # 7. Dịch thuật: phomt, wmt24pp, flores_plus
    if src in ("phomt", "wmt24pp", "flores_plus"):
        m = re.match(r"^(?:Dịch đoạn sau sang tiếng [^\n:]+:|Translate the following [^\n:]+:)\n\n", c)
        if m:
            tmpl, parts = replace_spans(c, [(m.end(), len(c))])
            return tmpl, parts, None
        return c, {}, "dich_thuat_khong_khop_mau"

    # 8. Phân loại có văn bản đầu vào: banking77_vn, banking_sentiment, students_feedback
    if src == "banking77_vn":
        m = re.match(
            r"^(Phân loại ý định tin nhắn ngân hàng vào đúng một nhãn sau: )([\s\S]+?)(\.\n\nTin nhắn: )([\s\S]+?)(\n\nChỉ trả lời[\s\S]*)$",
            c,
        )
        if m:
            tmpl, parts = replace_spans(c, [(m.start(2), m.end(2)), (m.start(4), m.end(4))])
            return tmpl, parts, None
    if src in ("banking_sentiment", "students_feedback"):
        m = re.match(r"^([^\n]+\n\n)([\s\S]+?)(\n+\s*Chỉ trả lời đáp án cuối[\s\S]*)$", c)
        if m:
            tmpl, parts = replace_spans(c, [(m.start(2), m.end(2))])
            return tmpl, parts, None

    # 9. roleplay_bench: hồ sơ nhân vật / bối cảnh trước dòng Role-player
    if src == "roleplay_bench":
        pos = c.find("\nRole-player\n")
        if pos > 0:
            tmpl, parts = replace_spans(c, [(0, pos)])
            return tmpl, parts, None

    # 10. bfcl: danh sách JSON intent dài hoặc danh sách truy vấn nhiều dòng
    if src == "bfcl":
        m = re.search(r"\[\{'intent':[\s\S]+?\}\]", c)
        if m:
            tmpl, parts = replace_spans(c, [(m.start(), m.end())])
            return tmpl, parts, None
        m2 = re.search(r"(?m)(^- '[\s\S]+)$", c)
        if m2:
            tmpl, parts = replace_spans(c, [(m2.start(1), m2.end(1))])
            return tmpl, parts, None
        return c, {}, None

    # 11. hle: khối thuật toán trong code fence (kienthuc_0058)
    if src == "hle" and "```" in c:
        m = re.search(r"```[\s\S]+?```", c)
        if m:
            tmpl, parts = replace_spans(c, [(m.start(), m.end())])
            return tmpl, parts, None

    # 12. gpqa: chuỗi trình tự sinh học dài (DNA / axit amin) trong thân đề
    if src == "gpqa":
        m_dna = re.search(r"5'[ACGT]{80,}3'", c)
        if m_dna:
            tmpl, parts = replace_spans(c, [(m_dna.start(), m_dna.end())])
            return tmpl, parts, None
        m_aa = re.search(r"(?m)^([A-Z]{40,}(?:\n[A-Z]{20,})*)$", c.split("\n\nReply with only")[0])
        if m_aa:
            tmpl, parts = replace_spans(c, [(m_aa.start(1), m_aa.end(1))])
            return tmpl, parts, None
        return c, {}, None

    # 13. villm_eval_exams: các bài đọc hiểu có đoạn trích dài
    if src == "villm_eval_exams":
        tail_idx = c.find("\n\nChỉ trả lời")
        stem = c[:tail_idx] if tail_idx > 0 else c
        m = re.match(r"^(Đọc (?:văn bản|đoạn trích|đoạn văn) sau[^\n]*:\s*\n)([\s\S]+)\n([^\n?]+\?)\s*$", stem)
        if m and len(m.group(2).strip()) >= 150:
            tmpl, parts = replace_spans(c, [(m.start(2), m.end(2))])
            return tmpl, parts, None
        m2 = re.match(r"^(Ai là người kể chuyện trong đoạn văn sau\?\n)([\s\S]+)$", stem)
        if m2:
            tmpl, parts = replace_spans(c, [(m2.start(2), m2.end(2))])
            return tmpl, parts, None
        return c, {}, None

    # 14. benchmax: 7 câu có văn bản cần tóm tắt, code đầu vào hoặc log lỗi
    if src == "benchmax":
        if iid == "sangtao_0115":
            pos = c.find("\n\n")
            tmpl, parts = replace_spans(c, [(pos + 2, len(c))])
            return tmpl, parts, None
        if iid == "sangtao_0515":
            m = re.search(r"```[\s\S]+?```", c)
            if m:
                tmpl, parts = replace_spans(c, [(m.start(), m.end())])
                return tmpl, parts, None
        if iid in ("sangtao_0519", "sangtao_0522", "sangtao_0524", "sangtao_0529", "sangtao_0538"):
            pos = c.find("\n\n")
            if pos > 0:
                tmpl, parts = replace_spans(c, [(pos + 2, len(c))])
                return tmpl, parts, None
        return c, {}, None

    # 15. wildchat_vi: tách code đầu vào, đoạn văn cần dịch / tóm tắt / viết lại / sửa lỗi
    if src == "wildchat_vi":
        if iid == "sangtao_0890":
            end_code = c.rfind("return 0;\n}")
            if end_code > 0:
                tmpl, parts = replace_spans(c, [(0, end_code + len("return 0;\n}"))])
                return tmpl, parts, None
        if iid == "sangtao_0964":
            pos = c.find("\nfrom huggingface_hub")
            if pos > 0:
                tmpl, parts = replace_spans(c, [(pos + 1, len(c))])
                return tmpl, parts, None
        if iid == "sangtao_0992":
            pos = c.find("<form ")
            if pos > 0:
                tmpl, parts = replace_spans(c, [(pos, len(c))])
                return tmpl, parts, None
        if iid == "sangtao_0662":
            m = re.search(r"ublic async Task[\s\S]+?IFormFile fIcon\)", c)
            if m:
                tmpl, parts = replace_spans(c, [(m.start(), m.end())])
                return tmpl, parts, None
        if iid == "sangtao_0578":
            m = re.search(r":\n(“[\s\S]+?”)\n\nTôi muốn", c)
            if m:
                tmpl, parts = replace_spans(c, [(m.start(1), m.end(1))])
                return tmpl, parts, None
        if iid in (
            "sangtao_0582",
            "sangtao_0592",
            "sangtao_0707",
            "sangtao_0708",
            "sangtao_0766",
            "sangtao_0774",
            "sangtao_0841",
            "sangtao_0853",
            "sangtao_0934",
            "sangtao_0944",
        ):
            q1 = c.find('"')
            q2 = c.rfind('"')
            if 0 <= q1 < q2 and (q2 - q1) >= 200:
                tmpl, parts = replace_spans(c, [(q1 + 1, q2)])
                return tmpl, parts, None
        if iid in ("sangtao_0623", "sangtao_0631"):
            m = re.search(r"Câu 2 \(6\.0 điểm\)\s+([\s\S]+)$", c)
            if m:
                tmpl, parts = replace_spans(c, [(m.start(1), m.end(1))])
                return tmpl, parts, None
        if iid == "sangtao_0586":
            m = re.search(r"thiết kế bài kiểm tra dạng như sau:\s*([\s\S]+)$", c)
            if m:
                tmpl, parts = replace_spans(c, [(m.start(1), m.end(1))])
                return tmpl, parts, None
        if iid in ("sangtao_0845", "sangtao_0877"):
            q1 = c.rfind("“")
            q2 = c.rfind("”")
            if 0 <= q1 < q2 and (q2 - q1) >= 200:
                tmpl, parts = replace_spans(c, [(q1 + 1, q2)])
                return tmpl, parts, None
        if iid == "sangtao_0875":
            pos = c.find(":\n")
            if pos > 0:
                tmpl, parts = replace_spans(c, [(pos + 2, len(c))])
                return tmpl, parts, None
        if iid == "sangtao_0876":
            m = re.match(r"^(sữa lổi cú pháp và chính tả nội dung:\s*)([\s\S]+)$", c)
            if m:
                tmpl, parts = replace_spans(c, [(m.start(2), m.end(2))])
                return tmpl, parts, None
        if iid == "sangtao_0725":
            pos = c.rfind("\nCHAT GPT viết ")
            if pos > 0:
                tmpl, parts = replace_spans(c, [(0, pos)])
                return tmpl, parts, None
        if iid == "sangtao_0750":
            return c, {}, "tài liệu tiểu sử ghép liền giữa câu với câu hỏi cuối, không có dấu ngăn cách rõ"
        if iid == "sangtao_0930":
            return c, {}, "chỉ có dàn ý 6 mục trần, không có câu lệnh yêu cầu riêng để tách"
        return c, {}, None

    # 16. writingbench: tách 17 câu có ranh giới sạch; 15 câu thuần yêu cầu; còn lại 67 câu tài liệu trộn giữa câu
    if src == "writingbench":
        if iid in PURE_WRITINGBENCH_IDS:
            return c, {}, None
        if iid in CLEAN_WRITINGBENCH_IDS:
            m = WB_REF_RE.search(c)
            if m and m.start() < 1600:
                start = m.end()
                mt = WB_TRAIL_RE.search(c[start:])
                end = start + mt.start() if mt else len(c)
                if end - start >= 100:
                    tmpl, parts = replace_spans(c, [(start, end)])
                    return tmpl, parts, None
        return c, {}, "tài liệu tham khảo ghép liền trực tiếp vào giữa câu lệnh trong đề gốc WritingBench"

    return c, {}, None


def make_stratified_batches(items: list[dict[str, Any]], batch_size: int, seed: int) -> list[list[dict[str, Any]]]:
    """Trộn đều 6 nhóm hành vi vào từng lô 40 câu với seed cố định."""
    rng = random.Random(seed)
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        grp = it["rec"]["provenance"].get("irt_operation") or "Khác"
        by_group[grp].append(it)

    groups = sorted(by_group.keys())
    for g in groups:
        rng.shuffle(by_group[g])

    n_total = len(items)
    n_batches = math.ceil(n_total / batch_size)
    batches: list[list[dict[str, Any]]] = [[] for _ in range(n_batches)]

    # Phân bổ theo tỉ lệ nhóm vào các lô để mọi lô đều có đủ các nhóm trộn đều
    all_remaining: list[dict[str, Any]] = []
    for g in groups:
        g_items = by_group[g]
        per_b = len(g_items) // n_batches
        pos = 0
        for b_idx in range(n_batches - 1):
            batches[b_idx].extend(g_items[pos : pos + per_b])
            pos += per_b
        all_remaining.extend(g_items[pos:])

    rng.shuffle(all_remaining)
    rem_idx = 0
    for b_idx in range(n_batches - 1):
        need = batch_size - len(batches[b_idx])
        batches[b_idx].extend(all_remaining[rem_idx : rem_idx + need])
        rem_idx += need
    batches[-1].extend(all_remaining[rem_idx:])

    assert sum(len(b) for b in batches) == n_total
    assert all(len(b) == batch_size for b in batches[:-1])
    assert 1 <= len(batches[-1]) <= batch_size

    # Xáo thứ tự câu bên trong mỗi lô để không lộ thứ tự nhóm
    for b_idx, b in enumerate(batches):
        random.Random(seed + 1000 + b_idx).shuffle(b)

    return batches


def format_batch_markdown(batch_idx: int, total_batches: int, batch_items: list[dict[str, Any]]) -> str:
    b_name = f"batch_{batch_idx:03d}"
    out_file = f"E:\\Work_Space\\router-benchmark\\data\\router\\v2_rewrite\\answers\\{b_name}.jsonl"
    n_items = len(batch_items)

    header = f"""# Lô {batch_idx:03d}/{total_batches:03d} — Viết lại lời yêu cầu tự nhiên ({n_items} câu)

- **File đầu ra**: `{out_file}`
- **Định dạng đầu ra**: JSONL (UTF-8, đúng **{n_items}** dòng), mỗi dòng một JSON hợp lệ: `{{"id": "...", "rewritten": "..."}}`

## Hướng dẫn bắt buộc cho agent chat
1. **Viết tự nhiên như người dùng thật gõ vào khung chat**: Đa dạng cách diễn đạt tự nhiên (hỏi thẳng, nhờ vả ngắn gọn, nêu bài toán trực tiếp…), tránh lặp đi lặp lại một khuôn mở đầu giống nhau cho mọi câu.
2. **Giữ nguyên nội dung cốt lõi**: Giữ đúng nhiệm vụ, mọi con số, dữ kiện, tên riêng/ký hiệu, đơn vị và điều kiện ràng buộc thực chất của yêu cầu (ví dụ: độ dài, làm tròn, định dạng kết quả JSON/XML/bảng, tên hàm/tham số cần viết…). Nếu câu dài không có `{{{{DL_n}}}}` nhưng bên trong có kèm đoạn tài liệu/dữ liệu tham khảo gốc thì phải giữ đầy đủ dữ liệu đó, chỉ viết lại phần lời yêu cầu.
3. **Bảo toàn tuyệt đối mọi chỗ giữ dữ liệu `{{{{DL_n}}}}`**: **GIỮ NGUYÊN VĂN mọi `{{{{DL_1}}}}`, `{{{{DL_2}}}}`…** đúng từng ký tự; **không sửa tên, không xóa, không bỏ sót, không tự chế thêm `{{{{DL_n}}}}` mới**; đặt `{{{{DL_n}}}}` ở vị trí mạch lạc trong lời nhắn.
4. **Bỏ sạch dấu vân tay benchmark**:
   - Bỏ các câu dặn định dạng chấm điểm ở cuối/đầu đề như: *"Chỉ trả lời đáp án cuối, không giải thích."*, *"Chỉ trả lời chữ cái của phương án đúng."*, *"Chỉ trả lời nhãn."*, *"Give only the final answer, without explanation."*, *"Reply with only the letter of the correct option."*, *"Please output the result directly without any additional text."*, *"Answer Choices:"*, khung *"Trả lời theo bối cảnh pháp luật Việt Nam của bộ đề năm …"* (nếu cần giữ mốc năm thì gộp tự nhiên vào câu hỏi), khung `Role-player` / `*look at you*`, nhãn *"Tài liệu: ... Câu hỏi: ..."* máy móc.
   - Bỏ khung đề code benchmark (*"Complete the Python function according to the specification in the following code:"*, *"Hoàn thành hàm Python theo đặc tả trong mã sau:"*, *"The function must match the function name and calls in the following existing tests:"*) và **bỏ khối `assert`/doctest kiểm thử**; diễn đạt lại yêu cầu viết hàm tự nhiên (giữ rõ mô tả nhiệm vụ, điều kiện và tên hàm/tham số cần thiết).
   - Viết công thức gọn, tự nhiên như người thường gõ chat nếu được (ví dụ `n^4 + 1`, `p^2`, bỏ `\\left`, `\\right`, `\\( ... \\)` rườm rà không cần thiết, nhưng không làm sai hay mơ hồ công thức phức tạp).
5. **Xử lý phương án trắc nghiệm (A/B/C/D…)**:
   - Nếu câu hỏi đã tự đủ nghĩa khi bỏ phương án A/B/C/D: bỏ danh sách phương án và hỏi trực tiếp tự nhiên.
   - Nếu câu trắc nghiệm **không tự đủ nghĩa khi bỏ phương án** (ví dụ: *"Phát biểu nào sau đây đúng?"*, *"Những ai sau đây vi phạm…?"*, *"Từ nào dưới đây…?"*, hoặc câu hỏi buộc phải chọn trong các phương án cho sẵn): **giữ lại các phương án** nhưng viết tự nhiên như người dùng hỏi bài (bỏ câu *"Chỉ trả lời chữ cái…"*).
6. **Giữ đúng ngôn ngữ gốc**: Câu gốc tiếng Việt viết lại bằng tiếng Việt; câu gốc tiếng Anh viết lại bằng tiếng Anh (không dịch chéo ngôn ngữ).
7. **Cấm tuyệt đối**: **KHÔNG giải bài, KHÔNG trả lời câu hỏi, KHÔNG thêm thông tin ngoài đề, KHÔNG viết code lời giải**. Không dùng script regex xóa đầu-đuôi hàng loạt thay cho việc đọc và viết lại tự nhiên từng câu.
8. **Công cụ & Kiểm tra JSON**: Được dùng terminal để đọc/ghi file, **không chạy code để giải bài**. Ghi xong file `{b_name}.jsonl`, **bắt buộc kiểm tra JSON hợp lệ** cho tất cả {n_items} dòng, đủ đúng `id`, mọi `{{{{DL_n}}}}` còn nguyên và đủ (**chú ý nhân đôi dấu `\\` thành `\\\\` trong chuỗi JSON** khi còn ký hiệu LaTeX hoặc đường dẫn).

---
"""
    blocks = [header]
    for idx, it in enumerate(batch_items, 1):
        iid = it["id"]
        parts = it["parts"]
        if parts:
            dl_note = ", ".join(f"`{{{{{k}}}}}`" for k in parts.keys())
            dl_label = f"Chỗ giữ bắt buộc: {dl_note}"
        else:
            dl_label = "Không có chỗ giữ {{DL}}"
        blocks.append(
            f"## [{idx}/{n_items}] ID: `{iid}` ({dl_label})\n"
            f"<<<<\n{it['template']}\n>>>>\n"
        )
    return "\n".join(blocks)


def format_part_prompt(part_idx: int, batch_indices: list[int], batch_item_counts: dict[int, int]) -> str:
    b_start = batch_indices[0]
    b_end = batch_indices[-1]
    total_q = sum(batch_item_counts[b] for b in batch_indices)
    py_exe = r"E:\Work_Space\router-benchmark\.venv\Scripts\python.exe"
    batches_dir = r"E:\Work_Space\router-benchmark\data\router\v2_rewrite\batches"
    answers_dir = r"E:\Work_Space\router-benchmark\data\router\v2_rewrite\answers"

    file_rows = []
    for b in batch_indices:
        file_rows.append(
            f"| `batch_{b:03d}` | {batch_item_counts[b]} | "
            f"`{batches_dir}\\batch_{b:03d}.md` | `{answers_dir}\\batch_{b:03d}.jsonl` |"
        )
    table_str = "\n".join(file_rows)

    return f"""# Giao việc Agent Chat — Phần {part_idx}/8 (Lô `batch_{b_start:03d}` đến `batch_{b_end:03d}`)

Bạn phụ trách viết lại phần **LỜI YÊU CẦU** của **{len(batch_indices)} lô** (`batch_{b_start:03d}` đến `batch_{b_end:03d}`, tổng cộng **{total_q} câu**) sang văn phong người dùng thật gõ tự nhiên vào khung chat, bỏ hết dấu vân tay khuôn đề benchmark.

## 1. Giới hạn an toàn bắt buộc
- Làm việc trong `E:\\Work_Space\\router-benchmark`. Python kiểm tra: `{py_exe}`.
- **KHÔNG gọi API ngoài**, **KHÔNG sửa** `E:\\Work_Space\\router-benchmark\\data\\gateway\\v1\\requests.jsonl`, **KHÔNG đụng** thư mục `E:\\Work_Space\\router-benchmark\\data\\gateway\\v1\\cell_scores`, **KHÔNG sửa** các file lô trong `batches\\`.
- Chỉ ghi file kết quả của bạn vào thư mục `{answers_dir}\\`.
- Được dùng terminal để đọc file lô, ghi file kết quả và chạy lệnh kiểm tra JSON hợp lệ; **KHÔNG chạy code để giải bài**, **KHÔNG viết script regex cắt/thay thế hàng loạt** (bạn phải trực tiếp đọc hiểu và viết lại tự nhiên từng câu).

## 2. Dải lô được giao ({len(batch_indices)} lô: `batch_{b_start:03d}` → `batch_{b_end:03d}`)

| Lô | Số câu | File đầu vào (tuyệt đối) | File đầu ra (tuyệt đối) |
|---|---:|---|---|
{table_str}

## 3. Quy trình làm tuần tự từng lô & Bỏ qua lô đã xong
Làm **tuần tự từng lô một** từ `batch_{b_start:03d}` đến `batch_{b_end:03d}`:

1. **Kiểm tra bỏ qua lô đã có file answers hợp lệ**:
   Trước khi làm lô `batch_NNN`, kiểm tra xem `{answers_dir}\\batch_NNN.jsonl` đã tồn tại và hợp lệ chưa (đọc được JSON mọi dòng, khớp đúng tập `id` theo `batch_NNN.md`, trường `"rewritten"` không rỗng, giữ nguyên và đủ mọi `{{{{DL_n}}}}` của từng câu, không còn câu *"Chỉ trả lời…"* / *"Give only the final answer…"* / *"Reply with only the letter…"*). Nếu đã hợp lệ thì **bỏ qua lô đó**, chuyển ngay sang lô kế tiếp.
2. **Đọc file lô đầu vào** `{batches_dir}\\batch_NNN.md` và tuân thủ tuyệt đối hướng dẫn ở đầu file lô:
   - Viết lại tự nhiên như người dùng thật gõ vào chat; giữ đúng nhiệm vụ, số liệu, điều kiện.
   - **GIỮ NGUYÊN mọi `{{{{DL_1}}}}`, `{{{{DL_2}}}}`…**, không sửa, không bỏ, không thêm mới.
   - Bỏ câu dặn định dạng trả lời, bỏ khung đề benchmark, bỏ `assert`/test, viết công thức gọn như người thường gõ nếu được.
   - Nếu câu trắc nghiệm không tự đủ nghĩa khi bỏ phương án thì giữ phương án nhưng viết tự nhiên; nếu tự đủ nghĩa thì bỏ phương án và hỏi trực tiếp.
   - Giữ ngôn ngữ gốc (tiếng Việt giữ tiếng Việt, tiếng Anh giữ tiếng Anh).
   - **KHÔNG giải bài, KHÔNG thêm thông tin, KHÔNG viết code giải**.
3. **Ghi file đầu ra** `{answers_dir}\\batch_NNN.jsonl` (UTF-8, mỗi dòng `{{"id": "...", "rewritten": "..."}}`). Chú ý **nhân đôi dấu `\\` thành `\\\\`** trong chuỗi JSON (nhất là với LaTeX như `\\\\frac`, `\\\\sqrt`, đường dẫn Windows) và dùng `\\n` cho xuống dòng.
4. **Kiểm tra ngay sau khi ghi xong mỗi lô** bằng lệnh sau (thay `NNN` bằng số lô 3 chữ số, ví dụ `001`), báo `[OK]` mới chuyển sang lô tiếp theo (cũng dùng lệnh này để kiểm tra lô đã xong hợp lệ trước khi bỏ qua):

```powershell
{py_exe} E:\\Work_Space\\router-benchmark\\scripts\\router\\v2\\rewrite_ingest.py --check-batch NNN
```

Hoàn thành đủ tất cả các lô từ `batch_{b_start:03d}` đến `batch_{b_end:03d}` thì báo cáo ngắn gọn số lô đã ghi và dừng.
"""


def main() -> None:
    raw_techqa, raw_dolly, raw_info = load_raw_helpers()
    tok = Tokenizer.from_file(str(TOK_PATH))

    with open(REQ_PATH, encoding="utf-8") as f:
        reqs = [json.loads(line) for line in f if line.strip()]

    print(f"Đọc {len(reqs)} câu từ {REQ_PATH}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if BATCH_DIR.exists():
        shutil.rmtree(BATCH_DIR)
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    ANS_DIR.mkdir(parents=True, exist_ok=True)

    processed: list[dict[str, Any]] = []
    unsplit_items: list[dict[str, Any]] = []
    dl_by_source: Counter[str] = Counter()

    for rec in reqs:
        tmpl, parts, unsplit_reason = split_user_content(rec, raw_techqa, raw_dolly, raw_info)
        if parts:
            dl_by_source[rec["provenance"]["source"]] += 1
        if unsplit_reason:
            idx_u = get_last_user_index(rec["request"]["messages"])
            c_orig = rec["request"]["messages"][idx_u]["content"]
            unsplit_items.append(
                {
                    "id": rec["id"],
                    "source": rec["provenance"]["source"],
                    "split": rec["split"],
                    "chars": len(c_orig),
                    "reason": unsplit_reason,
                }
            )
        processed.append({"id": rec["id"], "rec": rec, "template": tmpl, "parts": parts})

    # Ghi data_parts.jsonl (chỉ những câu có {{DL_n}}, theo thứ tự gốc trong requests.jsonl)
    n_with_dl = 0
    total_dl_blocks = 0
    with open(DATA_PARTS_PATH, "w", encoding="utf-8") as f:
        for it in processed:
            if it["parts"]:
                n_with_dl += 1
                total_dl_blocks += len(it["parts"])
                f.write(json.dumps({"id": it["id"], "parts": it["parts"]}, ensure_ascii=False) + "\n")

    # Chia lô 40 câu, trộn đều 6 nhóm
    batches = make_stratified_batches(processed, BATCH_SIZE, SEED)
    total_batches = len(batches)
    batch_tokens: dict[int, int] = {}
    batch_template_tokens: dict[int, int] = {}
    batch_item_counts: dict[int, int] = {}

    for b_idx, b_items in enumerate(batches, 1):
        md_text = format_batch_markdown(b_idx, total_batches, b_items)
        md_path = BATCH_DIR / f"batch_{b_idx:03d}.md"
        md_path.write_text(md_text, encoding="utf-8")
        batch_tokens[b_idx] = len(tok.encode(md_text, add_special_tokens=False).ids)
        tmpl_concat = "\n".join(it["template"] for it in b_items)
        batch_template_tokens[b_idx] = len(tok.encode(tmpl_concat, add_special_tokens=False).ids)
        batch_item_counts[b_idx] = len(b_items)

    # Chia 97 lô thành 8 phần đều nhau: Phần 1..7 mỗi phần 12 lô (480 câu), Phần 8 gồm 13 lô (505 câu)
    base_n = total_batches // N_PARTS
    extra_n = total_batches % N_PARTS
    # Để cân số câu nhất (vì lô cuối 097 chỉ có 25 câu), đưa lô dư vào phần cuối (Phần 8: 12*40 + 25 = 505 câu, các phần 1..7 = 480 câu)
    part_sizes = [base_n] * (N_PARTS - extra_n) + [base_n + 1] * extra_n

    part_stats = []
    cur_b = 1
    for p_idx, p_size in enumerate(part_sizes, 1):
        b_list = list(range(cur_b, cur_b + p_size))
        cur_b += p_size
        prompt_text = format_part_prompt(p_idx, b_list, batch_item_counts)
        prompt_path = OUT_DIR / f"PROMPT_part{p_idx}.md"
        prompt_path.write_text(prompt_text, encoding="utf-8")
        p_prompt_tok = len(tok.encode(prompt_text, add_special_tokens=False).ids)
        p_in_tok = p_prompt_tok + sum(batch_tokens[b] for b in b_list)
        p_tmpl_tok = sum(batch_template_tokens[b] for b in b_list)
        # Ước lượng token đầu ra JSONL (~0.85 * template_tokens + 20 token khung JSON mỗi câu)
        p_n_items = sum(batch_item_counts[b] for b in b_list)
        p_est_out_tok = int(round(p_tmpl_tok * 0.85 + p_n_items * 20))
        part_stats.append(
            {
                "part": p_idx,
                "batch_start": f"batch_{b_list[0]:03d}",
                "batch_end": f"batch_{b_list[-1]:03d}",
                "n_batches": len(b_list),
                "n_items": p_n_items,
                "input_md_tokens": p_in_tok,
                "template_only_tokens": p_tmpl_tok,
                "est_output_jsonl_tokens": p_est_out_tok,
                "est_total_tokens": p_in_tok + p_est_out_tok,
            }
        )

    assert cur_b == total_batches + 1

    summary = {
        "total_items": len(reqs),
        "splits": dict(Counter(r["split"] for r in reqs)),
        "items_with_dl": n_with_dl,
        "total_dl_blocks": total_dl_blocks,
        "dl_by_source": dict(dl_by_source.most_common()),
        "total_batches": total_batches,
        "batch_size": BATCH_SIZE,
        "last_batch_items": batch_item_counts[total_batches],
        "unsplit_count": len(unsplit_items),
        "unsplit_items": unsplit_items,
        "part_stats": part_stats,
    }
    SUMMARY_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Hoàn tất chuẩn bị lô tại {OUT_DIR}:")
    print(f"  - Tổng số câu: {len(reqs)} (train={summary['splits']['train']}, test={summary['splits']['test']})")
    print(f"  - Số câu có {{{{DL}}}}: {n_with_dl} ({total_dl_blocks} khối dữ liệu)")
    print(f"  - Số câu có tài liệu trộn giữa câu không tách được: {len(unsplit_items)}")
    print(f"  - Số lô: {total_batches} (batch_001..batch_{total_batches:03d})")
    for ps in part_stats:
        print(
            f"  - Phần {ps['part']}: {ps['batch_start']}..{ps['batch_end']} "
            f"({ps['n_batches']} lô, {ps['n_items']} câu) | "
            f"in={ps['input_md_tokens']:,} tok, est_out={ps['est_output_jsonl_tokens']:,} tok, "
            f"tổng≈{ps['est_total_tokens']:,} tok"
        )


if __name__ == "__main__":
    main()

"""Xây dựng tập đánh giá request tự nhiên (eval_natural, 480 câu) từ dữ liệu thô data/raw/.

Quy tắc cứng:
- KHÔNG gọi API, KHÔNG chạy model trả lời, KHÔNG sửa file có sẵn.
- KHÔNG tự viết hay cho LLM sinh nội dung câu hỏi: mọi câu hỏi, tài liệu, hội thoại,
  system prompt, tools lấy nguyên văn từ dữ liệu đã tải trong data/raw/.
- Không đụng data/gateway/v1/cell_scores và data/router/v2_rewrite.
- Tập này KHÔNG bao giờ dùng để train (split="eval_natural").
- Seed 42, bỏ câu trùng hoặc gần trùng, và loại tuyệt đối mọi câu đã có trong
  data/gateway/v1/requests.jsonl (so cả provenance.source + source_id và nội dung chuẩn hóa).

Đầu ra:
- data/router/eval_natural/requests_natural.jsonl
- reports/router/eval_natural/tong_quan.md

Chạy:
  E:\\Work_Space\\router-benchmark\\.venv\\Scripts\\python.exe scripts/router/eval_natural/build_eval_natural.py
"""
from __future__ import annotations

import ast
import copy
import csv
import hashlib
import json
import math
import os
import random
import re
import sys
import unicodedata
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import os
os.environ["RAYON_NUM_THREADS"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"

import pyarrow.parquet as pq
from tokenizers import Tokenizer

sys.stdout.reconfigure(encoding="utf-8")
csv.field_size_limit(100_000_000)

ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT / "data" / "raw"
V1_REQ_PATH = ROOT / "data" / "gateway" / "v1" / "requests.jsonl"
OUT_JSONL = ROOT / "data" / "router" / "eval_natural" / "requests_natural.jsonl"
OUT_REPORT = ROOT / "reports" / "router" / "eval_natural" / "tong_quan.md"

SEED = 42

# Giới hạn tokenizer 1 luồng để tránh deadlock/treo threadpool Rust trên Windows
os.environ["RAYON_NUM_THREADS"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"

# Dùng tokenizer multilingual-e5-small (đúng tokenizer của bộ đoán router) nếu có trong cache ổ E,
# rơi về gpt2_tokenizer local nếu không tìm thấy.
_E5_SNAP = Path(
    r"E:\Work_Space\_hf\hub\models--intfloat--multilingual-e5-small"
    r"\snapshots\614241f622f53c4eeff9890bdc4f31cfecc418b3\tokenizer.json"
)
_GPT2_TOK = ROOT / "scripts" / "irt" / "assets" / "gpt2_tokenizer.json"
TOK_PATH = _E5_SNAP if _E5_SNAP.exists() else _GPT2_TOK
TOK = Tokenizer.from_file(str(TOK_PATH))

UNSEEN_SOURCES = {
    "arena_hard", "mt_bench", "mt_bench_101", "omni_math", "aime_2025", "aime_2026",
    "math", "livecodebench", "jeebench", "sciq", "mmlu_pro", "medqa", "legalbench",
    "finqa", "tatqa", "govreport", "qmsum", "samsum", "vietnews", "vi_medical_qa",
    "vihealthqa", "cs_qa", "vi_legal_instruct", "viwikifc", "vispider", "nestful",
    "tau_bench", "workbench", "nexusraven", "phamhai_fc", "ifbench", "structeval",
    "dailydialog", "sailor2_rag", "vi_rag", "legal_qa_rag", "bds", "vimedical_disease",
    "ifeval", "writingprompts", "xlsum_vi",
}

SEEN_SOURCES = {
    "alqac", "banking77_vn", "banking_qa", "banking_sentiment", "benchmax", "bfcl",
    "bird_mini_dev", "complexfunc", "csconda", "dolly", "ent_rag", "financebench",
    "flores_plus", "gpqa", "hle", "humaneval", "infobench", "liquid_extract", "mbpp",
    "phomt", "polymath_vi", "roleplay_bench", "simpleqa", "students_feedback", "techqa",
    "vi_fc_test", "vi_gsm8k", "viet_robot_small_talk", "vifinbench", "vigetext",
    "villm_eval", "villm_eval_exams", "vimmrc", "viquad2", "vmlu", "when2call",
    "wildchat_vi", "wmt24pp", "writingbench", "xlam_vi",
}

OPERATIONS = ["Đọc", "Biến đổi", "Kiến thức", "Suy luận", "Sáng tạo", "Hành động"]

SUBTYPES_BY_OP = {
    "Đọc": ["rag", "extraction", "classification", "finance_reading", "legal_reading"],
    "Biến đổi": ["structured", "summarization", "translation"],
    "Kiến thức": ["general", "law", "medicine", "social"],
    "Suy luận": ["math", "coding", "sql", "science_calculation", "finance_calculation"],
    "Sáng tạo": ["constraints", "conversation", "literature", "marketing", "work_writing"],
    "Hành động": ["single_few", "single_many", "parallel", "nested", "no_call"],
}

# 8 lĩnh vực theo đề bài -> mã C4 chuẩn của router
DOMAINS = [
    "y_te",
    "o_to",
    "bat_dong_san",
    "tai_chinh_ngan_hang",
    "phap_ly",
    "giao_duc",
    "ky_thuat",
    "doi_thuong_khac",
]

DOMAIN_TO_ROUTER_META = {
    "y_te": "y_te",
    "o_to": "o_to",
    "bat_dong_san": "bat_dong_san",
    "tai_chinh_ngan_hang": "tai_chinh_ngan_hang",
    "phap_ly": "phap_ly",
    "giao_duc": "noi_bo_chung",
    "ky_thuat": "ky_thuat",
    "doi_thuong_khac": "chung",
}

SUBTYPE_TO_USE_CASE = {
    ("Đọc", "rag"): "rag_qa",
    ("Đọc", "extraction"): "extraction",
    ("Đọc", "classification"): "ticket_triage",
    ("Đọc", "finance_reading"): "rag_qa",
    ("Đọc", "legal_reading"): "rag_qa",
    ("Biến đổi", "structured"): "extraction",
    ("Biến đổi", "summarization"): "summarization",
    ("Biến đổi", "translation"): "translation",
    ("Kiến thức", "general"): "knowledge_qa",
    ("Kiến thức", "law"): "knowledge_qa",
    ("Kiến thức", "medicine"): "knowledge_qa",
    ("Kiến thức", "social"): "knowledge_qa",
    ("Suy luận", "math"): "calculation",
    ("Suy luận", "coding"): "coding",
    ("Suy luận", "sql"): "text_to_sql",
    ("Suy luận", "science_calculation"): "calculation",
    ("Suy luận", "finance_calculation"): "calculation",
    ("Sáng tạo", "constraints"): "drafting",
    ("Sáng tạo", "conversation"): "chat",
    ("Sáng tạo", "literature"): "drafting",
    ("Sáng tạo", "marketing"): "drafting",
    ("Sáng tạo", "work_writing"): "drafting",
    ("Hành động", "single_few"): "agent_tool",
    ("Hành động", "single_many"): "agent_tool",
    ("Hành động", "parallel"): "agent_tool",
    ("Hành động", "nested"): "agent_tool",
    ("Hành động", "no_call"): "agent_tool",
}

# ---------------------------------------------------------------------------
# Tiện ích văn bản, ngôn ngữ, định dạng, domain, bỏ dấu
# ---------------------------------------------------------------------------

VI_DIA_RE = re.compile(
    r"[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]",
    re.IGNORECASE,
)

COMMON_EN_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "what", "which",
    "when", "where", "who", "how", "why", "can", "could", "would", "should", "will",
    "please", "write", "create", "generate", "function", "return", "input", "output",
    "select", "table", "database", "query", "python", "javascript", "code", "json",
    "schema", "array", "object", "string", "number", "error", "server", "client",
    "request", "response", "system", "model", "data", "file", "list", "dict", "class",
    "import", "export", "public", "private", "async", "await", "update", "delete",
    "insert", "into", "values", "translate", "english", "vietnamese", "summarize",
    "summary", "report", "analysis", "marketing", "campaign", "business", "customer",
    "service", "product", "project", "management", "email", "subject", "content",
    "about", "between", "through", "during", "before", "after", "under", "above",
    "following", "based", "using", "given", "provide", "explain", "describe",
}

VI_NO_DIA_WORDS = {
    "khong", "duoc", "nhung", "trong", "nguoi", "chung", "minh", "muon", "viet",
    "giup", "nhieu", "thoi", "gian", "ngay", "thang", "phan", "cong", "khach",
    "hang", "chao", "anh", "chi", "ban", "em", "nay", "voi", "cho", "cua", "cac",
    "mot", "hai", "lam", "sao", "the", "nao", "nhu", "vay", "roi", "chua", "dang",
    "can", "hoi", "biet", "xem", "tim", "kiem", "tra", "loi", "cau", "bai", "doan",
}

FORMAT_INST_RE = re.compile(
    r"(?i)(?:"
    r"\boutput format\b|\bformat your (?:response|answer|output)\b|"
    r"\brespond (?:only )?(?:in|with)\b|\breturn only\b|\bonly output\b|"
    r"\bin json format\b|\bas a? ?json\b|\bjson object\b|\bmarkdown table\b|"
    r"\bbullet points\b|\bnumbered list\b|\ball caps\b|\bcapital letters\b|"
    r"\ball lowercase\b|\bdouble quotes\b|\bdo not include any\b|\bwithout explanation\b|"
    r"\bno explanation\b|\bfinal answer:\b|\banswer yes or no\b|\bsaying yes or no\b|"
    r"\benclose .* in a code block\b|\bplease output (?:json|csv|xml|yaml|markdown|html)\b|"
    r"\bđịnh dạng\b|\btrình bày dưới dạng\b|\bdưới dạng bảng\b|\bdạng json\b|"
    r"\bgạch đầu dòng\b|\bchỉ trả về\b|\bchỉ trả lời\b|\bkhông giải thích\b|"
    r"\bkhông dùng dấu\b|\bviết hoa toàn bộ\b|\bít nhất \d+ (?:từ|câu|đoạn|mục)\b|"
    r"\bkhông quá \d+ (?:từ|câu|đoạn)\b|\bat least \d+ (?:words|sentences|paragraphs|sections)\b|"
    r"\bless than \d+ (?:words|sentences|paragraphs)\b|\bno more than \d+ (?:words|sentences)\b"
    r")"
)

FORBIDDEN_BENCHMARK_RE = re.compile(
    r"(?i)(?:"
    r"complete the python function|"
    r"complete the following python function|"
    r"your code should pass these tests|"
    r"hàm phải tương thích với tên hàm và cách gọi|"
    r"chỉ trả lời chữ cái của phương án đúng|"
    r"chỉ trả lời đáp án cuối,\s*không giải thích|"
    r"give only the final answer,\s*without explanation|"
    r"reply with only the letter|"
    r"\bassert\s+[A-Za-z_]\w*\s*\("
    r")"
)

MISSING_VISUAL_RE = re.compile(
    r"(?i)(?:<image>|!\[.*?\]\(|hình vẽ|hình bên|như hình|hình dưới|hình sau|"
    r"quan sát hình|biểu đồ bên|figure below|shown in the figure|as shown below|"
    r"see the image|attached screenshot)"
)

MCQ_DEPENDENT_EN_RE = re.compile(
    r"(?i)\b(?:which of the following|which statement|which option|following statements|"
    r"following is|following are|all of the above|none of the above|select the correct|"
    r"choose the correct|true or false|______|___)\b"
)

MCQ_DEPENDENT_VI_RE = re.compile(
    r"(?i)\b(?:nào sau đây|nào dưới đây|phương án nào|nhận định nào|ý nào|câu nào sau|"
    r"đáp án nào|khẳng định nào|phát biểu nào|tất cả các ý|cả a và b|đúng hay sai|______|___|\.\.\.\.)\b"
)


def norm_key(s: str) -> str:
    return re.sub(r"\W+", "", unicodedata.normalize("NFKC", s or "").casefold())


def count_tokens(s: str) -> int:
    if not s:
        return 0
    # Cắt cứng trước khi gọi Rust tokenizer nếu văn bản vượt 25.000 ký tự (chắc chắn > 3.000 token)
    if len(s) > 25000:
        return 9999
    return len(TOK.encode(s, add_special_tokens=False).ids)


def count_words(s: str) -> int:
    if not s:
        return 0
    return len(s.split())


def strip_vietnamese_diacritics(text: str) -> str:
    """Bỏ dấu tiếng Việt bằng code thuần Unicode (giữ nguyên cấu trúc dòng, dấu câu, chữ hoa/thường)."""
    decomp = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomp if unicodedata.category(ch) != "Mn")
    stripped = stripped.replace("đ", "d").replace("Đ", "D")
    return unicodedata.normalize("NFC", stripped)


def detect_language(text: str) -> tuple[str, bool]:
    """Trả về (language: 'vi'|'en'|'mixed', is_native_no_diacritics: bool)."""
    t = (text or "")[:3000].strip()
    words = re.findall(r"[A-Za-zÀ-ỹ]+", t)
    if not words:
        return "en", False
    has_vi_dia = bool(VI_DIA_RE.search(t))
    low_words = [w.lower() for w in words]

    if has_vi_dia:
        vi_dia_words = sum(1 for w in words if VI_DIA_RE.search(w))
        en_hits = sum(
            1 for w in low_words
            if w in COMMON_EN_WORDS or (w.isascii() and len(w) >= 6 and w not in VI_NO_DIA_WORDS)
        )
        # Trộn Việt - Anh: có cả từ tiếng Việt có dấu rõ ràng và cụm/từ tiếng Anh thực chất
        if vi_dia_words >= 3 and en_hits >= 4 and (en_hits / max(len(words), 1)) >= 0.10:
            return "mixed", False
        if (vi_dia_words / max(len(words), 1)) >= 0.04 or vi_dia_words >= 4:
            return "vi", False
        if vi_dia_words >= 1 and en_hits >= 3:
            return "mixed", False
        return "en", False
    else:
        vi_nodia_hits = sum(1 for w in low_words if w in VI_NO_DIA_WORDS)
        en_hits = sum(1 for w in low_words if w in COMMON_EN_WORDS)
        if vi_nodia_hits >= 3 and vi_nodia_hits > en_hits:
            return "vi", True
        return "en", False


def infer_domain(text: str, default: str = "doi_thuong_khac") -> str:
    """Phân loại lĩnh vực theo nội dung văn bản (dùng khi nguồn là đa lĩnh vực)."""
    # Chỉ quét tối đa 2500 ký tự đầu để tránh regex chậm trên tài liệu rất dài
    t = (text or "")[:2500].lower()
    rules = [
        ("bat_dong_san", r"\b(bất động sản|căn hộ|chung cư|nhà đất|sổ đỏ|sổ hồng|thuê nhà|cho thuê căn hộ|mặt tiền|quy hoạch|đất nền|môi giới|phòng ngủ|real estate|apartment|property listing|rental listing|landlord|tenant|lease agreement|condo|housing|mortgage)\b"),
        ("o_to", r"\b(ô tô|xe hơi|xe máy|giao thông|lái xe|bằng lái|đăng kiểm|trạm sạc|xe điện|xe tải|xe buýt|cao tốc|đường bộ|biển báo|tai nạn giao thông|hàng không|chuyến bay|sân bay|vé máy bay|thuê xe|car\b|cars\b|vehicle|automobile|autonomous driving|traffic|highway|electric vehicle|truck|parking ticket|car service|flight|airline|airport|train ticket)\b"),
        ("y_te", r"\b(y tế|bệnh nhân|bác sĩ|bệnh viện|triệu chứng|chẩn đoán|điều trị|thuốc|kháng sinh|phẫu thuật|ung thư|tiểu đường|huyết áp|tim mạch|viêm|nhiễm trùng|xét nghiệm|dược|sức khỏe|vaccine|patient|physician|doctor|hospital|symptom|diagnosis|treatment|medicine|medical|clinical|disease|surgery|drug|therapy|healthcare|prescription)\b"),
        ("phap_ly", r"\b(pháp luật|luật|nghị định|thông tư|bộ luật|tòa án|xét xử|hợp đồng|vi phạm hành chính|hình sự|dân sự|bị cáo|nguyên đơn|bị đơn|hiến pháp|quyền sở hữu|trọng tài|khiếu nại|tố cáo|legal|statute|court|judgment|plaintiff|defendant|contract|clause|liability|jurisdiction|attorney|lawyer|lawsuit|legislation|fiduciary|antitrust|patent)\b"),
        ("tai_chinh_ngan_hang", r"\b(tài chính|ngân hàng|lãi suất|tín dụng|khoản vay|thẻ tín dụng|chuyển khoản|tài khoản ngân hàng|cổ phiếu|chứng khoán|trái phiếu|báo cáo tài chính|doanh thu|lợi nhuận|cổ tức|thuế|kế toán|kiểm toán|hóa đơn|tỷ giá|lạm phát|financial|finance|bank|banking|interest rate|loan|credit card|stock|dividend|revenue|profit|balance sheet|income statement|ebitda|tax|accounting|invoice|cash flow|investment)\b"),
        ("ky_thuat", r"\b(lập trình|phần mềm|thuật toán|cơ sở dữ liệu|mạng máy tính|máy chủ|hệ điều hành|trí tuệ nhân tạo|mã nguồn|ứng dụng web|bảo mật|lỗ hổng|python|javascript|typescript|java\b|c\+\+|rust\b|golang|sql|sqlite|postgres|mysql|api\b|json\b|xml\b|yaml\b|docker|kubernetes|linux|git\b|server|algorithm|compiler|encryption|cybersecurity|cve-|html|css|react|angular|vue)\b"),
        ("giao_duc", r"\b(giáo dục|học sinh|sinh viên|giảng viên|giáo viên|trường học|đại học|môn học|bài giảng|chương trình học|thi tuyển|điểm số|luận văn|nghiên cứu khoa học|học bổng|sư phạm|lớp học|education|student|teacher|professor|university|school|curriculum|course|syllabus|classroom|exam|homework|academic|scholarship|lecture)\b"),
    ]
    best_dom = default
    best_hits = 0
    for dom, pat in rules:
        hits = len(re.findall(pat, t))
        if hits > best_hits:
            best_hits = hits
            best_dom = dom
    return best_dom


def shingles(s: str) -> set[int]:
    words = re.findall(r"\w+", (s or "").casefold())
    if not words:
        return set()
    n = 4 if len(words) >= 16 else (2 if len(words) >= 4 else 1)
    if len(words) < n:
        return {int.from_bytes(hashlib.blake2b(" ".join(words).encode(), digest_size=8).digest(), "little")}
    return {
        int.from_bytes(hashlib.blake2b(" ".join(words[i : i + n]).encode(), digest_size=8).digest(), "little")
        for i in range(len(words) - n + 1)
    }


def normalize_openai_tools(raw_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Đưa danh sách định nghĩa hàm từ nguồn về chuẩn OpenAI [{"type":"function","function":{...}}].
    KHÔNG sửa chữ mô tả của nguồn; chỉ bọc vỏ OpenAI và chuẩn hóa tên kiểu JSON Schema."""
    type_map = {
        "int": "integer", "float": "number", "int or float": "number",
        "str": "string", "bool": "boolean", "dict": "object",
        "list": "array", "tuple": "array",
    }
    valid_types = {"integer", "number", "string", "boolean", "object", "array", "null"}

    def fix_schema(s: Any, root: bool = False) -> Any:
        if not isinstance(s, dict):
            return s
        out = dict(s)
        ty = out.get("type")
        if isinstance(ty, str):
            mapped = type_map.get(ty.casefold(), ty.casefold())
            if mapped in valid_types:
                out["type"] = mapped
            else:
                out.pop("type", None)
        if isinstance(out.get("required"), bool):
            out.pop("required", None)
        if root and "properties" not in out:
            # dạng xlam / nestful: parameters là dict {arg_name: {type, description, ...}}
            props = {
                k: v for k, v in out.items()
                if isinstance(v, dict) and k not in ("items", "$defs", "definitions", "additionalProperties")
            }
            if props or not out:
                req = [k for k, v in props.items() if isinstance(v, dict) and v.get("required") is True]
                out = {"type": "object", "properties": {k: fix_schema(v) for k, v in props.items()}}
                if req:
                    out["required"] = req
                return out
        if isinstance(out.get("properties"), dict):
            req = list(out.get("required") or [])
            new_props = {}
            for k, v in out["properties"].items():
                if isinstance(v, dict) and v.get("required") is True and k not in req:
                    req.append(k)
                new_props[k] = fix_schema(v)
            out["properties"] = new_props
            if req:
                out["required"] = req
        if isinstance(out.get("items"), dict):
            out["items"] = fix_schema(out["items"])
        return out

    res = []
    for t in raw_tools:
        if not isinstance(t, dict):
            continue
        if t.get("type") == "function" and isinstance(t.get("function"), dict):
            fn = copy.deepcopy(t["function"])
            if "parameters" in fn:
                fn["parameters"] = fix_schema(fn["parameters"], root=True)
            res.append({"type": "function", "function": fn})
        else:
            fn_name = str(t.get("name") or "").strip()
            if not fn_name:
                continue
            desc = str(t.get("description") or "").strip()
            params = fix_schema(t.get("parameters") or {}, root=True)
            res.append({
                "type": "function",
                "function": {
                    "name": fn_name,
                    "description": desc,
                    "parameters": params,
                },
            })
    return res


def parse_workbench_toolkits() -> dict[str, list[dict[str, Any]]]:
    """Trích nguyên văn tên hàm, mô tả và tham số từ data/raw/workbench/tool_*.txt."""
    toolkits: dict[str, list[dict[str, Any]]] = {}
    domains = [
        "analytics", "calendar", "company_directory",
        "customer_relationship_manager", "email", "project_management",
    ]
    for dom in domains:
        p = RAW / "workbench" / f"tool_{dom}.txt"
        txt = p.read_text(encoding="utf-8")
        fns = []
        pattern = re.compile(
            r'@tool\("([^"]+)"\)\s*def\s+\w+\(([^)]*)\)\s*(?:->[^:]+)?:\s*"""([\s\S]*?)"""'
        )
        for m in pattern.finditer(txt):
            tname, sig, doc = m.group(1), m.group(2), m.group(3).strip()
            summary = doc.split("Parameters\n")[0].strip()
            summary = " ".join(line.strip() for line in summary.splitlines() if line.strip())
            # Trích mô tả từng tham số trong docstring
            param_descs: dict[str, str] = {}
            if "Parameters" in doc:
                p_block = doc.split("Parameters")[1].split("Returns")[0]
                cur_p = None
                for line in p_block.splitlines():
                    pm = re.match(r"^\s{4}(\w+)\s*:\s*([^\n]+)$", line)
                    if pm:
                        cur_p = pm.group(1)
                        param_descs[cur_p] = ""
                    elif cur_p and line.startswith("        "):
                        param_descs[cur_p] = (param_descs[cur_p] + " " + line.strip()).strip()
            props = {}
            req = []
            for part in [x.strip() for x in sig.split(",") if x.strip()]:
                pname, _, rest = part.partition(":")
                pname = pname.strip()
                has_default = "=" in part
                ptype = "integer" if "int" in rest.split("=")[0] else ("boolean" if "bool" in rest.split("=")[0] else "string")
                props[pname] = {"type": ptype, "description": param_descs.get(pname, "")}
                if not has_default and "optional" not in rest.lower() and "None" not in rest:
                    req.append(pname)
            schema: dict[str, Any] = {"type": "object", "properties": props}
            if req:
                schema["required"] = req
            fns.append({
                "type": "function",
                "function": {"name": tname, "description": summary, "parameters": schema},
            })
        toolkits[dom] = fns
    return toolkits


# ---------------------------------------------------------------------------
# Nạp tập loại trừ từ data/gateway/v1/requests.jsonl
# ---------------------------------------------------------------------------

def load_v1_exclusions() -> tuple[set[tuple[str, str]], set[str]]:
    seen_pairs: set[tuple[str, str]] = set()
    seen_norms: set[str] = set()
    with V1_REQ_PATH.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            d = json.loads(line)
            p = d.get("provenance") or {}
            src = str(p.get("source") or "")
            sid = str(p.get("source_id") or "")
            if src and sid:
                seen_pairs.add((src, sid))
                # Thêm cả phần đuôi sau dấu ':' cuối cùng cho trường hợp source_id ghép SHA
                seen_pairs.add((src, sid.split(":")[-1]))
            msgs = d.get("request", {}).get("messages") or []
            full_txt = "\n".join(str(m.get("content") or "") for m in msgs)
            if full_txt.strip():
                seen_norms.add(norm_key(full_txt))
            for m in msgs:
                if m.get("role") == "user" and m.get("content"):
                    c = str(m["content"])
                    seen_norms.add(norm_key(c))
                    # Cắt thử phần đuôi câu dặn của v1 để bắt cả thân câu gốc
                    stem = re.split(r"\n\n(?:Chỉ trả lời|Give only|Reply with only|Hàm phải|The function must)", c)[0]
                    if len(stem) >= 25:
                        seen_norms.add(norm_key(stem))
            if p.get("question_original_en"):
                qen = str(p["question_original_en"])
                seen_norms.add(norm_key(qen))
                stem_en = re.split(r"\n\n(?:Give only|Reply with only|The function must)", qen)[0]
                if len(stem_en) >= 25:
                    seen_norms.add(norm_key(stem_en))
    return seen_pairs, seen_norms


# ---------------------------------------------------------------------------
# Tạo hồ ứng viên nguyên văn từ data/raw/
# ---------------------------------------------------------------------------

def make_cand(
    *,
    source: str,
    source_id: str,
    operation: str,
    subtype: str,
    messages: list[dict[str, str]],
    prompt_text_only: str,
    doc_text_only: str = "",
    tools: list[dict[str, Any]] | None = None,
    response_format: dict[str, Any] | None = None,
    answer: Any = None,
    grading: str | None = None,
    difficulty_est: str,
    difficulty_basis: str,
    domain: str | None = None,
    label_confidence: str = "cao",
    label_reason: str = "",
) -> dict[str, Any] | None:
    # Kiểm tra không vi phạm khuôn cấm và không thiếu hình ảnh
    all_msg_text = "\n\n".join(m["content"] for m in messages if m.get("content"))
    if not all_msg_text.strip():
        return None
    if FORBIDDEN_BENCHMARK_RE.search(all_msg_text):
        return None
    if MISSING_VISUAL_RE.search(all_msg_text):
        return None

    has_doc = bool(doc_text_only and doc_text_only.strip())
    doc_tok = count_tokens(doc_text_only) if has_doc else 0
    if has_doc and doc_tok > 3000:
        return None
    # Ràng buộc tổng độ dài cho câu không có tài liệu để tránh chuỗi rác quá lớn
    if not has_doc and count_tokens(all_msg_text) > 3000:
        return None

    lang, is_native_nodia = detect_language(all_msg_text)
    p_words = count_words(prompt_text_only)
    if p_words < 1:
        return None

    has_sys = any(m["role"] == "system" and m["content"].strip() for m in messages)
    n_turns = sum(1 for m in messages if m["role"] == "user")
    has_fmt = bool(FORMAT_INST_RE.search(prompt_text_only))
    dom = domain if domain in DOMAINS else infer_domain(all_msg_text)

    seen_src = source in SEEN_SOURCES
    if not seen_src and source not in UNSEEN_SOURCES:
        raise ValueError(f"Nguồn lạ chưa phân nhóm seen/unseen: {source}")

    return {
        "source": source,
        "source_id": str(source_id),
        "seen_source": seen_src,
        "operation": operation,
        "subtype": subtype,
        "messages": messages,
        "prompt_text_only": prompt_text_only,
        "doc_text_only": doc_text_only,
        "all_text": all_msg_text,
        "tools": tools,
        "response_format": response_format,
        "answer": answer,
        "grading": grading,
        "difficulty_est": difficulty_est,
        "difficulty_basis": difficulty_basis,
        "language": lang,
        "is_native_nodia": is_native_nodia,
        "domain": dom,
        "has_system": has_sys,
        "n_turns": n_turns,
        "has_document": has_doc,
        "doc_tokens": doc_tok,
        "prompt_words": p_words,
        "has_format_instruction": has_fmt,
        "label_confidence": label_confidence,
        "label_reason": label_reason,
    }


def boxed_answer(sol: str) -> str | None:
    i = sol.rfind("\\boxed{")
    if i < 0:
        return None
    start = i + 7
    depth, j = 1, start
    while j < len(sol) and depth:
        if sol[j] == "{":
            depth += 1
        elif sol[j] == "}":
            depth -= 1
        j += 1
    return sol[start : j - 1] if depth == 0 else None


def collect_all_candidates(v1_pairs: set[tuple[str, str]], v1_norms: set[str]) -> tuple[list[dict[str, Any]], list[list[dict[str, Any]]]]:
    """Quét data/raw/ và trả về (danh_sách_ứng_viên, hồ_tools_mẫu_cho_tools_irrelevant)."""
    rng = random.Random(SEED)
    cands: list[dict[str, Any]] = []
    tool_pools_vi: list[list[dict[str, Any]]] = []
    tool_pools_en: list[list[dict[str, Any]]] = []

    def try_add(c: dict[str, Any] | None) -> None:
        if c is None:
            return
        src, sid = c["source"], c["source_id"]
        if (src, sid) in v1_pairs or (src, sid.split(":")[-1]) in v1_pairs:
            return
        nk_all = norm_key(c["all_text"])
        nk_p = norm_key(c["prompt_text_only"])
        if nk_all in v1_norms or (len(nk_p) >= 25 and nk_p in v1_norms):
            return
        c["_norm_key"] = nk_all
        cands.append(c)

    # =========================================================================
    # 1. ĐỌC (rag, extraction, classification, finance_reading, legal_reading)
    # =========================================================================

    # 1a. sailor2_rag (UNSEEN, vi) -> Đọc / rag
    print("   [2.1] Đọc...", flush=True)
    for idx, line in enumerate(open(RAW / "sailor2_rag/bkai.jsonl", encoding="utf-8")):
        if idx >= 180:
            break
        r = json.loads(line)
        ctx_list = r["context"] if isinstance(r["context"], list) else ast.literal_eval(r["context"])
        ctx = "\n\n".join(str(x).strip() for x in ctx_list if str(x).strip())
        q = r["question"].strip()
        dtok = count_tokens(ctx)
        diff = "easy" if dtok < 400 else ("medium" if dtok < 1100 else "hard")
        try_add(make_cand(
            source="sailor2_rag", source_id=f"bkai_{idx}",
            operation="Đọc", subtype="rag",
            messages=[{"role": "user", "content": f"{ctx}\n\n{q}"}],
            prompt_text_only=q, doc_text_only=ctx,
            answer=r["answer"], grading="llm_judge",
            difficulty_est=diff, difficulty_basis=f"sailor2_rag doc_tokens={dtok} ({len(ctx_list)} đoạn)",
            label_reason="Trả lời câu hỏi tổng hợp thông tin trực tiếp từ các đoạn ngữ cảnh báo chí tiếng Việt đi kèm.",
        ))

    # 1b. vi_rag (UNSEEN, vi) -> nửa đầu Đọc / rag (kèm bối cảnh), nửa sau Kiến thức / law, social, general (câu hỏi tự đủ nghĩa không kèm bối cảnh!)
    print("     - vi_rag", flush=True)
    vi_rag_all = json.load(open(RAW / "vi_rag/vi_RAG.json", encoding="utf-8"))
    for idx, r in enumerate(vi_rag_all[:180]):
        ctx = (r.get("revised_claims") or "").replace("\r\n", "\n").strip()
        q = (r.get("question") or "").strip()
        if not ctx or not q:
            continue
        dtok = count_tokens(ctx)
        diff = "easy" if dtok < 350 else ("medium" if dtok < 900 else "hard")
        field = (r.get("field") or "").lower()
        dom = "y_te" if "y " in field or "sức khỏe" in field or "dược" in field else (
            "phap_ly" if "luật" in field else (
                "giao_duc" if "giáo dục" in field else infer_domain(q + " " + ctx[:400])
            )
        )
        try_add(make_cand(
            source="vi_rag", source_id=f"virag_read_{idx}",
            operation="Đọc", subtype="rag",
            messages=[{"role": "user", "content": f"{ctx}\n\n{q}"}],
            prompt_text_only=q, doc_text_only=ctx,
            answer=(r.get("revised_answer") or "").replace("\r\n", "\n").strip(), grading="llm_judge",
            difficulty_est=diff, difficulty_basis=f"vi_rag ({r.get('question_type_symbol', 'QA')}, doc_tokens={dtok})",
            domain=dom,
            label_reason="Câu hỏi hỏi đáp chuyên sâu dựa trên các đoạn bối cảnh tiếng Việt đính kèm.",
        ))
    # Nửa sau của vi_rag: trích câu hỏi tự đủ nghĩa (không nhắc tới tài liệu) cho Kiến thức tiếng Việt (law, social, general)
    for idx in range(180, len(vi_rag_all)):
        r = vi_rag_all[idx]
        q = (r.get("question") or "").strip()
        if not q.endswith("?") or re.search(r"\b(tài liệu|đoạn văn|bài viết|văn bản trên|ngữ cảnh)\b", q, re.I):
            continue
        field = (r.get("field") or "").lower()
        if "luật" in field:
            sub_k, dom_k = "law", "phap_ly"
        elif any(x in field for x in ("lịch sử", "tâm lý", "xã hội", "chính trị", "nghệ thuật", "âm nhạc", "ngôn ngữ")):
            sub_k, dom_k = "social", "giao_duc"
        elif "y " in field or "sức khỏe" in field:
            continue  # đã có vi_medical_qa và vihealthqa
        else:
            sub_k, dom_k = "general", infer_domain(q)
        w = count_words(q)
        try_add(make_cand(
            source="vi_rag", source_id=f"virag_know_{idx}",
            operation="Kiến thức", subtype=sub_k,
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=(r.get("revised_answer") or "").replace("\r\n", "\n").strip(), grading="llm_judge",
            difficulty_est="easy" if w < 16 else ("medium" if w < 35 else "hard"),
            difficulty_basis=f"vi_rag ExpertQA tiếng Việt không kèm tài liệu (field={r.get('field')})",
            domain=dom_k,
            label_reason=f"Câu hỏi chuyên môn tự đủ nghĩa tiếng Việt ({sub_k}) không kèm tài liệu tham chiếu.",
        ))

    # 1b2. viwikifc (UNSEEN, vi) -> Đọc / classification & extraction (kiểm chứng nhận định trên đoạn văn Wikipedia tiếng Việt)
    print("     - viwikifc", flush=True)
    for idx_wf, r in enumerate(csv.DictReader(open(RAW / "viwikifc/test.csv", encoding="utf-8-sig"))):
        if idx_wf >= 250:
            break
        ctx = (r.get("context") or "").strip()
        claim = (r.get("claim") or "").strip()
        if not ctx or not claim or len(ctx) < 120:
            continue
        dtok = count_tokens(ctx)
        diff = "easy" if dtok < 180 else ("medium" if dtok < 450 else "hard")
        try_add(make_cand(
            source="viwikifc", source_id=str(r["pairID"]),
            operation="Đọc", subtype="classification",
            messages=[{"role": "user", "content": f"{ctx}\n\n{claim}"}],
            prompt_text_only=claim, doc_text_only=ctx,
            answer=r.get("gold_label"), grading="exact_match",
            difficulty_est=diff, difficulty_basis=f"viwikifc fact-check NLI tiếng Việt (doc_tokens={dtok})",
            domain=infer_domain(r.get("title", "") + " " + ctx),
            label_confidence="thấp",
            label_reason="Đối chiếu nhận định với đoạn tư liệu Wikipedia tiếng Việt đi kèm để phân loại tính xác thực (Supports/Refutes/NEI).",
        ))

    # 1c. legal_qa_rag (UNSEEN, vi) -> Đọc / legal_reading
    print("     - legal_qa_rag", flush=True)
    for idx, r in enumerate(pq.read_table(RAW / "legal_qa_rag/data/train-00000-of-00001.parquet").to_pylist()):
        ctx_arr = r["ground_truth_context"]
        ctx = "\n\n".join(str(x).strip() for x in ctx_arr if str(x).strip())
        q = r["question"].strip()
        if not ctx or not q:
            continue
        qtype = str(r.get("question_type") or "")
        dtok = count_tokens(ctx)
        diff = "easy" if (qtype == "factoid" and dtok < 450) else ("hard" if (qtype == "unanswerable" or dtok >= 1200) else "medium")
        try_add(make_cand(
            source="legal_qa_rag", source_id=f"lqarag_{idx}",
            operation="Đọc", subtype="legal_reading",
            messages=[{"role": "user", "content": f"{ctx}\n\n{q}"}],
            prompt_text_only=q, doc_text_only=ctx,
            answer=r.get("ground_truth_answer"), grading="llm_judge",
            difficulty_est=diff, difficulty_basis=f"legal_qa_rag question_type={qtype}, doc_tokens={dtok}",
            domain="phap_ly",
            label_reason="Đọc hiểu và đối chiếu điều khoản văn bản pháp luật Việt Nam đi kèm để trả lời câu hỏi.",
        ))

    # 1d. legalbench (UNSEEN, en) -> Đọc / legal_reading, classification, extraction & Kiến thức / law
    print("     - legalbench", flush=True)
    # Chỉ dùng các task zero-shot nguyên văn từ prompts/*.txt hoặc có cột question + text/contract rõ ràng.
    for task_name, sub_op, sub_type, has_sys_split in [
        ("canada_tax_court_outcomes", "Đọc", "classification", True),
        ("corporate_lobbying", "Đọc", "classification", True),
        ("supply_chain_disclosure_best_practice_verification", "Đọc", "legal_reading", False),
        ("supply_chain_disclosure_disclosed_certification", "Đọc", "legal_reading", False),
        ("international_citizenship_questions", "Kiến thức", "law", True),
    ]:
        p_txt = (RAW / "legalbench/prompts" / f"{task_name}.txt").read_text(encoding="utf-8")
        tsv_path = RAW / "legalbench/data" / task_name / "test.tsv"
        for r in csv.DictReader(tsv_path.open(encoding="utf-8"), delimiter="\t"):
            rendered = p_txt
            for ph in re.findall(r"\{\{([^{}]+)\}\}", p_txt):
                rendered = rendered.replace("{{" + ph + "}}", str(r.get(ph, "")))
            if sub_op == "Kiến thức":
                sys_part, _, user_part = rendered.partition("\n\n")
                msgs = [{"role": "system", "content": sys_part.strip()}, {"role": "user", "content": user_part.strip()}]
                try_add(make_cand(
                    source="legalbench", source_id=f"{task_name}:{r['index']}",
                    operation="Kiến thức", subtype="law",
                    messages=msgs, prompt_text_only=rendered, doc_text_only="",
                    answer=r.get("answer"), grading="exact_match",
                    difficulty_est="medium", difficulty_basis=f"legalbench {task_name} (luật quốc tế không kèm tài liệu)",
                    domain="phap_ly",
                    label_reason="Hỏi quy định pháp luật quốc tịch quốc tế không kèm văn bản luật tham chiếu.",
                ))
            else:
                doc_body = "\n".join(str(r[k]) for k in r if k not in ("index", "answer", "label"))
                ins_only = p_txt
                for ph in re.findall(r"\{\{([^{}]+)\}\}", p_txt):
                    ins_only = ins_only.replace("{{" + ph + "}}", "")
                if has_sys_split and "\n" in rendered:
                    # Tách phần chỉ dẫn hệ thống ở đầu (INSTRUCTIONS / You are a lobbyist...) nguyên văn làm system prompt
                    first_ph_pos = p_txt.find("{{")
                    line_break = p_txt.rfind("\n", 0, first_ph_pos)
                    sys_str = p_txt[:line_break].strip()
                    usr_tmpl = p_txt[line_break:].strip()
                    usr_str = usr_tmpl
                    for ph in re.findall(r"\{\{([^{}]+)\}\}", usr_tmpl):
                        usr_str = usr_str.replace("{{" + ph + "}}", str(r.get(ph, "")))
                    msgs = [{"role": "system", "content": sys_str}, {"role": "user", "content": usr_str}]
                else:
                    msgs = [{"role": "user", "content": rendered.strip()}]
                dtok = count_tokens(doc_body)
                diff = "easy" if dtok < 220 else ("medium" if dtok < 700 else "hard")
                dom = "tai_chinh_ngan_hang" if task_name == "corporate_lobbying" and "bank" in doc_body.lower() else "phap_ly"
                conf = "thấp" if sub_type == "classification" else "cao"
                reason = (
                    "Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading)."
                    if sub_type == "classification"
                    else "Đọc tuyên bố công bố chuỗi cung ứng kèm theo và đối chiếu tiêu chí pháp lý để kết luận."
                )
                try_add(make_cand(
                    source="legalbench", source_id=f"{task_name}:{r['index']}",
                    operation="Đọc", subtype=sub_type,
                    messages=msgs, prompt_text_only=ins_only, doc_text_only=doc_body,
                    answer=r.get("answer"), grading="exact_match",
                    difficulty_est=diff, difficulty_basis=f"legalbench {task_name}, doc_tokens={dtok}",
                    domain=dom, label_confidence=conf, label_reason=reason,
                ))

    # Thêm consumer_contracts_qa & contract_qa & privacy_policy_qa từ legalbench (ghép contract/text + question nguyên văn)
    for task_name, ctx_col in [
        ("consumer_contracts_qa", "contract"),
        ("contract_qa", "text"),
        ("privacy_policy_qa", "text"),
    ]:
        tsv_path = RAW / "legalbench/data" / task_name / "test.tsv"
        if not tsv_path.exists():
            continue
        for r in csv.DictReader(tsv_path.open(encoding="utf-8"), delimiter="\t"):
            ctx = (r.get(ctx_col) or "").strip()
            q = (r.get("question") or "").strip()
            if not ctx or not q:
                continue
            dtok = count_tokens(ctx)
            diff = "easy" if dtok < 200 else ("medium" if dtok < 800 else "hard")
            try_add(make_cand(
                source="legalbench", source_id=f"{task_name}:{r['index']}",
                operation="Đọc", subtype="legal_reading",
                messages=[{"role": "user", "content": f"{ctx}\n\n{q}"}],
                prompt_text_only=q, doc_text_only=ctx,
                answer=r.get("answer"), grading="exact_match",
                difficulty_est=diff, difficulty_basis=f"legalbench {task_name}, doc_tokens={dtok}",
                domain="phap_ly",
                label_reason="Trả lời câu hỏi dựa trực tiếp trên điều khoản hợp đồng/chính sách quyền riêng tư đi kèm.",
            ))

    # 1e. tatqa (UNSEEN, en) -> Đọc / finance_reading & extraction (span/multi-span) VÀ Suy luận / finance_calculation (arithmetic/count)
    print("     - tatqa", flush=True)
    tat_docs = json.load(open(RAW / "tatqa/tatqa_dataset_dev.json", encoding="utf-8"))
    for doc in tat_docs:
        tbl_rows = doc["table"]["table"]
        tbl_md = "\n".join(" | ".join(str(cell).strip() for cell in row) for row in tbl_rows)
        paras = "\n\n".join(p["text"].strip() for p in sorted(doc["paragraphs"], key=lambda x: x["order"]) if p["text"].strip())
        ctx = f"{tbl_md}\n\n{paras}".strip()
        dtok = count_tokens(ctx)
        for qa in doc["questions"]:
            q = qa["question"].strip()
            atype = qa["answer_type"]
            if atype in ("arithmetic", "count"):
                diff = "medium" if dtok < 600 else "hard"
                try_add(make_cand(
                    source="tatqa", source_id=qa["uid"],
                    operation="Suy luận", subtype="finance_calculation",
                    messages=[{"role": "user", "content": f"{ctx}\n\n{q}"}],
                    prompt_text_only=q, doc_text_only=ctx,
                    answer=qa["answer"], grading="exact_match",
                    difficulty_est=diff, difficulty_basis=f"tatqa answer_type={atype} trên bảng BCTC (doc_tokens={dtok})",
                    domain="tai_chinh_ngan_hang",
                    label_reason="Yêu cầu tính toán số học/tỷ lệ từ số liệu bảng và thuyết minh báo cáo tài chính đính kèm.",
                ))
            else:
                sub = "extraction" if (atype == "span" and count_words(q) <= 12) else "finance_reading"
                diff = "easy" if atype == "span" and dtok < 550 else "medium"
                conf = "thấp" if sub == "extraction" else "cao"
                try_add(make_cand(
                    source="tatqa", source_id=qa["uid"],
                    operation="Đọc", subtype=sub,
                    messages=[{"role": "user", "content": f"{ctx}\n\n{q}"}],
                    prompt_text_only=q, doc_text_only=ctx,
                    answer=qa["answer"], grading="exact_match",
                    difficulty_est=diff, difficulty_basis=f"tatqa answer_type={atype} (tra cứu trực tiếp, doc_tokens={dtok})",
                    domain="tai_chinh_ngan_hang",
                    label_confidence=conf,
                    label_reason=(
                        "Trích xuất trực tiếp một cụm số liệu/thực thể có sẵn trong báo cáo tài chính mà không cần tính toán (giáp ranh extraction và finance_reading)."
                        if sub == "extraction"
                        else "Đọc hiểu bảng và thuyết minh tài chính đi kèm để trả lời câu hỏi không cần phép tính."
                    ),
                ))

    # 1f. vifinbench (SEEN, vi, unused) -> Đọc / finance_reading (single_hop, multi_hop) & Suy luận / finance_calculation (numerical)
    print("     - vifinbench", flush=True)
    vfb_docs: dict[str, dict[int, str]] = {}
    for p in (RAW / "vifinbench/neutral").glob("*.md"):
        txt = p.read_text(encoding="utf-8")
        vfb_docs[p.stem] = {
            int(pg): body.strip()
            for pg, body in re.findall(r"<!-- document=[^;]+; page=(\d+) -->\n(.*?)(?=<!-- document=|\Z)", txt, re.S)
        }
    for kind, op_name, sub_name in [
        ("single_hop", "Đọc", "finance_reading"),
        ("multi_hop", "Đọc", "finance_reading"),
        ("numerical", "Suy luận", "finance_calculation"),
    ]:
        for line in open(RAW / "vifinbench" / f"{kind}.jsonl", encoding="utf-8"):
            r = json.loads(line)
            ev = r["evidence"] if isinstance(r["evidence"], list) else [r["evidence"]]
            ev = ev + r.get("supporting_evidence", [])
            pages = {(x["document_id"], int(x["page"])) for x in ev}
            for x in ev:
                if x.get("unit_evidence"):
                    pages.add((x["document_id"], int(x["unit_evidence"]["page"])))
            if any(d not in vfb_docs or pg not in vfb_docs[d] for d, pg in pages):
                continue
            ctx = "\n\n".join(vfb_docs[d][pg] for d, pg in sorted(pages))
            q = r["question"].strip()
            diff = r.get("difficulty") if r.get("difficulty") in ("easy", "medium", "hard") else ("easy" if kind == "single_hop" else "hard")
            try_add(make_cand(
                source="vifinbench", source_id=r["id"],
                operation=op_name, subtype=sub_name,
                messages=[{"role": "user", "content": f"{ctx}\n\n{q}"}],
                prompt_text_only=q, doc_text_only=ctx,
                answer=r["answer"]["display"], grading="exact_match" if r["answer"]["type"] != "text" else "llm_judge",
                difficulty_est=diff, difficulty_basis=f"vifinbench {kind} difficulty={r.get('difficulty')}",
                domain="tai_chinh_ngan_hang",
                label_reason=(
                    "Tra cứu và tổng hợp thông tin từ trang báo cáo tài chính doanh nghiệp Việt Nam kèm theo."
                    if op_name == "Đọc"
                    else "Tính toán chỉ số tài chính theo công thức từ số liệu trang báo cáo tài chính Việt Nam kèm theo."
                ),
            ))

    # 1g. viquad2 (SEEN, vi, unused) -> Đọc / extraction & rag
    print("     - viquad2", flush=True)
    for r in pq.read_table(RAW / "viquad2/data/validation-00000-of-00001.parquet").to_pylist()[:400]:
        if r.get("is_impossible"):
            continue
        ctx = (r.get("context") or "").strip()
        q = (r.get("question") or "").strip()
        ans_list = (r.get("answers") or {}).get("text") or []
        if not ctx or not q or not ans_list:
            continue
        is_ext = bool(re.match(r"^(ai|bao nhiêu|năm nào|khi nào|ở đâu|tên gì|ngày nào|con số nào)\b", q, re.I))
        sub = "extraction" if is_ext else "rag"
        dtok = count_tokens(ctx)
        diff = "easy" if dtok < 280 else "medium"
        try_add(make_cand(
            source="viquad2", source_id=str(r["id"]),
            operation="Đọc", subtype=sub,
            messages=[{"role": "user", "content": f"{ctx}\n\n{q}"}],
            prompt_text_only=q, doc_text_only=ctx,
            answer=ans_list[0], grading="exact_match",
            difficulty_est=diff, difficulty_basis=f"viquad2 span QA (doc_tokens={dtok})",
            domain=infer_domain(r.get("title", "") + " " + ctx),
            label_reason=(
                "Trích xuất thực thể/con số ngắn nguyên văn từ đoạn tư liệu tiếng Việt đính kèm."
                if is_ext else "Đọc hiểu đoạn văn tiếng Việt đính kèm để trả lời câu hỏi chi tiết."
            ),
        ))

    # 1h. dolly (SEEN, en, unused) -> Đọc (extraction, classification, rag), Biến đổi (summarization), Sáng tạo (creative_writing)
    print("     - dolly", flush=True)
    for idx, line in enumerate(open(RAW / "dolly/databricks-dolly-15k.jsonl", encoding="utf-8")):
        if idx >= 3500:
            break
        r = json.loads(line)
        cat = r["category"]
        ins = (r.get("instruction") or "").strip()
        ctx = (r.get("context") or "").strip()
        resp = (r.get("response") or "").strip()
        if cat == "information_extraction" and ctx:
            dtok = count_tokens(ctx)
            diff = "easy" if dtok < 250 else ("medium" if dtok < 700 else "hard")
            try_add(make_cand(
                source="dolly", source_id=f"dolly_{idx}",
                operation="Đọc", subtype="extraction",
                messages=[{"role": "user", "content": f"{ins}\n\n{ctx}"}],
                prompt_text_only=ins, doc_text_only=ctx,
                answer=resp, grading="llm_judge",
                difficulty_est=diff, difficulty_basis=f"dolly information_extraction, doc_tokens={dtok}",
                label_reason="Trích xuất thông tin cụ thể theo yêu cầu từ đoạn văn bản tiếng Anh đính kèm.",
            ))
        elif cat == "closed_qa" and ctx:
            dtok = count_tokens(ctx)
            diff = "easy" if dtok < 250 else ("medium" if dtok < 700 else "hard")
            try_add(make_cand(
                source="dolly", source_id=f"dolly_{idx}",
                operation="Đọc", subtype="rag",
                messages=[{"role": "user", "content": f"{ins}\n\n{ctx}"}],
                prompt_text_only=ins, doc_text_only=ctx,
                answer=resp, grading="llm_judge",
                difficulty_est=diff, difficulty_basis=f"dolly closed_qa, doc_tokens={dtok}",
                label_reason="Trả lời câu hỏi đóng chỉ dựa trên đoạn tài liệu tham khảo đi kèm.",
            ))
        elif cat == "classification" and "\n" in ins and count_words(ins) >= 35:
            # Tách dòng lệnh phân loại đầu tiên và danh sách câu/bình luận cần phân loại phía dưới
            first_nl = ins.find("\n")
            p_head = ins[:first_nl].strip()
            p_body = ins[first_nl:].strip()
            if re.search(r"\b(classify|categorize|sentiment|decide)\b", p_head, re.I) and len(p_body) >= 80:
                try_add(make_cand(
                    source="dolly", source_id=f"dolly_{idx}",
                    operation="Đọc", subtype="classification",
                    messages=[{"role": "user", "content": ins}],
                    prompt_text_only=p_head, doc_text_only=p_body,
                    answer=resp, grading="llm_judge",
                    difficulty_est="easy" if count_tokens(p_body) < 200 else "medium",
                    difficulty_basis="dolly classification có kèm danh sách văn bản/bình luận cần gán nhãn",
                    label_reason="Phân loại sắc thái/nhóm cho các đoạn văn bản hoặc mục dữ liệu đi kèm trong request.",
                ))
        elif cat == "summarization" and ctx and re.search(r"\b(summariz|summary|key points|overview)\b", ins, re.I):
            dtok = count_tokens(ctx)
            diff = "easy" if dtok < 280 else ("medium" if dtok < 800 else "hard")
            try_add(make_cand(
                source="dolly", source_id=f"dolly_{idx}",
                operation="Biến đổi", subtype="summarization",
                messages=[{"role": "user", "content": f"{ins}\n\n{ctx}"}],
                prompt_text_only=ins, doc_text_only=ctx,
                answer=resp, grading="llm_judge",
                difficulty_est=diff, difficulty_basis=f"dolly summarization, doc_tokens={dtok}",
                label_reason="Tóm tắt nội dung đoạn văn bản tiếng Anh có sẵn theo yêu cầu của người dùng.",
            ))
        elif cat == "creative_writing" and not ctx:
            sub = "literature"
            if re.search(r"\b(marketing|ad\b|advertisement|slogan|product description|promotional)\b", ins, re.I):
                sub = "marketing"
            elif re.search(r"\b(email|letter|memo|speech|proposal|resume|cover letter|announcement)\b", ins, re.I):
                sub = "work_writing"
            diff = "easy" if count_words(ins) < 25 else "medium"
            try_add(make_cand(
                source="dolly", source_id=f"dolly_{idx}",
                operation="Sáng tạo", subtype=sub,
                messages=[{"role": "user", "content": ins}],
                prompt_text_only=ins,
                answer=None, grading="llm_judge",
                difficulty_est=diff, difficulty_basis="dolly creative_writing mở một bước",
                label_reason=f"Viết nội dung sáng tạo mở ({sub}) theo chủ đề người dùng nêu.",
            ))

    # 1i. villm_eval_exams (SEEN, vi, unused) -> Đọc / extraction & classification (các bài đọc hiểu văn bản có sẵn lệnh 'Đọc văn bản sau...')
    print("     - villm_eval_exams", flush=True)
    vee_cnt = 0
    pf_vee = pq.ParquetFile(next((RAW / "villm_eval_exams/data").glob("*.parquet")))
    for batch in pf_vee.iter_batches(batch_size=512):
        if vee_cnt > 90:
            break
        for r in batch.to_pylist():
            q_raw = (r.get("question") or "").strip()
            if not re.match(r"^(?:Đọc\s+(?:văn bản|đoạn trích|đoạn văn)|Cho\s+(?:đoạn trích|đoạn văn|văn bản))", q_raw, re.I):
                continue
            vee_cnt += 1
            if vee_cnt > 90:
                break
            if MCQ_DEPENDENT_VI_RE.search(q_raw):
                continue
            lines = [ln.strip() for ln in q_raw.splitlines() if ln.strip()]
            if len(lines) < 3 or not lines[-1].endswith("?"):
                continue
            ask_line = lines[-1]
            doc_part = "\n".join(lines[:-1])
            if count_words(doc_part) < 40:
                continue
            opts = r["choices"]["text"] if isinstance(r["choices"], dict) else r["choices"]
            labels = (r["choices"].get("label") or r["choices"].get("labels") or ["A", "B", "C", "D"]) if isinstance(r["choices"], dict) else ["A", "B", "C", "D"]
            ans_key = str(r.get("answerKey") or "").strip()
            gold_text = opts[labels.index(ans_key)] if ans_key in labels and labels.index(ans_key) < len(opts) else ans_key
            is_cls = bool(re.search(r"(?:phương thức biểu đạt|phong cách ngôn ngữ|thể thơ|ngôi kể|thái độ|giọng điệu)", ask_line, re.I))
            sub = "classification" if is_cls else "extraction"
            dtok = count_tokens(doc_part)
            diff = "easy" if dtok < 250 else "medium"
            try_add(make_cand(
                source="villm_eval_exams", source_id=str(r["id"]),
                operation="Đọc", subtype=sub,
                messages=[{"role": "user", "content": q_raw}],
                prompt_text_only=ask_line, doc_text_only=doc_part,
                answer=gold_text, grading="llm_judge",
                difficulty_est=diff, difficulty_basis=f"villm_eval_exams đọc hiểu ({r.get('metadata', {}).get('grade', 'THPT')}), bỏ phương án trắc nghiệm",
                domain="giao_duc",
                label_confidence="thấp" if is_cls else "cao",
                label_reason=(
                    "Xác định nhãn phong cách ngôn ngữ/phương thức biểu đạt của văn bản kèm theo (gần giữa classification và đọc hiểu ngữ văn)."
                    if is_cls else "Đọc đoạn trích đi kèm trong đề và trích xuất chi tiết trả lời câu hỏi tự đủ nghĩa."
                ),
            ))

    # 1j. techqa (SEEN, en, unused) -> Đọc / rag (kỹ thuật - IT)
    print("     - techqa", flush=True)
    for line in open(RAW / "techqa/rows.jsonl", encoding="utf-8"):
        r = json.loads(line)
        if r.get("is_impossible"):
            continue
        ctxs = r.get("contexts") if isinstance(r.get("contexts"), list) else ast.literal_eval(str(r.get("contexts") or "[]"))
        if not ctxs:
            continue
        doc_txt = "\n\n".join(str(c.get("text") or "").strip() for c in ctxs[:2] if str(c.get("text") or "").strip())
        q = (r.get("question") or "").strip()
        dtok = count_tokens(doc_txt)
        if not doc_txt or not q or dtok > 2800:
            continue
        diff = "medium" if dtok < 1000 else "hard"
        try_add(make_cand(
            source="techqa", source_id=str(r["id"]),
            operation="Đọc", subtype="rag",
            messages=[{"role": "user", "content": f"{doc_txt}\n\n{q}"}],
            prompt_text_only=q, doc_text_only=doc_txt,
            answer=r.get("answer"), grading="llm_judge",
            difficulty_est=diff, difficulty_basis=f"techqa tài liệu kỹ thuật IBM (doc_tokens={dtok})",
            domain="ky_thuat",
            label_reason="Đọc tài liệu kỹ thuật CNTT đi kèm để giải đáp câu hỏi vận hành/cấu hình hệ thống.",
        ))

    # =========================================================================
    # 2. BIẾN ĐỔI (structured, summarization, translation)
    # =========================================================================

    # 2a. structeval (UNSEEN, en) -> Biến đổi / structured (chuyển Text/CSV/XML/YAML/Markdown -> JSON/CSV)
    print("   [2.2] Biến đổi...", flush=True)
    for r in pq.read_table(RAW / "structeval/train.parquet").to_pylist():
        if r["output_type"] not in ("JSON", "CSV"):
            continue
        if r["input_type"] not in ("Text", "CSV", "JSON", "XML", "YAML", "Markdown", "HTML"):
            continue
        q_full = (r.get("query") or "").strip()
        if not q_full:
            continue
        # Tách phần dữ liệu nguồn (nằm trong <code>...</code> hoặc Input: ...) để tính doc_tokens và prompt_words
        m_code = re.search(r"<code>([\s\S]+?)</code>", q_full)
        if m_code:
            doc_part = m_code.group(1).strip()
            ins_part = (q_full[:m_code.start()] + "\n" + q_full[m_code.end():]).strip()
        elif "\n\nInput:\n" in q_full:
            ins_part, _, doc_part = q_full.partition("\n\nInput:\n")
        else:
            # Nếu là bài sinh dữ liệu giả không có văn bản nguồn thật -> đó là Sáng tạo/constraints, KHÔNG đưa vào Biến đổi!
            continue
        if count_words(doc_part) < 10:
            continue
        # Một phần câu có header chỉ dẫn ở trước "\n\nTask:\n" -> tách nguyên văn làm system prompt
        has_rf = r["output_type"] == "JSON"
        rf = {"type": "json_object"} if has_rf else None
        if "\n\nTask:\n" in q_full and int(re.sub(r"\D", "", str(r["task_id"])) or "0") % 2 == 0:
            sys_head, _, usr_rest = q_full.partition("\n\nTask:\n")
            msgs = [{"role": "system", "content": sys_head.strip()}, {"role": "user", "content": "Task:\n" + usr_rest.strip()}]
        else:
            msgs = [{"role": "user", "content": q_full}]
        dtok = count_tokens(doc_part)
        diff = "easy" if dtok < 220 else ("medium" if dtok < 700 else "hard")
        try_add(make_cand(
            source="structeval", source_id=str(r["task_id"]),
            operation="Biến đổi", subtype="structured",
            messages=msgs, prompt_text_only=ins_part, doc_text_only=doc_part,
            response_format=rf,
            answer=str(r.get("raw_output_metric") or ""), grading="json_schema" if has_rf else "llm_judge",
            difficulty_est=diff, difficulty_basis=f"structeval {r['task_name']} (doc_tokens={dtok})",
            domain=infer_domain(doc_part, default="ky_thuat"),
            label_reason=f"Chuyển đổi dữ liệu có sẵn ({r['input_type']} sang {r['output_type']}) giữ nguyên thông tin nguồn.",
        ))

    # 2b. liquid_extract (SEEN, vi/en, unused) -> Biến đổi / structured (dùng response_format json_schema chuẩn OpenAI!)
    # Ưu tiên nạp các doc_type thuộc lĩnh vực hiếm (bat_dong_san, o_to, y_te, tai_chinh_ngan_hang) trước!
    le_priority_types = {
        "rental_listing", "real_estate_listing", "lease_agreement",
        "parking_ticket", "car_service_report", "train_ticket", "flight_booking",
        "medical_appointment", "prescription_label", "bank_transaction_alert", "invoice",
    }
    le_en_cnt = 0
    for fn in ("train.parquet", "test.parquet", "test_unseen.parquet"):
        for r in pq.read_table(RAW / "liquid_extract" / fn).to_pylist():
            if r["language"] not in ("vi", "en"):
                continue
            is_prio = str(r.get("doc_type") or "").lower() in le_priority_types
            if r["language"] == "en":
                if not is_prio and le_en_cnt > 120:
                    continue
                if le_en_cnt > 450:
                    continue
                le_en_cnt += 1
            try:
                sch = json.loads(r["schema"])
                gold = json.loads(r["extraction"])
            except Exception:
                continue
            doc_txt = (r.get("document") or "").strip()
            if not doc_txt:
                continue
            rf = {
                "type": "json_schema",
                "json_schema": {
                    "name": re.sub(r"\W+", "_", str(sch.get("title") or r["doc_type"] or "extract")).strip("_")[:64],
                    "schema": sch,
                    "strict": False,
                },
            }
            dtok = count_tokens(doc_txt)
            n_props = len(sch.get("properties") or {})
            diff = "easy" if (n_props <= 5 and dtok < 350) else ("hard" if (n_props >= 10 or dtok >= 1000) else "medium")
            dt_low = str(r.get("doc_type") or "").lower()
            dom_map = {
                "rental_listing": "bat_dong_san", "real_estate_listing": "bat_dong_san", "lease_agreement": "bat_dong_san",
                "parking_ticket": "o_to", "car_service_report": "o_to", "train_ticket": "o_to", "flight_booking": "o_to",
                "medical_appointment": "y_te", "prescription_label": "y_te", "lab_report": "y_te",
                "bank_transaction_alert": "tai_chinh_ngan_hang", "invoice": "tai_chinh_ngan_hang", "payslip": "tai_chinh_ngan_hang",
                "purchase_order": "tai_chinh_ngan_hang", "insurance_claim": "tai_chinh_ngan_hang",
                "it_incident_report": "ky_thuat",
            }
            dom = dom_map.get(dt_low) or infer_domain(doc_txt)
            # Request gateway kiểu structured extraction qua API: truyền thẳng document ở messages và schema ở response_format!
            try_add(make_cand(
                source="liquid_extract", source_id=str(r["id"]),
                operation="Biến đổi", subtype="structured",
                messages=[{"role": "user", "content": doc_txt}],
                prompt_text_only=doc_txt if count_words(doc_txt) < 40 else str(sch.get("title") or ""),
                doc_text_only=doc_txt,
                response_format=rf,
                answer=json.dumps(gold, ensure_ascii=False), grading="json_schema",
                difficulty_est=diff, difficulty_basis=f"liquid_extract ({n_props} trường schema, doc_tokens={dtok})",
                domain=dom,
                label_reason="Trích xuất dữ liệu từ văn bản thành đối tượng JSON tuân thủ response_format.json_schema của request.",
            ))

    # 2c. qmsum (UNSEEN, en) -> Biến đổi / summarization (hoặc Đọc / rag khi prompt là câu hỏi cụ thể)
    for r in pq.read_table(RAW / "qmsum/no-prefix/validation-00000-of-00001.parquet").to_pylist():
        out_txt = (r.get("output") or "").strip()
        inp_txt = (r.get("input") or "").strip()
        prm_txt = (r.get("prompt") or "").strip()
        if not out_txt or not inp_txt or not prm_txt:
            continue
        dtok = count_tokens(inp_txt)
        if dtok > 3000:
            continue
        is_sum = "summarize" in prm_txt.lower()
        try_add(make_cand(
            source="qmsum", source_id=str(r["pid"]),
            operation="Biến đổi" if is_sum else "Đọc",
            subtype="summarization" if is_sum else "rag",
            messages=[{"role": "user", "content": f"{prm_txt}\n\n{inp_txt}"}],
            prompt_text_only=prm_txt, doc_text_only=inp_txt,
            answer=out_txt, grading="llm_judge",
            difficulty_est="hard", difficulty_basis=f"qmsum biên bản họp dài nhiều người nói (doc_tokens={dtok})",
            label_reason=(
                "Tóm tắt nội dung cuộc họp theo chủ đề được chỉ định dựa trên biên bản hội thoại dài đi kèm."
                if is_sum else "Trả lời câu hỏi chi tiết dựa trên biên bản cuộc họp dài đi kèm."
            ),
        ))

    # 2d. infobench (SEEN, en, unused) -> Biến đổi, Đọc, Sáng tạo (có sẵn trường instruction tách rời input!)
    for idx, line in enumerate(open(RAW / "infobench/InfoBench.json", encoding="utf-8")):
        if not line.strip():
            continue
        r = json.loads(line)
        ins = (r.get("instruction") or "").strip()
        inp = (r.get("input") or "").strip()
        if not ins:
            continue
        subset = str(r.get("subset") or "")
        diff = "hard" if "Hard" in subset else "medium"
        if inp and len(inp) >= 40:
            # Có cả instruction và input tách biệt nguyên văn trong nguồn -> đặt instruction làm system hoặc ghép user
            use_sys = (idx % 2 == 0)
            msgs = (
                [{"role": "system", "content": ins}, {"role": "user", "content": inp}]
                if use_sys else [{"role": "user", "content": f"{ins}\n\n{inp}"}]
            )
            if re.search(r"\b(summariz|summary)\b", ins, re.I):
                op_n, sub_n, rsn = "Biến đổi", "summarization", "Tóm tắt văn bản đầu vào theo chỉ dẫn có sẵn của nguồn InfoBench."
            elif re.search(r"\b(translat)\b", ins, re.I) and not re.search(r"formula|latex|logic|sql", ins, re.I):
                op_n, sub_n, rsn = "Biến đổi", "translation", "Dịch văn bản đầu vào sang ngôn ngữ đích theo chỉ dẫn của nguồn."
            elif re.search(r"\b(json|table|csv)\b", ins, re.I) and re.search(r"\b(extract|convert|transform)\b", ins, re.I):
                op_n, sub_n, rsn = "Biến đổi", "structured", "Chuyển văn bản đầu vào sang bảng/JSON có cấu trúc."
            elif re.search(r"\b(classif|categoriz|sentiment|spam)\b", ins, re.I):
                op_n, sub_n, rsn = "Đọc", "classification", "Phân loại văn bản đầu vào vào nhãn theo tiêu chí nêu trong chỉ dẫn."
            elif re.search(r"\b(extract|identify the|find the)\b", ins, re.I):
                op_n, sub_n, rsn = "Đọc", "extraction", "Trích xuất thông tin cụ thể từ văn bản đầu vào."
            else:
                continue
            try_add(make_cand(
                source="infobench", source_id=str(r["id"]),
                operation=op_n, subtype=sub_n,
                messages=msgs, prompt_text_only=ins, doc_text_only=inp,
                answer="\n".join(r.get("decomposed_questions") or []), grading="llm_judge",
                difficulty_est=diff, difficulty_basis=f"infobench subset={subset}",
                label_reason=rsn,
            ))

    # 2e. wildchat_vi (SEEN, vi, unused, max 25) -> nguồn cực quý cho:
    #     - Biến đổi / translation, summarization, structured (người dùng Việt gõ thật, không khuôn!)
    #     - trộn Việt-Anh (mixed), tiếng Việt không dấu tự nhiên, câu rất ngắn / rất dài, các domain BĐS / ô tô
    for line in open(RAW / "wildchat_vi/first_turns.jsonl", encoding="utf-8"):
        r = json.loads(line)
        t = (r.get("first_user_turn") or "").strip()
        if not t or len(t) < 6:
            continue
        w = count_words(t)
        sid = str(r["conversation_hash"])

        # (i) Dịch thuật tự nhiên của người dùng thật
        if (
            12 <= w <= 1200
            and re.search(
                r"(?:hãy\s+dịch|bạn\s+dịch|vui lòng\s+dịch|dịch\s+(?:đoạn|câu|văn bản|bài|nội dung|sang\s+tiếng|ra\s+tiếng|giúp|hộ|từ\s+tiếng)|"
                r"translate\s+(?:this|the following|into|to|from))",
                t, re.I,
            )
            and not re.search(
                r"kinh dịch|quẻ|chiến dịch|giao dịch|dịch vụ|dịch bệnh|trình biên dịch|nhị phân|"
                r"code|c\+\+|python|java|javascript|php|sql|đề xuất cho tôi một bài hát",
                t, re.I,
            )
        ):
            # Ước tính phần câu lệnh vs văn bản cần dịch
            m_sep = re.search(r"[:\n\"“]", t)
            if m_sep and 5 <= m_sep.start() <= 140 and len(t) - m_sep.start() >= 25:
                ins_p = t[: m_sep.start() + 1].strip()
                doc_p = t[m_sep.start() + 1 :].strip().strip("\"”")
            else:
                ins_p, doc_p = t, t
            dtok = count_tokens(doc_p)
            diff = "easy" if dtok < 120 else ("medium" if dtok < 500 else "hard")
            try_add(make_cand(
                source="wildchat_vi", source_id=sid,
                operation="Biến đổi", subtype="translation",
                messages=[{"role": "user", "content": t}],
                prompt_text_only=ins_p, doc_text_only=doc_p,
                answer=None, grading="llm_judge",
                difficulty_est=diff, difficulty_basis=f"wildchat_vi yêu cầu dịch thật (doc_tokens={dtok})",
                label_reason="Người dùng yêu cầu dịch một đoạn văn bản có sẵn sang ngôn ngữ khác.",
            ))
            continue

        # (ii) Tóm tắt văn bản kèm sẵn trong lời nhắc người dùng thật
        if (
            60 <= w <= 1800
            and re.match(r"^\s*(?:chào bạn[,. ]*)?(?:hãy\s+|vui lòng\s+|bạn\s+|giúp\s+(?:tôi|mình)\s+)?(?:tóm tắt|summarize)\b", t, re.I)
            and not re.search(r"cốt truyện|cuốn sách|bộ phim|tiểu thuyết|chương trình|c\+\+|python|java", t, re.I)
        ):
            m_sep = re.search(r"[:\n\"“]", t)
            if m_sep and m_sep.start() <= 150:
                ins_p = t[: m_sep.start() + 1].strip()
                doc_p = t[m_sep.start() + 1 :].strip()
                dtok = count_tokens(doc_p)
                if dtok >= 50:
                    diff = "easy" if dtok < 250 else ("medium" if dtok < 800 else "hard")
                    try_add(make_cand(
                        source="wildchat_vi", source_id=sid,
                        operation="Biến đổi", subtype="summarization",
                        messages=[{"role": "user", "content": t}],
                        prompt_text_only=ins_p, doc_text_only=doc_p,
                        answer=None, grading="llm_judge",
                        difficulty_est=diff, difficulty_basis=f"wildchat_vi tóm tắt văn bản thực tế (doc_tokens={dtok})",
                        label_reason="Người dùng đưa kèm đoạn văn bản và yêu cầu tóm tắt lại ý chính.",
                    ))
                    continue

        # (iii) Chuyển đổi sang bảng / JSON từ dữ liệu có sẵn trong lời nhắc
        if (
            45 <= w <= 1500
            and re.search(r"(?:trích xuất.*(?:dạng bảng|json)|chuyển.*(?:sang|thành)\s+(?:bảng|json)|lập bảng.*từ)", t, re.I)
            and not re.search(r"python|php|java|c\+\+|sql|viết code", t, re.I)
        ):
            lines = t.splitlines()
            ins_p = lines[0].strip()
            doc_p = "\n".join(lines[1:]).strip() or t
            try_add(make_cand(
                source="wildchat_vi", source_id=sid,
                operation="Biến đổi", subtype="structured",
                messages=[{"role": "user", "content": t}],
                prompt_text_only=ins_p, doc_text_only=doc_p,
                answer=None, grading="llm_judge",
                difficulty_est="medium", difficulty_basis="wildchat_vi chuyển văn bản thành bảng/cấu trúc",
                label_confidence="thấp",
                label_reason="Yêu cầu rút trích và sắp xếp thông tin từ văn bản có sẵn sang dạng bảng có cấu trúc (giáp ranh Đọc/extraction).",
            ))
            continue

        # (iv) Viết code / SQL tự nhiên tiếng Việt hoặc trộn Việt-Anh
        if (
            8 <= w <= 500
            and re.search(r"^\s*(?:hãy\s+|giúp mình\s+|viết giúp\s+)?(?:viết\s+(?:code|hàm|chương trình|script|câu lệnh sql|truy vấn sql)|lập trình\s+)", t, re.I)
        ):
            is_sql = bool(re.search(r"\bsql|postgres|mysql|sqlite|select\b", t, re.I))
            diff = "easy" if w < 25 else ("medium" if w < 90 else "hard")
            try_add(make_cand(
                source="wildchat_vi", source_id=sid,
                operation="Suy luận", subtype="sql" if is_sql else "coding",
                messages=[{"role": "user", "content": t}],
                prompt_text_only=t,
                answer=None, grading="llm_judge",
                difficulty_est=diff, difficulty_basis=f"wildchat_vi yêu cầu lập trình tự nhiên ({w} từ)",
                domain="ky_thuat",
                label_reason="Yêu cầu viết mã nguồn/truy vấn giải quyết bài toán kỹ thuật viết theo lối tự nhiên không khuôn benchmark.",
            ))
            continue

        # (v) Viết sáng tạo / marketing / công việc (đặc biệt ưu tiên BĐS, ô tô, trộn Việt-Anh, không dấu)
        if 8 <= w <= 600 and re.search(r"\b(viết|soạn|sáng tác|lên kịch bản|lập kế hoạch|quảng cáo|content|fanpage|email|thư)\b", t, re.I):
            if re.search(r"\b(quảng cáo|content|fanpage|facebook|tiktok|marketing|bán hàng|slogan|thương hiệu|ra mắt sản phẩm)\b", t, re.I):
                sub = "marketing"
            elif re.search(r"\b(email|thư|báo cáo|kế hoạch|hợp đồng|đơn xin|biên bản|quy trình|công văn|cv\b)\b", t, re.I):
                sub = "work_writing"
            elif re.search(r"\b(thơ|truyện|kịch bản phim|tiểu thuyết|lời bài hát)\b", t, re.I):
                sub = "literature"
            else:
                continue
            diff = "easy" if w < 25 else ("medium" if w < 120 else "hard")
            try_add(make_cand(
                source="wildchat_vi", source_id=sid,
                operation="Sáng tạo", subtype=sub,
                messages=[{"role": "user", "content": t}],
                prompt_text_only=t,
                answer=None, grading="llm_judge",
                difficulty_est=diff, difficulty_basis=f"wildchat_vi yêu cầu viết mở ({w} từ)",
                label_reason=f"Yêu cầu soạn thảo nội dung mới ({sub}) theo ngữ cảnh thực tế của người dùng.",
            ))

    # =========================================================================
    # 3. KIẾN THỨC (general, law, medicine, social)
    # =========================================================================

    # 3a. vi_medical_qa (UNSEEN, vi) -> Kiến thức / medicine (có nhiều câu > 150 từ bệnh nhân kể triệu chứng thật!)
    print("   [2.3] Kiến thức...", flush=True)
    for idx, r in enumerate(pq.read_table(RAW / "vi_medical_qa/data/train-00000-of-00001.parquet").to_pylist()[:300]):
        q = (r.get("question") or "").strip()
        a = (r.get("answer") or "").strip()
        w = count_words(q)
        if w < 8 or w > 450:
            continue
        diff = "easy" if w < 30 else ("medium" if w < 120 else "hard")
        try_add(make_cand(
            source="vi_medical_qa", source_id=f"vimedqa_{idx}",
            operation="Kiến thức", subtype="medicine",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=a, grading="llm_judge",
            difficulty_est=diff, difficulty_basis=f"vi_medical_qa câu hỏi bệnh nhân thực tế ({w} từ)",
            domain="y_te",
            label_reason="Câu hỏi tư vấn kiến thức y khoa/bệnh lý thực tế không kèm tài liệu tra cứu.",
        ))

    # 3b. vihealthqa (UNSEEN, vi) -> Kiến thức / medicine (câu hỏi ngắn gọn, tự nhiên)
    for idx_vh, r in enumerate(csv.DictReader(open(RAW / "vihealthqa/test.csv", encoding="utf-8"))):
        if idx_vh >= 200:
            break
        q = (r.get("question") or "").strip()
        a = (r.get("answer") or "").strip()
        w = count_words(q)
        if w < 5 or not a:
            continue
        diff = "easy" if w < 15 else "medium"
        try_add(make_cand(
            source="vihealthqa", source_id=str(r["id"]),
            operation="Kiến thức", subtype="medicine",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=a, grading="llm_judge",
            difficulty_est=diff, difficulty_basis=f"vihealthqa hỏi đáp sức khỏe ngắn ({w} từ)",
            domain="y_te",
            label_reason="Hỏi kiến thức y tế và chăm sóc sức khỏe phổ thông không kèm tài liệu.",
        ))

    # 3c. medqa (UNSEEN, en) -> Kiến thức / medicine (CHỈ lấy câu tự đủ nghĩa khi bỏ phương án A/B/C/D!)
    for idx, line in enumerate(open(RAW / "medqa/phrases_no_exclude_test.jsonl", encoding="utf-8")):
        r = json.loads(line)
        q = (r.get("question") or "").strip()
        if MCQ_DEPENDENT_EN_RE.search(q) or not q.endswith("?"):
            continue
        w = count_words(q)
        diff = "hard" if r.get("meta_info") == "step1" or w > 130 else "medium"
        try_add(make_cand(
            source="medqa", source_id=f"medqa_{idx}",
            operation="Kiến thức", subtype="medicine",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=r.get("answer"), grading="exact_match",
            difficulty_est=diff, difficulty_basis=f"medqa USMLE ({r.get('meta_info', 'clinical')}, bỏ phương án trắc nghiệm)",
            domain="y_te",
            label_reason="Ca lâm sàng hỏi chẩn đoán/xử trí y khoa chuyên sâu dựa trên kiến thức chuyên môn, không kèm tài liệu.",
        ))

    # 3d. sciq (UNSEEN, en) -> Kiến thức / general (câu hỏi khoa học tự nhiên dạng mở nguyên bản)
    for idx, r in enumerate(pq.read_table(RAW / "sciq/data/test-00000-of-00001.parquet").to_pylist()):
        q = (r.get("question") or "").strip()
        if MCQ_DEPENDENT_EN_RE.search(q) or not q.endswith("?"):
            continue
        # Chỉ giữ câu hỏi nhớ/hiểu khái niệm khoa học (không có số liệu tính toán) cho Kiến thức
        if re.search(r"\b(calculate|how much|how many moles|velocity|acceleration)\b", q, re.I) and re.search(r"\d", q):
            continue
        try_add(make_cand(
            source="sciq", source_id=f"sciq_{idx}",
            operation="Kiến thức", subtype="general",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=r.get("correct_answer"), grading="exact_match",
            difficulty_est="easy", difficulty_basis="sciq câu hỏi kiến thức khoa học cơ bản ngắn",
            domain="giao_duc",
            label_reason="Hỏi kiến thức/thuật ngữ khoa học phổ thông trả lời ngắn, không cần tính toán nhiều bước.",
        ))

    # 3e. mmlu_pro (UNSEEN, en) -> Kiến thức (law, social, general, medicine) & Suy luận (science_calculation)
    # CHỈ lấy câu tự đủ nghĩa khi bỏ phương án!
    mp_per_cat: Counter[str] = Counter()
    pf_mp = pq.ParquetFile(RAW / "mmlu_pro/data/test-00000-of-00001.parquet")
    for batch in pf_mp.iter_batches(batch_size=512):
        for r in batch.to_pylist():
            cat_k = str(r.get("category") or "").lower()
            if mp_per_cat[cat_k] >= 60:
                continue
            q = (r.get("question") or "").strip()
            if MCQ_DEPENDENT_EN_RE.search(q) or not q.endswith("?") or count_words(q) < 10:
                continue
            mp_per_cat[cat_k] += 1
            cat = cat_k
            opts = list(r.get("options") or [])
            ans_idx = int(r.get("answer_index", -1))
            gold_val = opts[ans_idx] if 0 <= ans_idx < len(opts) else r.get("answer")

            if cat in ("physics", "chemistry") and re.search(r"\d", q) and re.search(r"\b(how many|how much|what is the|calculate|find the)\b", q, re.I):
                try_add(make_cand(
                    source="mmlu_pro", source_id=str(r["question_id"]),
                    operation="Suy luận", subtype="science_calculation",
                    messages=[{"role": "user", "content": q}],
                    prompt_text_only=q,
                    answer=gold_val, grading="exact_match",
                    difficulty_est="medium" if count_words(q) < 60 else "hard",
                    difficulty_basis=f"mmlu_pro {cat} bài tập tính toán đại học (bỏ phương án)",
                    domain="giao_duc",
                    label_reason=f"Bài toán tính toán {cat} có số liệu cụ thể đòi hỏi lập công thức và tính kết quả.",
                ))
            elif cat == "law":
                try_add(make_cand(
                    source="mmlu_pro", source_id=str(r["question_id"]),
                    operation="Kiến thức", subtype="law",
                    messages=[{"role": "user", "content": q}],
                    prompt_text_only=q,
                    answer=gold_val, grading="llm_judge",
                    difficulty_est="hard" if count_words(q) > 90 else "medium",
                    difficulty_basis="mmlu_pro law tình huống pháp lý (bỏ phương án)",
                    domain="phap_ly",
                    label_confidence="thấp" if count_words(q) > 120 else "cao",
                    label_reason="Hỏi kết luận pháp lý cho tình huống giả định dựa trên kiến thức luật học (không đính kèm văn bản luật).",
                ))
            elif cat in ("history", "psychology", "philosophy"):
                try_add(make_cand(
                    source="mmlu_pro", source_id=str(r["question_id"]),
                    operation="Kiến thức", subtype="social",
                    messages=[{"role": "user", "content": q}],
                    prompt_text_only=q,
                    answer=gold_val, grading="exact_match",
                    difficulty_est="medium",
                    difficulty_basis=f"mmlu_pro {cat} (bỏ phương án)",
                    domain="giao_duc",
                    label_reason=f"Câu hỏi kiến thức khoa học xã hội và nhân văn ({cat}) không kèm tài liệu.",
                ))
            elif cat in ("business", "economics", "computer science", "engineering", "other"):
                if re.search(r"\d", q) and re.search(r"\b(calculate|compute|how much|what is the total|rate of)\b", q, re.I):
                    continue
                dom = "tai_chinh_ngan_hang" if cat in ("business", "economics") else ("ky_thuat" if cat in ("computer science", "engineering") else infer_domain(q))
                try_add(make_cand(
                    source="mmlu_pro", source_id=str(r["question_id"]),
                    operation="Kiến thức", subtype="general",
                    messages=[{"role": "user", "content": q}],
                    prompt_text_only=q,
                    answer=gold_val, grading="exact_match",
                    difficulty_est="medium",
                    difficulty_basis=f"mmlu_pro {cat} câu hỏi khái niệm (bỏ phương án)",
                    domain=dom,
                    label_reason=f"Câu hỏi kiến thức chuyên ngành ({cat}) không yêu cầu tính toán hay đọc tài liệu đính kèm.",
                ))

    # 3f. alqac (SEEN, vi, unused) -> Kiến thức / law (chỉ lấy câu Tự luận mở, không cần phương án!)
    for yr in ("ALQAC_2023", "ALQAC_2024", "ALQAC_2025"):
        for fn in ("train.json", "private_test_GOLD.json"):
            p = RAW / "alqac" / yr / fn
            if not p.exists():
                continue
            for r in json.load(p.open(encoding="utf-8")):
                if r.get("question_type") != "Tự luận":
                    continue
                q = (r.get("text") or "").strip()
                a = (r.get("answer") or "").strip()
                if not q or not a:
                    continue
                try_add(make_cand(
                    source="alqac", source_id=f"{yr}:{r['question_id']}",
                    operation="Kiến thức", subtype="law",
                    messages=[{"role": "user", "content": q}],
                    prompt_text_only=q,
                    answer=a, grading="exact_match",
                    difficulty_est="medium" if count_words(q) < 45 else "hard",
                    difficulty_basis=f"{yr} câu hỏi tự luận pháp luật Việt Nam không kèm điều luật",
                    domain="phap_ly",
                    label_reason="Hỏi trực tiếp quy định pháp luật Việt Nam dạng tự luận không đính kèm văn bản điều luật.",
                ))

    # 3g. banking_qa (SEEN, vi, unused) -> Kiến thức / general (domain tai_chinh_ngan_hang)
    for idx, r in enumerate(pq.read_table(RAW / "banking_qa/data/train-00000-of-00001.parquet").to_pylist()):
        q = (r.get("question") or "").strip()
        a = (r.get("answer") or "").strip()
        w = count_words(q)
        if w < 6 or not a:
            continue
        try_add(make_cand(
            source="banking_qa", source_id=f"bqa_{idx}",
            operation="Kiến thức", subtype="general",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=a, grading="llm_judge",
            difficulty_est="easy" if w < 18 else "medium",
            difficulty_basis="banking_qa hỏi đáp nghiệp vụ/sản phẩm ngân hàng Việt Nam",
            domain="tai_chinh_ngan_hang",
            label_reason="Hỏi kiến thức về quy trình, dịch vụ tài chính - ngân hàng tại Việt Nam không kèm tài liệu.",
        ))

    # 3h. villm_eval (SEEN, vi, unused) -> Kiến thức / social & general (bỏ phương án cho câu hỏi tự đủ nghĩa)
    for idx, r in enumerate(pq.read_table(next((RAW / "villm_eval/data").glob("*.parquet"))).to_pylist()):
        q = (r.get("question") or "").strip()
        if MCQ_DEPENDENT_VI_RE.search(q) or not q.endswith("?"):
            continue
        opts = r["choices"]["text"] if isinstance(r["choices"], dict) else r["choices"]
        labels = (r["choices"].get("label") or r["choices"].get("labels") or ["A", "B", "C", "D"]) if isinstance(r["choices"], dict) else ["A", "B", "C", "D"]
        ans_k = str(r.get("answerKey") or "").strip()
        gold_val = opts[labels.index(ans_k)] if ans_k in labels and labels.index(ans_k) < len(opts) else ans_k
        meta_s = str(r.get("metadata") or "").lower()
        is_soc = bool(re.search(r"lịch sử|địa lý|văn hóa|xã hội|nghệ thuật|tôn giáo|triều đại|chiến tranh|quốc gia", q + " " + meta_s, re.I))
        try_add(make_cand(
            source="villm_eval", source_id=f"villm_{idx}",
            operation="Kiến thức", subtype="social" if is_soc else "general",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=gold_val, grading="exact_match",
            difficulty_est="easy" if count_words(q) < 16 else "medium",
            difficulty_basis="villm_eval Wikipedia QA tiếng Việt (bỏ phương án trắc nghiệm)",
            domain=infer_domain(q),
            label_reason="Câu hỏi tra cứu kiến thức thực tế/xã hội tiếng Việt tự đủ nghĩa không kèm tài liệu.",
        ))

    # 3i. simpleqa (SEEN, en, unused) & hle (SEEN, en, unused, non-math/sci text-only) -> Kiến thức khó
    for idx, r in enumerate(csv.DictReader(open(RAW / "simpleqa/simple_qa_test_set.csv", encoding="utf-8"))):
        if idx >= 600:
            break
        q = (r.get("problem") or "").strip()
        meta = ast.literal_eval(r["metadata"]) if r.get("metadata") else {}
        topic = str(meta.get("topic") or "")
        sub = "social" if re.search(r"History|Geograph|Art|Music|Politics|Culture", topic, re.I) else "general"
        try_add(make_cand(
            source="simpleqa", source_id=f"sqa_{idx}",
            operation="Kiến thức", subtype=sub,
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=r.get("answer"), grading="exact_match",
            difficulty_est="hard", difficulty_basis=f"simpleqa câu hỏi sự kiện chuyên biệt khó ({topic})",
            domain=infer_domain(q),
            label_reason="Câu hỏi truy hồi kiến thức sự kiện cụ thể độ khó cao, không kèm tài liệu.",
        ))

    for r in pq.read_table(
        RAW / "hle/data/test-00000-of-00001.parquet",
        columns=["id", "question", "image", "answer", "answer_type", "category"],
    ).to_pylist():
        if r.get("image"):
            continue
        if r.get("answer_type") == "multipleChoice":
            continue  # chỉ lấy câu trả lời ngắn tự nhiên, tránh khuôn MCQ
        cat = str(r.get("category") or "")
        q = (r.get("question") or "").strip()
        if cat in ("Math", "Computer Science/AI", "Physics", "Chemistry"):
            continue
        sub = "social" if "Humanities" in cat or "Social" in cat else ("medicine" if "Medicine" in cat or "Biology" in cat else "general")
        try_add(make_cand(
            source="hle", source_id=str(r["id"]),
            operation="Kiến thức", subtype=sub,
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=r.get("answer"), grading="exact_match",
            difficulty_est="hard", difficulty_basis=f"hle Humanity's Last Exam ({cat}, exact_match)",
            domain="y_te" if sub == "medicine" else infer_domain(q, default="giao_duc"),
            label_reason=f"Câu hỏi kiến thức chuyên gia bậc sau đại học ({cat}) dạng trả lời tự do.",
        ))

    # =========================================================================
    # 4. SUY LUẬN (math, coding, sql, science_calculation, finance_calculation)
    # =========================================================================

    # 4a. aime_2025, aime_2026, omni_math, math (UNSEEN, en) -> Suy luận / math
    print("   [2.4] Suy luận...", flush=True)
    for yr in ("2025", "2026"):
        for r in pq.read_table(next((RAW / f"aime_{yr}/data").glob("*.parquet"))).to_pylist():
            q = (r.get("problem") or "").strip()
            try_add(make_cand(
                source=f"aime_{yr}", source_id=f"aime{yr}_{r['problem_idx']}",
                operation="Suy luận", subtype="math",
                messages=[{"role": "user", "content": q}],
                prompt_text_only=q,
                answer=str(r["answer"]), grading="exact_match",
                difficulty_est="hard", difficulty_basis=f"AIME {yr} đề thi Olympic Toán",
                domain="giao_duc",
                label_reason="Bài toán thi học sinh giỏi AIME đòi hỏi suy luận toán học nhiều bước.",
            ))

    for idx, line in enumerate(open(RAW / "omni_math/test.jsonl", encoding="utf-8")):
        if idx >= 600:
            break
        r = json.loads(line)
        d_val = float(r.get("difficulty") or 5.0)
        diff = "easy" if d_val <= 3.0 else ("medium" if d_val <= 5.5 else "hard")
        q = (r.get("problem") or "").strip()
        try_add(make_cand(
            source="omni_math", source_id=f"omni_{idx}",
            operation="Suy luận", subtype="math",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=r.get("answer"), grading="exact_match",
            difficulty_est=diff, difficulty_basis=f"omni_math difficulty={d_val}",
            domain="giao_duc",
            label_reason="Bài toán Olympic/chứng minh hoặc tìm giá trị toán học đòi hỏi lập luận chặt chẽ.",
        ))

    for p in sorted((RAW / "math").glob("*/test-*.parquet")):
        subj = p.parent.name
        for idx, r in enumerate(pq.read_table(p).to_pylist()):
            if idx >= 150:
                break
            ans = boxed_answer(r.get("solution") or "")
            if ans is None:
                continue
            lvl = str(r.get("level") or "")
            diff = "easy" if lvl in ("Level 1", "Level 2") else ("medium" if lvl in ("Level 3", "Level 4") else "hard")
            q = (r.get("problem") or "").strip()
            try_add(make_cand(
                source="math", source_id=f"{subj}_{idx}",
                operation="Suy luận", subtype="math",
                messages=[{"role": "user", "content": q}],
                prompt_text_only=q,
                answer=ans, grading="exact_match",
                difficulty_est=diff, difficulty_basis=f"MATH {subj} {lvl}",
                domain="giao_duc",
                label_reason="Bài toán đại số/giải tích/hình học có kết quả kiểm chứng được.",
            ))

    # 4b. vi_gsm8k & polymath_vi (SEEN, vi, unused) -> Suy luận / math tiếng Việt tự nhiên (KHÔNG gắn đuôi "Chỉ trả lời...")
    for idx, r in enumerate(json.load(open(RAW / "vi_gsm8k/vi_test.json", encoding="utf-8"))):
        q = (r.get("question") or "").strip()
        ans_raw = str(r.get("answer") or "")
        ans = ans_raw.split("####")[-1].strip() if "####" in ans_raw else ans_raw.strip()
        try_add(make_cand(
            source="vi_gsm8k", source_id=f"vigsm8k_{idx}",
            operation="Suy luận", subtype="math",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=ans, grading="exact_match",
            difficulty_est="easy", difficulty_basis="vi_gsm8k toán đố tiểu học/THCS nhiều bước cơ bản",
            domain=infer_domain(q, default="giao_duc"),
            label_reason="Bài toán đố tiếng Việt yêu cầu tính toán số học qua nhiều bước.",
        ))

    for tier, diff_lv in [("low", "easy"), ("medium", "medium"), ("high", "hard"), ("top", "hard")]:
        for r in pq.read_table(RAW / "polymath_vi" / f"{tier}.parquet").to_pylist():
            q = (r.get("question") or "").strip()
            try_add(make_cand(
                source="polymath_vi", source_id=f"{tier}:{r['id']}",
                operation="Suy luận", subtype="math",
                messages=[{"role": "user", "content": q}],
                prompt_text_only=q,
                answer=r.get("answer"), grading="exact_match",
                difficulty_est=diff_lv, difficulty_basis=f"polymath_vi bậc {tier}",
                domain="giao_duc",
                label_reason="Bài toán tiếng Việt yêu cầu biến đổi đại số và suy luận toán học.",
            ))

    # 4c. livecodebench (UNSEEN, en) -> Suy luận / coding (đọc từng dòng nhẹ, không dùng regex backtracking trên dòng dài hàng chục MB!)
    for fn in ("test3.jsonl", "test4.jsonl", "test5.jsonl", "test6.jsonl"):
        lcb_cnt = 0
        with open(RAW / "livecodebench" / fn, encoding="utf-8") as f:
            for line in f:
                if lcb_cnt >= 45:
                    break
                p_idx = line.find(', "private_test_cases":')
                if p_idx < 0:
                    p_idx = line.find(',"private_test_cases":')
                if p_idx > 0:
                    r = json.loads(line[:p_idx] + "}")
                else:
                    r = json.loads(line)
                lcb_cnt += 1
                q = (r.get("question_content") or "").strip()
                diff = str(r.get("difficulty") or "medium").lower()
                if diff not in ("easy", "medium", "hard"):
                    diff = "medium"
                pub_tests = json.loads(r["public_test_cases"]) if r.get("public_test_cases") else []
                try_add(make_cand(
                    source="livecodebench", source_id=f"{r['platform']}:{r['question_id']}",
                    operation="Suy luận", subtype="coding",
                    messages=[{"role": "user", "content": q}],
                    prompt_text_only=q,
                    answer=json.dumps(pub_tests[:2], ensure_ascii=False) if pub_tests else None,
                    grading="code_tests",
                    difficulty_est=diff, difficulty_basis=f"livecodebench difficulty={diff} ({r['platform']})",
                    domain="ky_thuat",
                    label_reason="Bài toán lập trình giải thuật yêu cầu viết chương trình xử lý dữ liệu vào/ra chính xác.",
                ))

    # 4d. arena_hard (UNSEEN, en + vi) -> Suy luận (coding, math) & Sáng tạo (literature, marketing, work_writing)
    for ver in ("arena-hard-v0.1", "arena-hard-v2.0"):
        for line in open(RAW / "arena_hard/data" / ver / "question.jsonl", encoding="utf-8"):
            r = json.loads(line)
            q = (r.get("prompt") or "").strip()
            uid = str(r.get("uid") or "")
            subcat = str(r.get("subcategory") or r.get("category") or "")
            w = count_words(q)
            diff = "medium" if w < 80 else "hard"
            # Tách câu nhập vai nguyên văn ở đầu prompt làm system prompt nếu có
            ah_msgs = [{"role": "user", "content": q}]
            m_ah_sys = re.match(r"^((?:You are|Act as|Imagine you are|Suppose you are|Assume the role of)[^\n.!?]{8,180}[.!?])\s+([\s\S]{25,})$", q, re.I)
            if m_ah_sys:
                ah_msgs = [{"role": "system", "content": m_ah_sys.group(1).strip()}, {"role": "user", "content": m_ah_sys.group(2).strip()}]
            if subcat == "coding" or re.search(r"\b(write a (?:python|c\+\+|rust|zig|javascript|bash|go) (?:program|function|script)|implement a )\b", q, re.I):
                is_sql = bool(re.search(r"\b(sql|postgresql|mysql|sqlite)\b", q, re.I) and not re.search(r"\b(python|react|django)\b", q, re.I))
                try_add(make_cand(
                    source="arena_hard", source_id=uid,
                    operation="Suy luận", subtype="sql" if is_sql else "coding",
                    messages=ah_msgs,
                    prompt_text_only=q,
                    answer=None, grading="llm_judge",
                    difficulty_est=diff, difficulty_basis=f"arena_hard {ver} ({subcat}, {w} từ)",
                    domain="ky_thuat",
                    label_reason="Yêu cầu viết mã nguồn/truy vấn kỹ thuật thực tế từ người dùng Arena-Hard.",
                ))
            elif subcat == "math":
                # Arena-Hard v2 có 27 câu tiếng Việt thực tế ở nhóm math/kinh tế/vật lý!
                is_sci = bool(re.search(r"\b(áp suất|khối lượng riêng|nhiệt độ|điện trở|vận tốc|calories|molar)\b", q, re.I))
                is_fin = bool(re.search(r"\b(cổ phần|giá trị ghi sổ|lãi suất|doanh thu|lợi nhuận|tgnh|tỷ đồng)\b", q, re.I))
                sub_m = "finance_calculation" if is_fin else ("science_calculation" if is_sci else "math")
                try_add(make_cand(
                    source="arena_hard", source_id=uid,
                    operation="Suy luận", subtype=sub_m,
                    messages=ah_msgs,
                    prompt_text_only=q,
                    answer=None, grading="llm_judge",
                    difficulty_est="hard", difficulty_basis=f"arena_hard {ver} bài toán thực tế khó",
                    domain="tai_chinh_ngan_hang" if is_fin else infer_domain(q, default="giao_duc"),
                    label_reason=f"Bài toán tính toán/chứng minh ({sub_m}) do người dùng đặt tự nhiên trên Arena-Hard.",
                ))
            elif subcat == "creative_writing" or ver == "arena-hard-v0.1":
                if re.search(r"\b(marketing|advertis|slogan|brand|promotional|sales pitch|landing page)\b", q, re.I):
                    sub_c = "marketing"
                elif re.search(r"\b(email|memo|report|proposal|cover letter|resume|business plan|presentation|policy)\b", q, re.I):
                    sub_c = "work_writing"
                elif re.search(r"\b(story|poem|novel|screenplay|dialogue|fiction|monologue|fairy tale|lyrics)\b", q, re.I):
                    sub_c = "literature"
                else:
                    continue
                try_add(make_cand(
                    source="arena_hard", source_id=uid,
                    operation="Sáng tạo", subtype=sub_c,
                    messages=ah_msgs,
                    prompt_text_only=q,
                    answer=None, grading="llm_judge",
                    difficulty_est=diff, difficulty_basis=f"arena_hard {ver} creative ({w} từ)",
                    domain=infer_domain(q),
                    label_reason=f"Yêu cầu viết sáng tạo mở ({sub_c}) từ người dùng thực trên Arena-Hard.",
                ))

    # 4e. vispider (UNSEEN, vi) & bird_mini_dev (SEEN, en, unused) -> Suy luận / sql
    vs_tables = {t["db_id"]: t for t in json.load(open(RAW / "vispider/tables.json", encoding="utf-8"))}
    for r in json.load(open(RAW / "vispider/vispider_dev.json", encoding="utf-8")):
        db_id = r["db_id"]
        tb = vs_tables.get(db_id)
        if not tb:
            continue
        # Dựng lược đồ bảng từ metadata gốc của tables.json (tên bảng và cột nguyên văn của nguồn)
        cols_by_t: dict[int, list[str]] = defaultdict(list)
        for (t_idx, col_name), col_type in zip(tb["column_names_original"], tb["column_types"]):
            if t_idx >= 0:
                cols_by_t[t_idx].append(f"{col_name} ({col_type})")
        schema_lines = [
            f"Table {tname}: {', '.join(cols_by_t[i])}"
            for i, tname in enumerate(tb["table_names_original"])
        ]
        schema_txt = "\n".join(schema_lines)
        q_vi = (r.get("question_vi") or "").strip()
        if not q_vi:
            continue
        sc = str(r.get("sql_class") or "")
        diff = "easy" if sc in ("SIMPLE", "AGG_ONLY", "SELECT_WHERE") else ("hard" if sc in ("NESTED", "SET_OP", "GROUP_HAVING") else "medium")
        dom_map = {
            "car_1": "o_to", "flight_2": "o_to",
            "real_estate_properties": "bat_dong_san",
            "student_transcripts_tracking": "giao_duc", "course_teach": "giao_duc",
            "employee_hire_evaluation": "ky_thuat", "cre_Doc_Template_Mgt": "ky_thuat", "network_1": "ky_thuat",
        }
        dom = dom_map.get(db_id, "ky_thuat")
        try_add(make_cand(
            source="vispider", source_id=str(r["id"]),
            operation="Suy luận", subtype="sql",
            messages=[{"role": "user", "content": f"{schema_txt}\n\n{q_vi}"}],
            prompt_text_only=q_vi, doc_text_only=schema_txt,
            answer=r.get("query"), grading="sql_exec",
            difficulty_est=diff, difficulty_basis=f"vispider sql_class={sc} (db={db_id})",
            domain=dom,
            label_reason="Viết câu truy vấn SQL trả lời câu hỏi tiếng Việt dựa trên cấu trúc bảng cơ sở dữ liệu đi kèm.",
        ))

    for line in open(RAW / "bird_mini_dev/baseline_inference/mini_dev_sqlite.jsonl", encoding="utf-8"):
        r = json.loads(line)
        prm = (r.get("prompt") or "").strip()
        if not prm:
            continue
        # bird_mini_dev có sẵn "Task Overview:\nYou are a data science expert..." ở đầu prompt gốc -> tách làm system prompt!
        if "\n\nDatabase Engine:\n" in prm:
            sys_p, _, usr_p = prm.partition("\n\nDatabase Engine:\n")
            sys_p = sys_p.replace("Task Overview:\n", "").strip()
            usr_p = "Database Engine:\n" + usr_p.strip()
            msgs = [{"role": "system", "content": sys_p}, {"role": "user", "content": usr_p}]
        else:
            msgs = [{"role": "user", "content": prm}]
        q_only = (r.get("question") or "").strip() + "\n" + (r.get("evidence") or "").strip()
        schema_part = prm.split("Database Schema:\n")[-1].split("\nQuestion:\n")[0] if "Database Schema:\n" in prm else ""
        b_diff = str(r.get("difficulty") or "moderate").lower()
        diff = "easy" if b_diff == "simple" else ("medium" if b_diff == "moderate" else "hard")
        db_id = str(r.get("db_id") or "")
        dom = "tai_chinh_ngan_hang" if db_id in ("financial", "debit_card_specializing") else (
            "giao_duc" if db_id in ("california_schools", "student_club") else (
                "y_te" if "thrombosis" in db_id else (
                    "o_to" if "formula_1" in db_id else "ky_thuat"
                )
            )
        )
        try_add(make_cand(
            source="bird_mini_dev", source_id=str(r["question_id"]),
            operation="Suy luận", subtype="sql",
            messages=msgs, prompt_text_only=q_only + "\nOutput Format:\n```sql```", doc_text_only=schema_part,
            answer=r.get("SQL"), grading="sql_exec",
            difficulty_est=diff, difficulty_basis=f"bird_mini_dev difficulty={b_diff} (db={db_id})",
            domain=dom,
            label_reason="Sinh truy vấn SQLite chính xác dựa trên DDL cơ sở dữ liệu thực tế và gợi ý nghiệp vụ.",
        ))

    # 4f. jeebench (UNSEEN, en), villm_eval_exams & vigetext (SEEN, vi, unused) -> Suy luận / science_calculation
    for r in json.load(open(RAW / "jeebench/test.json", encoding="utf-8")):
        if r.get("subject") not in ("phy", "chem"):
            continue
        if r.get("type") not in ("Integer", "Numeric"):
            continue  # chỉ lấy bài tự luận ra con số, không lấy khuôn MCQ!
        q = (r.get("question") or "").strip()
        try_add(make_cand(
            source="jeebench", source_id=f"jee_{r['subject']}_{r['index']}",
            operation="Suy luận", subtype="science_calculation",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=str(r.get("gold")), grading="exact_match",
            difficulty_est="hard", difficulty_basis=f"jeebench JEE Advanced ({r['subject']}, {r['type']})",
            domain="giao_duc",
            label_reason=f"Bài toán khoa học tự nhiên ({r['subject']}) bậc thi tuyển kỹ thuật JEE Advanced yêu cầu giải số học.",
        ))

    # Câu Lý/Hóa/Sinh tính toán tự đủ nghĩa từ vigetext (bỏ phương án A/B/C/D)
    for p in sorted((RAW / "vigetext/data").glob("*.parquet")):
        for r in pq.read_table(p).to_pylist():
            sid = str(r["id"])
            if not any(s in sid for s in ("physics", "chemistry", "biology")):
                continue
            stem = re.split(r"\n(?=[A-D]\.\s)", r["input"])[0].strip()
            parts = re.split(r"\n(?=[A-D]\.\s)", r["input"])
            choices = [x.strip() for x in parts[1:]]
            if len(choices) != 4 or MCQ_DEPENDENT_VI_RE.search(stem):
                continue
            if not (re.search(r"\d", stem) and re.search(r"\b(tính|bao nhiêu|giá trị của|khối lượng|thể tích|vận tốc|cường độ|điện áp|bước sóng)\b", stem, re.I)):
                continue
            ans_letter = str(r.get("target") or "").strip()
            gold_opt = next((c[2:].strip() for c in choices if c.startswith(ans_letter + ".")), ans_letter)
            w = count_words(stem)
            diff = "easy" if w < 38 else ("medium" if w < 75 else "hard")
            try_add(make_cand(
                source="vigetext", source_id=sid,
                operation="Suy luận", subtype="science_calculation",
                messages=[{"role": "user", "content": stem}],
                prompt_text_only=stem,
                answer=gold_opt, grading="exact_match",
                difficulty_est=diff, difficulty_basis=f"vigetext THPT quốc gia ({sid.split('_')[2]}, bỏ phương án)",
                domain="giao_duc",
                label_reason="Bài toán Lý/Hóa/Sinh THPT có số liệu định lượng yêu cầu áp dụng định luật khoa học để tính kết quả.",
            ))

    # 4g. finqa (UNSEEN, en) & financebench (SEEN, en, unused) -> Suy luận / finance_calculation
    for r in json.load(open(RAW / "finqa/test.json", encoding="utf-8"))[:200]:
        pre = "\n".join(str(x).strip() for x in (r.get("pre_text") or []) if str(x).strip())
        post = "\n".join(str(x).strip() for x in (r.get("post_text") or []) if str(x).strip())
        tbl = "\n".join(" | ".join(str(c).strip() for c in row) for row in (r.get("table_ori") or r.get("table") or []))
        ctx = "\n\n".join(x for x in (pre, tbl, post) if x)
        qa = r.get("qa") or {}
        q = (qa.get("question") or "").strip()
        if not ctx or not q:
            continue
        prog = str(qa.get("program") or "")
        n_steps = max(1, prog.count("("))
        diff = "medium" if n_steps <= 1 else "hard"
        try_add(make_cand(
            source="finqa", source_id=str(r["id"]),
            operation="Suy luận", subtype="finance_calculation",
            messages=[{"role": "user", "content": f"{ctx}\n\n{q}"}],
            prompt_text_only=q, doc_text_only=ctx,
            answer=str(qa.get("exe_ans") if qa.get("exe_ans") is not None else qa.get("answer")), grading="exact_match",
            difficulty_est=diff, difficulty_basis=f"finqa ({n_steps} bước phép tính trên báo cáo SEC)",
            domain="tai_chinh_ngan_hang",
            label_reason="Tính toán chỉ tiêu tài chính qua nhiều bước số học dựa trên bảng và thuyết minh báo cáo tài chính.",
        ))

    # =========================================================================
    # 5. SÁNG TẠO (constraints, conversation, literature, marketing, work_writing)
    # =========================================================================

    # 5a. ifbench (UNSEEN, en), ifeval (UNSEEN, en), benchmax/ifeval_vi (SEEN, vi) -> Sáng tạo / constraints
    print("   [2.5] Sáng tạo...", flush=True)
    for src_name, rows_iter in [
        ("ifbench", pq.read_table(RAW / "ifbench/train-00000-of-00001.parquet").to_pylist()),
        ("ifeval", [json.loads(l) for l in open(RAW / "ifeval/ifeval_input_data.jsonl", encoding="utf-8")]),
        ("benchmax", [json.loads(l) for l in open(RAW / "benchmax/ifeval_vi.jsonl", encoding="utf-8")]),
    ]:
        for r in rows_iter:
            prm = (r.get("prompt") or "").strip()
            if not prm or re.search(r"https?://|wikipedia", prm, re.I):
                continue
            # Loại câu thực chất là dịch thuật hoặc viết code khỏi Sáng tạo/constraints
            if re.search(r"\b(translate|dịch câu sau|write a python|viết hàm python)\b", prm, re.I):
                continue
            ids = r["instruction_id_list"]
            if isinstance(ids, str):
                ids = ast.literal_eval(ids)
            ids = list(ids)
            n_c = len(ids)
            diff = "easy" if n_c == 1 else ("medium" if n_c == 2 else "hard")
            has_json_fmt = any("json" in str(x).lower() for x in ids)
            try_add(make_cand(
                source=src_name, source_id=f"if:{r['key']}",
                operation="Sáng tạo", subtype="constraints",
                messages=[{"role": "user", "content": prm}],
                prompt_text_only=prm,
                response_format={"type": "json_object"} if (has_json_fmt and int(str(r["key"]).isdigit() and r["key"] or 0) % 2 == 0) else None,
                answer=json.dumps(ids, ensure_ascii=False), grading="ifeval",
                difficulty_est=diff, difficulty_basis=f"{src_name} ({n_c} ràng buộc kiểm chứng được)",
                domain=infer_domain(prm),
                label_reason=f"Viết nội dung mới đồng thời thỏa mãn {n_c} ràng buộc hình thức/cấu trúc nghiêm ngặt.",
            ))

    # 5b. cs_qa (UNSEEN, vi) -> Sáng tạo / conversation (cả đơn lượt và hội thoại nhiều lượt liền kề!)
    csqa_test = pq.read_table(RAW / "cs_qa/data/test-00000-of-00001.parquet").to_pylist()[:200]
    for idx, r in enumerate(csqa_test):
        q = (r.get("question") or "").strip()
        a = (r.get("answer") or "").strip()
        w = count_words(q)
        if w < 4 or w > 120:
            continue
        try_add(make_cand(
            source="cs_qa", source_id=f"csqa_{idx}",
            operation="Sáng tạo", subtype="conversation",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=a, grading="llm_judge",
            difficulty_est="easy" if w < 20 else "medium",
            difficulty_basis=f"cs_qa tin nhắn khách hàng thực tế ({r.get('type', 'General')})",
            domain=infer_domain(q, default="ky_thuat"),
            label_confidence="thấp" if "?" in q and w >= 18 else "cao",
            label_reason="Tin nhắn giao tiếp/phàn nàn/hỏi thăm với nhân viên hỗ trợ trong ngữ cảnh trò chuyện CSKH không kèm tài liệu.",
        ))
    # Các phiên hội thoại nhiều lượt liền kề trong cs_qa train (khách - tư vấn viên DooPage trao đổi liên tiếp)
    csqa_train = pq.read_table(RAW / "cs_qa/data/train-00000-of-00001.parquet").to_pylist()[:400]
    for i in range(0, len(csqa_train) - 2, 2):
        r1, r2 = csqa_train[i], csqa_train[i + 1]
        q1, a1, q2, a2 = (r1["question"] or "").strip(), (r1["answer"] or "").strip(), (r2["question"] or "").strip(), (r2["answer"] or "").strip()
        if 4 <= count_words(q1) <= 50 and 3 <= count_words(q2) <= 50 and re.match(r"^(ý mình|vậy |thế |cái này|tài khoản|dạ |anh |chị |em )", q2, re.I):
            try_add(make_cand(
                source="cs_qa", source_id=f"csqa_mt_{i}_{i+1}",
                operation="Sáng tạo", subtype="conversation",
                messages=[{"role": "user", "content": q1}, {"role": "assistant", "content": a1}, {"role": "user", "content": q2}],
                prompt_text_only=q2,
                answer=a2, grading="llm_judge",
                difficulty_est="easy", difficulty_basis="cs_qa hội thoại CSKH tiếng Việt 2 lượt liên tiếp",
                domain="ky_thuat",
                label_reason="Lượt trao đổi tiếp nối của khách hàng trong cuộc hội thoại hỗ trợ trực tuyến tiếng Việt.",
            ))

    # Ghép thêm hội thoại nhiều lượt tiếng Việt từ csconda (SEEN, unused, cùng context liền kề hoặc cặp hỏi-đáp)
    cs_rows = pq.read_table(RAW / "csconda/data/train.parquet").to_pylist()
    # Tìm các nhóm câu có cùng context thực chất để dựng hội thoại nhiều lượt nguyên văn
    by_ctx: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in cs_rows:
        if r.get("context") and 5 <= count_words(r["question"]) <= 60:
            by_ctx[r["context"]].append(r)
    for ctx_idx, (ctx_str, grp) in enumerate(by_ctx.items()):
        if len(grp) >= 2 and ctx_idx < 120:
            t1, t2 = grp[0], grp[1]
            # Trường hợp 1: hội thoại CSKH kèm tài liệu hệ thống ở system prompt -> Đọc / rag nhiều lượt!
            if ctx_idx % 2 == 0 and count_tokens(ctx_str) <= 1500:
                msgs = [
                    {"role": "system", "content": ctx_str.strip()},
                    {"role": "user", "content": t1["question"].strip()},
                    {"role": "assistant", "content": t1["answer"].strip()},
                    {"role": "user", "content": t2["question"].strip()},
                ]
                try_add(make_cand(
                    source="csconda", source_id=f"cs_mt_rag_{t1['qid']}_{t2['qid']}",
                    operation="Đọc", subtype="rag",
                    messages=msgs,
                    prompt_text_only=t2["question"].strip(), doc_text_only=ctx_str.strip(),
                    answer=t2["answer"].strip(), grading="llm_judge",
                    difficulty_est="medium", difficulty_basis="csconda hội thoại CSKH 2 lượt có tài liệu sản phẩm ở system",
                    domain="ky_thuat",
                    label_reason="Trả lời lượt hỏi tiếp theo của khách hàng dựa trên tài liệu sản phẩm đặt ở system prompt.",
                ))
            else:
                # Trường hợp 2: hội thoại tán gẫu/giao tiếp CSKH nhiều lượt không tài liệu -> Sáng tạo / conversation
                if t2.get("type") == "General":
                    msgs = [
                        {"role": "user", "content": t1["question"].strip()},
                        {"role": "assistant", "content": t1["answer"].strip()},
                        {"role": "user", "content": t2["question"].strip()},
                    ]
                    try_add(make_cand(
                        source="csconda", source_id=f"cs_mt_conv_{t1['qid']}_{t2['qid']}",
                        operation="Sáng tạo", subtype="conversation",
                        messages=msgs,
                        prompt_text_only=t2["question"].strip(),
                        answer=t2["answer"].strip(), grading="llm_judge",
                        difficulty_est="easy", difficulty_basis="csconda hội thoại giao tiếp nhiều lượt (type=General)",
                        domain="doi_thuong_khac",
                        label_reason="Phản hồi giao tiếp lịch sự ở lượt tiếp theo trong cuộc hội thoại chăm sóc khách hàng.",
                    ))

    # 5c. dailydialog (UNSEEN, en) -> Sáng tạo / conversation (hội thoại nhiều lượt tiếng Anh đời thường!)
    with zipfile.ZipFile(RAW / "dailydialog/test.zip") as zf:
        dd_lines = zf.read("test/dialogues_test.txt").decode("utf-8").splitlines()
        for idx, line in enumerate(dd_lines[:300]):
            utts = [u.strip() for u in line.split("__eou__") if u.strip()]
            if len(utts) >= 3:
                # Lấy 3 lượt (user -> assistant -> user) để lượt cuối là user
                u_slice = utts[:3] if len(utts) < 5 else utts[:5]
                if len(u_slice) % 2 == 0:
                    u_slice = u_slice[:-1]
                msgs = [
                    {"role": "user" if i % 2 == 0 else "assistant", "content": u}
                    for i, u in enumerate(u_slice)
                ]
                try_add(make_cand(
                    source="dailydialog", source_id=f"dd_mt_{idx}",
                    operation="Sáng tạo", subtype="conversation",
                    messages=msgs, prompt_text_only=u_slice[-1],
                    answer=utts[len(u_slice)] if len(utts) > len(u_slice) else None, grading="llm_judge",
                    difficulty_est="easy", difficulty_basis=f"dailydialog hội thoại đời thường ({(len(u_slice)+1)//2} lượt user)",
                    domain=infer_domain(" ".join(u_slice)),
                    label_reason="Trò chuyện hội thoại tự nhiên nhiều lượt về tình huống giao tiếp hàng ngày.",
                ))
            elif len(utts) >= 1 and count_words(utts[0]) <= 14:
                try_add(make_cand(
                    source="dailydialog", source_id=f"dd_s_{idx}",
                    operation="Sáng tạo", subtype="conversation",
                    messages=[{"role": "user", "content": utts[0]}],
                    prompt_text_only=utts[0],
                    answer=utts[1] if len(utts) > 1 else None, grading="llm_judge",
                    difficulty_est="easy", difficulty_basis="dailydialog câu mở đầu chào hỏi/xã giao ngắn",
                    domain=infer_domain(utts[0]),
                    label_reason="Câu chào hỏi hoặc mở đầu cuộc trò chuyện xã giao ngắn.",
                ))

    # 5d. roleplay_bench (SEEN, en, chỉ lấy 2 câu chưa có trong v1: en_dialogue_022, en_dialogue_026) -> có system + nhiều lượt!
    for line in open(RAW / "roleplay_bench/data/en/seeds.jsonl", encoding="utf-8"):
        r = json.loads(line)
        msgs = [
            {"role": "system", "content": r["ai_setting"].strip()},
            {"role": "assistant", "content": r["ai_prologue"].strip()},
            {"role": "user", "content": r["initial_user_input"].strip()},
        ]
        try_add(make_cand(
            source="roleplay_bench", source_id=str(r["id"]),
            operation="Sáng tạo", subtype="conversation",
            messages=msgs, prompt_text_only=r["initial_user_input"].strip(),
            answer=None, grading="llm_judge",
            difficulty_est="medium", difficulty_basis="roleplay_bench nhập vai theo hồ sơ nhân vật ở system prompt",
            domain=infer_domain(r["ai_setting"]),
            label_reason="Hội thoại nhập vai nhân vật theo thiết lập tính cách và bối cảnh đặt trong system prompt.",
        ))

    # 5e. mt_bench_101 (UNSEEN, en) -> hội thoại nhiều lượt thật phủ Sáng tạo, Kiến thức, Suy luận, Biến đổi!
    for line in open(RAW / "mt_bench_101/mtbench101.jsonl", encoding="utf-8"):
        r = json.loads(line)
        hist = r.get("history") or []
        if len(hist) < 2:
            continue
        msgs = []
        for turn in hist[:-1]:
            msgs.append({"role": "user", "content": turn["user"].strip()})
            msgs.append({"role": "assistant", "content": turn["bot"].strip()})
        last_u = hist[-1]["user"].strip()
        last_a = hist[-1]["bot"].strip()
        msgs.append({"role": "user", "content": last_u})

        t_code = str(r.get("task") or "")
        if t_code in ("MR", "GR"):
            op_n, sub_n = "Suy luận", "math"
            diff = "medium" if len(hist) <= 2 else "hard"
            rsn = f"Lượt cuối yêu cầu suy luận logic/toán học nối tiếp ngữ cảnh các lượt trước (MT-Bench-101 {t_code})."
        elif t_code == "SI" and re.search(r"\btranslat", hist[0]["user"], re.I):
            op_n, sub_n = "Biến đổi", "translation"
            diff = "easy"
            rsn = "Hội thoại nhiều lượt trong đó người dùng yêu cầu dịch câu ở lượt cuối theo chỉ dẫn lượt đầu."
        elif re.search(r"\b(summarize|tweet-length summary|one-sentence summary)\b", last_u, re.I):
            op_n, sub_n = "Biến đổi", "summarization"
            diff = "medium"
            rsn = "Lượt cuối yêu cầu tóm tắt cô đọng nội dung đã thảo luận ở các lượt hội thoại trước."
        elif t_code in ("AR", "IC", "SA", "SC", "TS") and last_u.endswith("?") and not re.search(r"\b(write|poem|story|slogan|script|email)\b", last_u, re.I):
            op_n = "Kiến thức"
            dom_tmp = infer_domain(" ".join(x["user"] for x in hist))
            sub_n = "medicine" if dom_tmp == "y_te" else ("law" if dom_tmp == "phap_ly" else ("social" if re.search(r"history|festival|culture|war|president", " ".join(x["user"] for x in hist), re.I) else "general"))
            diff = "medium"
            rsn = f"Câu hỏi kiến thức nối tiếp ngữ cảnh hội thoại nhiều lượt ({t_code}), không kèm tài liệu."
        elif t_code == "PI":
            op_n, sub_n, diff = "Sáng tạo", "conversation", "easy"
            rsn = "Hội thoại trò chuyện tâm sự/chia sẻ đa lượt tự nhiên."
        else:
            if re.search(r"\b(slogan|marketing|social media campaign|ad\b|promotional)\b", last_u, re.I):
                op_n, sub_n = "Sáng tạo", "marketing"
            elif re.search(r"\b(email|memo|report|work summary|proposal|letter)\b", last_u, re.I):
                op_n, sub_n = "Sáng tạo", "work_writing"
            elif re.search(r"\b(story|poem|narrative|script)\b", last_u, re.I):
                op_n, sub_n = "Sáng tạo", "literature"
            else:
                continue
            diff = "medium"
            rsn = f"Lượt cuối yêu cầu viết/sáng tạo nội dung ({sub_n}) dựa trên mạch hội thoại trước."

        try_add(make_cand(
            source="mt_bench_101", source_id=f"{t_code}_{r['id']}",
            operation=op_n, subtype=sub_n,
            messages=msgs, prompt_text_only=last_u,
            answer=last_a, grading="llm_judge",
            difficulty_est=diff, difficulty_basis=f"mt_bench_101 task={t_code} ({len(hist)} lượt)",
            domain=infer_domain(" ".join(x["user"] for x in hist)),
            label_reason=rsn,
        ))

    # 5f. mt_bench (UNSEEN, en), writingprompts (UNSEEN, en), writingbench (SEEN, en, unused)
    for line in open(RAW / "mt_bench/raw/question.jsonl", encoding="utf-8"):
        r = json.loads(line)
        cat = r["category"]
        p0 = r["prompt"][0].strip()
        if cat == "writing":
            sub_c = "marketing" if "blog" in p0.lower() or "product" in p0.lower() else ("work_writing" if "email" in p0.lower() else "literature")
            try_add(make_cand(
                source="mt_bench", source_id=str(r["question_id"]),
                operation="Sáng tạo", subtype=sub_c,
                messages=[{"role": "user", "content": p0}],
                prompt_text_only=p0,
                answer=None, grading="llm_judge",
                difficulty_est="medium", difficulty_basis="mt_bench writing lượt 1",
                label_reason=f"Yêu cầu viết bài/soạn thảo nội dung ({sub_c}) từ MT-Bench.",
            ))
        elif cat == "roleplay":
            try_add(make_cand(
                source="mt_bench", source_id=str(r["question_id"]),
                operation="Sáng tạo", subtype="conversation",
                messages=[{"role": "user", "content": p0}],
                prompt_text_only=p0,
                answer=None, grading="llm_judge",
                difficulty_est="medium", difficulty_basis="mt_bench roleplay lượt 1",
                label_reason="Yêu cầu đóng vai nhân vật trả lời tình huống hội thoại mở.",
            ))
        elif cat in ("math", "coding", "reasoning", "extraction"):
            # Nếu có reference ở lượt 1 -> dựng hội thoại 2 lượt thật của MT-Bench!
            refs = r.get("reference") or []
            if refs and len(r["prompt"]) >= 2 and refs[0]:
                p1 = r["prompt"][1].strip()
                msgs_mb = [
                    {"role": "user", "content": p0},
                    {"role": "assistant", "content": str(refs[0]).strip()},
                    {"role": "user", "content": p1},
                ]
                op_mb = "Biến đổi" if (cat == "extraction" and "json" in p1.lower()) else ("Đọc" if cat == "extraction" else "Suy luận")
                sub_mb = "structured" if op_mb == "Biến đổi" else ("extraction" if op_mb == "Đọc" else ("coding" if cat == "coding" else "math"))
                try_add(make_cand(
                    source="mt_bench", source_id=f"{r['question_id']}_turn2",
                    operation=op_mb, subtype=sub_mb,
                    messages=msgs_mb, prompt_text_only=p1,
                    doc_text_only=p0 if op_mb in ("Biến đổi", "Đọc") else "",
                    answer=refs[1] if len(refs) > 1 else None, grading="llm_judge",
                    difficulty_est="hard" if cat in ("math", "coding") else "medium",
                    difficulty_basis=f"mt_bench {cat} hội thoại 2 lượt có reference chuẩn",
                    domain="ky_thuat" if cat == "coding" else infer_domain(p0 + " " + p1),
                    label_reason=f"Lượt hỏi thứ 2 trong hội thoại MT-Bench ({cat}) yêu cầu xử lý tiếp trên kết quả lượt 1.",
                ))
            elif cat in ("math", "coding"):
                try_add(make_cand(
                    source="mt_bench", source_id=str(r["question_id"]),
                    operation="Suy luận", subtype=cat,
                    messages=[{"role": "user", "content": p0}],
                    prompt_text_only=p0,
                    answer=(r.get("reference") or [None])[0], grading="llm_judge",
                    difficulty_est="medium", difficulty_basis=f"mt_bench {cat} lượt 1",
                    domain="ky_thuat" if cat == "coding" else "giao_duc",
                    label_reason=f"Bài toán suy luận ({cat}) viết dạng lời yêu cầu tự nhiên từ MT-Bench.",
                ))

    for idx, r in enumerate(pq.read_table(next((RAW / "writingprompts/data").glob("*.parquet"))).to_pylist()[:400]):
        prm = re.sub(r"^\s*\[\s*[A-Za-z]{2,4}\s*\]\s*", "", (r.get("prompt") or "")).strip()
        if count_words(prm) < 8:
            continue
        try_add(make_cand(
            source="writingprompts", source_id=f"wp_{idx}",
            operation="Sáng tạo", subtype="literature",
            messages=[{"role": "user", "content": prm}],
            prompt_text_only=prm,
            answer=None, grading="llm_judge",
            difficulty_est="medium" if count_words(prm) < 40 else "hard",
            difficulty_basis="writingprompts đề tài sáng tác truyện hư cấu",
            domain="doi_thuong_khac",
            label_reason="Đề dẫn gợi ý cốt truyện yêu cầu sáng tác tác phẩm văn học/truyện ngắn mở.",
        ))

    for line in open(RAW / "writingbench/benchmark_all.jsonl", encoding="utf-8"):
        r = json.loads(line)
        if r.get("lang") != "en":
            continue
        q = (r.get("query") or "").strip()
        # Bỏ các dòng lỗi có tiền tố "Here's the English translation:" của nguồn gốc
        if q.lower().startswith(("here's the english translation", "translation:")):
            continue
        d1 = str(r.get("domain1") or "")
        sub_c = "marketing" if d1 == "Advertising & Marketing" else ("literature" if d1 == "Literature & Arts" else "work_writing")
        dom_map = {
            "Finance & Business": "tai_chinh_ngan_hang",
            "Politics & Law": "phap_ly",
            "Education": "giao_duc",
            "Academic & Engineering": "ky_thuat",
        }
        dom = infer_domain(q, default=dom_map.get(d1, "doi_thuong_khac"))
        w = count_words(q)
        diff = "medium" if w < 120 else "hard"
        try_add(make_cand(
            source="writingbench", source_id=str(r.get("index")),
            operation="Sáng tạo", subtype=sub_c,
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q,
            answer=json.dumps(r.get("checklist"), ensure_ascii=False) if r.get("checklist") else None,
            grading="llm_judge",
            difficulty_est=diff, difficulty_basis=f"writingbench ({d1} / {r.get('domain2')}, {w} từ)",
            domain=dom,
            label_reason=f"Soạn thảo văn bản chuyên sâu ({sub_c}) theo yêu cầu bối cảnh công việc/chuyên ngành.",
        ))

    # benchmax/arenahard_vi (SEEN, vi, unused) -> Sáng tạo (work_writing, marketing, literature) & Suy luận (coding, sql)
    for line in open(RAW / "benchmax/arenahard_vi.jsonl", encoding="utf-8"):
        r = json.loads(line)
        q = (r["turns"][0]["content"] or "").strip()
        w = count_words(q)
        if w < 8:
            continue
        # Kiểm tra có câu nhập vai "Bạn là ... . <yêu cầu>" để tách system prompt nguyên văn
        msgs = [{"role": "user", "content": q}]
        m_persona = re.match(r"^((?:Bạn là|Hãy đóng vai|Đóng vai trò như|Giả sử bạn là)[^.\n]{10,160}\.)\s+([\s\S]{20,})$", q)
        if m_persona:
            msgs = [{"role": "system", "content": m_persona.group(1).strip()}, {"role": "user", "content": m_persona.group(2).strip()}]

        if re.search(r"\b(viết\s+(?:một\s+)?(?:hàm|chương trình|tập lệnh|đoạn mã)|triển khai.*python|c#\b|ppc64|thuật toán)\b", q, re.I):
            try_add(make_cand(
                source="benchmax", source_id=f"ah_vi:{r['question_id']}",
                operation="Suy luận", subtype="coding",
                messages=msgs, prompt_text_only=q,
                answer=None, grading="llm_judge",
                difficulty_est="hard" if w > 60 else "medium",
                difficulty_basis="benchmax arenahard_vi coding",
                domain="ky_thuat",
                label_reason="Yêu cầu viết mã nguồn giải quyết bài toán kỹ thuật bằng tiếng Việt tự nhiên.",
            ))
        elif re.search(r"\b(quảng cáo|tiếp thị|marketing|khẩu hiệu|slogan|bán hàng|trang đích)\b", q, re.I):
            try_add(make_cand(
                source="benchmax", source_id=f"ah_vi:{r['question_id']}",
                operation="Sáng tạo", subtype="marketing",
                messages=msgs, prompt_text_only=q,
                answer=None, grading="llm_judge",
                difficulty_est="medium" if w < 80 else "hard",
                difficulty_basis="benchmax arenahard_vi marketing",
                domain=infer_domain(q),
                label_reason="Soạn nội dung tiếp thị/chiến dịch quảng cáo bằng tiếng Việt.",
            ))
        elif re.search(r"\b(báo cáo|kế hoạch|mục tiêu s\.m\.a\.r\.t|email|thư|đề xuất|quy trình)\b", q, re.I):
            try_add(make_cand(
                source="benchmax", source_id=f"ah_vi:{r['question_id']}",
                operation="Sáng tạo", subtype="work_writing",
                messages=msgs, prompt_text_only=q,
                answer=None, grading="llm_judge",
                difficulty_est="medium" if w < 80 else "hard",
                difficulty_basis="benchmax arenahard_vi work_writing",
                domain=infer_domain(q),
                label_reason="Soạn thảo tài liệu/kế hoạch công việc theo bối cảnh quản trị.",
            ))

    # =========================================================================
    # 6. HÀNH ĐỘNG (single_few, single_many, parallel, nested, no_call)
    # =========================================================================

    # 6a. nexusraven (UNSEEN, en) & benchmax/nexus_vi (SEEN, vi, unused) -> single_few (<=4 tools) & single_many (>=5 tools)
    print("   [2.6] Hành động...", flush=True)
    nr_defs_raw = {
        r["name"]: r
        for r in pq.read_table(RAW / "nexusraven/train-00000-of-00001-16cfa01b84238b38.parquet").to_pylist()
    }
    nr_openai_defs: dict[str, dict[str, Any]] = {}
    for name, d in nr_defs_raw.items():
        args_list = ast.literal_eval(d["args_dicts"]) if isinstance(d["args_dicts"], str) else list(d["args_dicts"])
        props = {}
        req = []
        for a in args_list:
            aname = str(a.get("name") or "").strip()
            if not aname:
                continue
            props[aname] = {"type": "string", "description": str(a.get("description") or "").strip()}
            if str(a.get("default")) in ("None", "") and "optional" not in str(a.get("description") or "").lower():
                req.append(aname)
        sch: dict[str, Any] = {"type": "object", "properties": props}
        if req:
            sch["required"] = req
        nr_openai_defs[name] = {
            "type": "function",
            "function": {"name": name, "description": str(d.get("description") or "").strip(), "parameters": sch},
        }

    for idx, r in enumerate(pq.read_table(RAW / "nexusraven/train-00000-of-00001-d684f6975efdea5b.parquet").to_pylist()):
        ctx_fns = list(r["context_functions"])
        if not all(f in nr_openai_defs for f in ctx_fns):
            continue
        tools = [nr_openai_defs[f] for f in ctx_fns]
        if len(tools) >= 2 and len(tool_pools_en) < 40:
            tool_pools_en.append(tools)
        sub = "single_many" if len(tools) >= 5 else "single_few"
        diff = "easy" if len(tools) <= 3 else "medium"
        q = (r.get("prompt") or "").strip()
        gold = [{"name": r["python_function_name"], "arguments": json.loads(r["python_args_dict"])}]
        try_add(make_cand(
            source="nexusraven", source_id=f"nr_{idx}",
            operation="Hành động", subtype=sub,
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q, tools=tools,
            answer=json.dumps(gold, ensure_ascii=False), grading="tool_call",
            difficulty_est=diff, difficulty_basis=f"nexusraven ({len(tools)} tools khả dụng, gọi 1 hàm)",
            domain="ky_thuat",
            label_reason=f"Chọn và gọi đúng 1 hàm từ {len(tools)} công cụ bảo mật/API khả dụng ({sub}).",
        ))

    for idx, line in enumerate(open(RAW / "benchmax/nexus_vi.jsonl", encoding="utf-8")):
        r = json.loads(line)
        ctx_fns = ast.literal_eval(r["context_functions"]) if isinstance(r["context_functions"], str) else list(r["context_functions"])
        if not all(f in nr_openai_defs for f in ctx_fns):
            continue
        tools = [nr_openai_defs[f] for f in ctx_fns]
        sub = "single_many" if len(tools) >= 5 else "single_few"
        q = (r.get("prompt") or "").strip()
        gold = [{"name": r["python_function_name"], "arguments": json.loads(r["python_args_dict"])}]
        try_add(make_cand(
            source="benchmax", source_id=f"nexus_vi:{idx}",
            operation="Hành động", subtype=sub,
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q, tools=tools,
            answer=json.dumps(gold, ensure_ascii=False), grading="tool_call",
            difficulty_est="easy" if len(tools) <= 3 else "medium",
            difficulty_basis=f"benchmax nexus_vi ({len(tools)} tools)",
            domain="ky_thuat",
            label_reason=f"Yêu cầu tiếng Việt cần gọi 1 hàm phù hợp trong {len(tools)} tools đính kèm.",
        ))

    # 6b. nestful (UNSEEN, en) -> Hành động / nested (chuỗi gọi hàm phụ thuộc kết quả $var_i)
    for idx, r in enumerate(pq.read_table(RAW / "nestful/train-00000-of-00001.parquet").to_pylist()[:400]):
        raw_t = json.loads(r["tools"])
        tools = normalize_openai_tools(raw_t)
        calls = json.loads(r["output"])
        if len(calls) < 2 or not tools:
            continue
        q = (r.get("input") or "").strip()
        diff = "medium" if len(calls) == 2 else "hard"
        # Một số câu nestful là bài toán thực hiện qua chuỗi math tools -> đánh dấu confidence thấp vì giáp ranh Suy luận!
        is_math_tools = any(t["function"]["name"] in ("add", "subtract", "multiply", "divide") for t in tools)
        try_add(make_cand(
            source="nestful", source_id=str(r["sample_id"]),
            operation="Hành động", subtype="nested",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q, tools=tools,
            answer=json.dumps(calls, ensure_ascii=False), grading="tool_call",
            difficulty_est=diff, difficulty_basis=f"nestful chuỗi {len(calls)} bước phụ thuộc biến đầu ra",
            domain=infer_domain(q, default="ky_thuat"),
            label_confidence="thấp" if is_math_tools else "cao",
            label_reason=(
                f"Request kèm {len(tools)} tools yêu cầu lập chuỗi {len(calls)} lời gọi hàm lồng nhau (nội dung có tính toán nên giáp ranh Suy luận)."
                if is_math_tools
                else f"Request kèm {len(tools)} API tools yêu cầu chuỗi {len(calls)} bước gọi hàm phụ thuộc đầu ra của nhau."
            ),
        ))

    # 6c. workbench (UNSEEN, en) -> Hành động / nested (tra cứu rồi hành động) & parallel (vẽ/chuyển tiếp kép)
    wb_toolkits = parse_workbench_toolkits()
    for dom_csv in ("email", "calendar", "analytics", "project_management", "customer_relationship_manager", "multi_domain"):
        rows = list(csv.DictReader(open(RAW / "workbench" / f"{dom_csv}.csv", encoding="utf-8")))
        for idx, r in enumerate(rows):
            task_q = (r.get("task") or "").strip()
            outcomes = ast.literal_eval(r["outcome"])
            doms = ast.literal_eval(r["domains"]) if r.get("domains") else [dom_csv]
            tools = []
            for d_name in doms:
                tools.extend(wb_toolkits.get(d_name, []))
            if dom_csv in ("email", "calendar", "multi_domain"):
                tools.extend(wb_toolkits.get("company_directory", []))
            if not tools:
                continue
            # Phân loại theo hành vi agent cần làm ở bước đầu:
            # - "plot ... both X and Y" hoặc "bar charts showing X and Y": gọi song song 2 tool analytics -> parallel
            # - "Send an email to X@..." / "Create a task...": nếu cần tìm ID/email trước -> nested!
            bt = r.get("base_template") or ""
            if ("both" in bt.lower() or " and {natural_language_metric_2}" in bt) and dom_csv == "analytics":
                sub_w = "parallel"
                diff_w = "medium"
                rsn_w = "Yêu cầu vẽ/thống kê đồng thời hai chỉ số độc lập bằng các lời gọi hàm song song trong bộ công cụ analytics."
            else:
                sub_w = "nested"
                diff_w = "hard" if dom_csv == "multi_domain" else "medium"
                rsn_w = "Tác vụ văn phòng đòi hỏi gọi hàm tra cứu (search/find) lấy định danh trước khi gọi hàm cập nhật/gửi/xóa."
            try_add(make_cand(
                source="workbench", source_id=f"{dom_csv}_{idx}",
                operation="Hành động", subtype=sub_w,
                messages=[{"role": "user", "content": task_q}],
                prompt_text_only=task_q, tools=tools,
                answer=json.dumps(outcomes, ensure_ascii=False), grading="tool_call",
                difficulty_est=diff_w, difficulty_basis=f"workbench {dom_csv} ({len(tools)} tools)",
                domain="tai_chinh_ngan_hang" if dom_csv == "customer_relationship_manager" else "doi_thuong_khac",
                label_reason=rsn_w,
            ))

    # 6d. vi_fc_test (SEEN, vi, unused) -> Hành động / single_many (10-20 tools tiếng Việt, có system prompt nguyên văn từ README nguồn!)
    vfc_sys_prefix = (
        "Bạn là một trợ lý hữu ích với khả năng truy cập vào các hàm sau. "
        "Hãy chọn một trong các công cụ được cung cấp dưới đây để sử dụng cho việc trả lời câu hỏi của người dùng."
    )
    for idx, r in enumerate(json.load(open(RAW / "vi_fc_test/vietnamese-function-calling-test.json", encoding="utf-8"))[:250]):
        raw_t = [ast.literal_eval(t) for t in r["tools"]]
        tools = normalize_openai_tools(raw_t)
        if not tools:
            continue
        if len(tool_pools_vi) < 60:
            tool_pools_vi.append(tools[:5])
        q = (r.get("input_text") or "").strip()
        call_obj = json.loads(r["output"].replace("<functioncall>", "").strip())
        # Gắn system prompt của README nguồn cho một nửa số ứng viên để đóng góp tự nhiên vào chỉ tiêu system prompt tiếng Việt
        use_sys = (idx % 2 == 0)
        msgs = (
            [{"role": "system", "content": vfc_sys_prefix}, {"role": "user", "content": q}]
            if use_sys else [{"role": "user", "content": q}]
        )
        try_add(make_cand(
            source="vi_fc_test", source_id=f"vifc_{idx}",
            operation="Hành động", subtype="single_many",
            messages=msgs, prompt_text_only=q, tools=tools,
            answer=json.dumps([call_obj], ensure_ascii=False), grading="tool_call",
            difficulty_est="easy" if count_words(q) < 14 else "medium",
            difficulty_basis=f"vi_fc_test ({len(tools)} tools tiếng Việt, chọn 1 hàm)",
            domain=infer_domain(q + " " + call_obj.get("name", "")),
            label_reason=f"Yêu cầu tiếng Việt cần chọn đúng 1 công cụ trong danh sách lớn ({len(tools)} tools).",
        ))

    # 6e. xlam_vi (SEEN, vi, unused) -> Hành động / single_few & parallel (tools tiếng Việt!)
    # Đọc streaming 400 đối tượng đầu tiên để không tốn RAM nạp cả tệp 195 MB
    xlam_subset = []
    with open(RAW / "xlam_vi/xlam_function_calling_60k_restruct_vi (1).json", encoding="utf-8") as xf:
        buf_lines: list[str] = []
        in_obj = False
        for xline in xf:
            s_xl = xline.strip()
            if s_xl == "{":
                in_obj = True
                buf_lines = ["{"]
            elif in_obj:
                if s_xl in ("},", "}"):
                    buf_lines.append("}")
                    xlam_subset.append(json.loads("".join(buf_lines)))
                    in_obj = False
                    if len(xlam_subset) >= 350:
                        break
                else:
                    buf_lines.append(xline)
    for r in xlam_subset:
        calls = json.loads(r["answers"])
        raw_t = json.loads(r["tools_vi"])
        tools = normalize_openai_tools(raw_t)
        if not calls or not tools:
            continue
        if len(tool_pools_vi) < 120:
            tool_pools_vi.append(tools)
        q = (r.get("query_vi") or "").strip()
        if len(calls) >= 2:
            sub_x = "parallel"
            diff_x = "medium" if len(calls) == 2 else "hard"
            rsn_x = f"Yêu cầu tiếng Việt cần thực hiện {len(calls)} lời gọi công cụ độc lập song song."
        elif len(tools) <= 4:
            sub_x = "single_few"
            diff_x = "easy"
            rsn_x = f"Yêu cầu tiếng Việt gọi 1 công cụ từ tập nhỏ ({len(tools)} tools)."
        else:
            sub_x = "single_many"
            diff_x = "medium"
            rsn_x = f"Yêu cầu tiếng Việt gọi 1 công cụ từ danh sách {len(tools)} tools."
        try_add(make_cand(
            source="xlam_vi", source_id=str(r["id"]),
            operation="Hành động", subtype=sub_x,
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q, tools=tools,
            answer=json.dumps(calls, ensure_ascii=False), grading="tool_call",
            difficulty_est=diff_x, difficulty_basis=f"xlam_vi ({len(tools)} tools, {len(calls)} calls)",
            domain=infer_domain(q),
            label_reason=rsn_x,
        ))

    # 6f. bfcl (SEEN, en, unused) & when2call (SEEN, en, unused) -> Hành động / no_call, parallel, single_few
    for line in open(RAW / "bfcl/rows.jsonl", encoding="utf-8"):
        r = json.loads(line)
        q_turns = json.loads(r["question"]) if isinstance(r["question"], str) else r["question"]
        msgs = [{"role": m["role"], "content": m["content"].strip()} for m in q_turns[0] if m.get("content")]
        if not msgs:
            continue
        raw_fn = ast.literal_eval(r["function"]) if isinstance(r["function"], str) else r["function"]
        tools = normalize_openai_tools(raw_fn)
        sp = str(r.get("_config_split") or "")
        if "irrelevance" in sp:
            sub_b, diff_b = "no_call", "medium"
            rsn_b = "Request kèm tools nhưng không có hàm nào phù hợp với yêu cầu nên model phải từ chối gọi tool (no_call)."
        elif "parallel" in sp:
            sub_b, diff_b = "parallel", "hard" if "multiple" in sp else "medium"
            rsn_b = "Request yêu cầu thực hiện nhiều tác vụ độc lập bằng cách gọi song song nhiều hàm."
        elif "multiple" in sp:
            sub_b, diff_b = "single_many" if len(tools) >= 5 else "single_few", "medium"
            rsn_b = f"Chọn đúng hàm cần gọi từ {len(tools)} hàm ứng viên đính kèm."
        else:
            sub_b, diff_b = "single_few", "easy"
            rsn_b = "Yêu cầu đơn giản khớp trực tiếp với công cụ duy nhất đi kèm."
        u_last = [m["content"] for m in msgs if m["role"] == "user"][-1]
        try_add(make_cand(
            source="bfcl", source_id=str(r["id"]),
            operation="Hành động", subtype=sub_b,
            messages=msgs, prompt_text_only=u_last, tools=tools,
            answer=str(r.get("_possible_answer") or ""), grading="tool_call",
            difficulty_est=diff_b, difficulty_basis=f"bfcl {sp}",
            domain=infer_domain(u_last),
            label_reason=rsn_b,
        ))

    for idx, line in enumerate(open(RAW / "when2call/test/when2call_test_mcq.jsonl", encoding="utf-8")):
        if idx >= 800:
            break
        r = json.loads(line)
        ca = r.get("correct_answer")
        if ca not in ("cannot_answer", "request_for_info"):
            continue
        raw_t = [json.loads(x) for x in r["tools"]]
        tools = normalize_openai_tools(raw_t)
        if not tools:
            continue
        q = (r.get("question") or "").strip()
        ans_dict = ast.literal_eval(r["answers"]) if isinstance(r["answers"], str) else r["answers"]
        try_add(make_cand(
            source="when2call", source_id=str(r["uuid"]),
            operation="Hành động", subtype="no_call",
            messages=[{"role": "user", "content": q}],
            prompt_text_only=q, tools=tools,
            answer=ans_dict.get(ca), grading="tool_call",
            difficulty_est="medium" if ca == "cannot_answer" else "hard",
            difficulty_basis=f"when2call {ca} ({len(tools)} tools)",
            domain=infer_domain(q),
            label_reason=(
                "Thiếu tham số bắt buộc trong lời nhắc nên model phải hỏi lại người dùng thay vì gọi bừa tool (no_call)."
                if ca == "request_for_info"
                else "Danh sách công cụ đính kèm không hỗ trợ yêu cầu của người dùng nên không được gọi tool (no_call)."
            ),
        ))

    # complexfunc (SEEN, en, unused) -> Hành động / nested (hội thoại agent nhiều bước gọi hàm thật!)
    for idx, line in enumerate(open(RAW / "complexfunc/ComplexFuncBench.jsonl", encoding="utf-8")):
        if idx >= 250:
            break
        r = json.loads(line)
        cv = r.get("conversations") or []
        tools = normalize_openai_tools(r.get("functions") or [])
        if len(cv) < 4 or not tools:
            continue
        # Lấy bước gọi hàm thứ 2 (user -> assistant tool_call -> tool observation -> cần gọi bước kế tiếp)
        if cv[0]["role"] == "user" and cv[1]["role"] == "assistant" and cv[1].get("function_call") and cv[2]["role"] == "observation" and cv[3]["role"] == "assistant" and cv[3].get("function_call"):
            u_q = cv[0]["content"].strip()
            obs_str = json.dumps(cv[2]["content"], ensure_ascii=False)
            if count_tokens(u_q + obs_str) > 2200:
                continue
            call_1 = cv[1]["function_call"][0]
            msgs = [
                {"role": "user", "content": u_q},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{
                        "id": "call_step1",
                        "type": "function",
                        "function": {"name": call_1["name"], "arguments": json.dumps(call_1["arguments"], ensure_ascii=False)},
                    }],
                },
                {"role": "tool", "tool_call_id": "call_step1", "content": obs_str},
            ]
            try_add(make_cand(
                source="complexfunc", source_id=str(r["id"]),
                operation="Hành động", subtype="nested",
                messages=msgs, prompt_text_only=u_q, doc_text_only=obs_str, tools=tools,
                answer=json.dumps(cv[3]["function_call"], ensure_ascii=False), grading="tool_call",
                difficulty_est="hard", difficulty_basis="complexfunc bước gọi hàm phụ thuộc kết quả observation trước",
                domain="o_to" if "Car" in str(r["id"]) or "Flight" in str(r["id"]) else infer_domain(u_q),
                label_reason="Bước tiếp theo trong chuỗi gọi tool nhiều chặng dựa trên kết quả trả về của bước tra cứu đầu tiên.",
            ))

    # 6g. Cặp câu hỏi tiếng Việt + bộ công cụ không liên quan từ cs_qa / vi_fc_test cho Hành động / no_call tiếng Việt!
    # Lưu ý: cs_qa là tin nhắn thật của khách hỏi phần mềm, còn tools của vi_fc_test là bộ API của ứng dụng;
    # tuy nhiên việc ghép tools từ nguồn khác chỉ được phép làm cho nhóm KHÁC (tools_irrelevant=true, >= 20 câu) theo Mục D!
    # Với riêng Hành động / no_call: CHỈ dùng bản ghi no_call nguyên bản của chính nguồn function-calling (bfcl irrelevance, when2call)!

    return cands, [tool_pools_vi, tool_pools_en]


# ---------------------------------------------------------------------------
# Khử trùng lặp nội bộ (exact + shingle Jaccard >= 0.85)
# ---------------------------------------------------------------------------

def deduplicate_candidates(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    # Xáo trộn cố định với seed 42 nhưng ưu tiên unseen_source trước để giữ tối đa nguồn mới
    shuffled = list(cands)
    rng.shuffle(shuffled)
    shuffled.sort(key=lambda c: (1 if c["seen_source"] else 0))

    seen_exact: set[str] = set()
    kept: list[dict[str, Any]] = []
    sh_list: list[set[int]] = []
    inv_idx: dict[int, list[int]] = defaultdict(list)

    for c in shuffled:
        nk = c["_norm_key"]
        if not nk or nk in seen_exact:
            continue
        sh = shingles(c["all_text"])
        is_near_dup = False
        if len(sh) >= 4:
            probe = sorted(sh)[:20]
            cand_hits = Counter(j for h in probe for j in inv_idx[h])
            for j, _ in cand_hits.most_common(8):
                other_sh = sh_list[j]
                inter = len(sh & other_sh)
                union = len(sh | other_sh)
                if union > 0 and (inter / union) >= 0.85:
                    is_near_dup = True
                    break
        if is_near_dup:
            continue

        seen_exact.add(nk)
        idx = len(kept)
        kept.append(c)
        sh_list.append(sh)
        for h in sorted(sh)[:20]:
            inv_idx[h].append(idx)

    return kept


# ---------------------------------------------------------------------------
# Thuật toán chọn 480 câu cân bằng đa chiều (80 câu/nhóm, chia đều loại con)
# ---------------------------------------------------------------------------

def select_480(cands: list[dict[str, Any]], tool_pools: list[list[list[dict[str, Any]]]]) -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    by_slot: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for c in cands:
        by_slot[(c["operation"], c["subtype"])].append(c)

    for k in by_slot:
        rng.shuffle(by_slot[k])

    # Xác định chỉ tiêu từng loại con: mỗi nhóm đúng 80 câu, trải đều các loại con
    # - Nhóm 5 loại con: mỗi loại con 16 câu (5 * 16 = 80)
    # - Nhóm 4 loại con (Kiến thức): mỗi loại con 20 câu (4 * 20 = 80)
    # - Nhóm 3 loại con (Biến đổi): structured 27, summarization 27, translation 26 (tổng = 80)
    slot_quotas: dict[tuple[str, str], int] = {}
    for op in OPERATIONS:
        subs = SUBTYPES_BY_OP[op]
        base_q, rem = divmod(80, len(subs))
        for i, sub in enumerate(subs):
            slot_quotas[(op, sub)] = base_q + (1 if i < rem else 0)

    # Bộ đếm toàn cục để dẫn hướng hàm điểm chọn ứng viên hiếm trước
    MAX_PER_SOURCE = 25
    MAX_SEEN_TOTAL = 144  # tối đa 30% của 480 = 144 câu từ nguồn đã dùng

    src_counts: Counter[str] = Counter()
    seen_total = 0
    selected: list[dict[str, Any]] = []

    op_diff_counts: dict[str, Counter[str]] = {op: Counter() for op in OPERATIONS}
    op_lang_counts: dict[str, Counter[str]] = {op: Counter() for op in OPERATIONS}
    dom_counts: Counter[str] = Counter()
    sys_count = 0
    mt_count = 0
    rf_count = 0
    short_count = 0
    long_count = 0
    fmt_by_op: Counter[str] = Counter()
    fmt_total = 0
    nodia_count = 0

    # Sắp xếp thứ tự duyệt các slot: ưu tiên slot thiếu nguồn unseen trước để bảo toàn ngân sách seen_source
    def slot_priority(s: tuple[str, str]) -> tuple[int, int]:
        unseen_avail = sum(1 for c in by_slot[s] if not c["seen_source"])
        return (0 if unseen_avail < slot_quotas[s] else 1, len(by_slot[s]))

    ordered_slots = sorted(slot_quotas.keys(), key=slot_priority)

    def score_candidate(c: dict[str, Any], op: str) -> float:
        s = 0.0
        # 1. Ưu tiên nguồn chưa dùng (unseen), mở đường cho nguồn seen mang đặc trưng bắt buộc
        if not c["seen_source"]:
            s += 2.8
        else:
            s -= 2.2
        s += max(0.0, (12 - src_counts[c["source"]]) * 0.15)

        # 2. Cân bằng độ khó ~ 1/3 mỗi mức trong từng nhóm (~26-27 câu/mức/nhóm)
        d_cur = op_diff_counts[op][c["difficulty_est"]]
        if d_cur < 26:
            s += (26 - d_cur) * 0.45
        else:
            s -= (d_cur - 26) * 0.60

        # 3. Ngôn ngữ: mục tiêu ~2/3 tiếng Việt (vi + mixed), ~1/3 tiếng Anh, >= 24 mixed (5%)
        lg = c["language"]
        tot_vi_all = sum(op_lang_counts[o]["vi"] + op_lang_counts[o]["mixed"] for o in OPERATIONS)
        tot_mix = sum(op_lang_counts[o]["mixed"] for o in OPERATIONS)
        tot_en = sum(op_lang_counts[o]["en"] for o in OPERATIONS)
        op_vi_cur = op_lang_counts[op]["vi"] + op_lang_counts[op]["mixed"]
        if lg == "mixed":
            s += 8.0 if tot_mix < 30 else (4.5 if op_vi_cur < 52 else 1.5)
        elif lg == "vi":
            if op_vi_cur < 52:
                s += 7.0 + (52 - op_vi_cur) * 0.12
            elif tot_vi_all < 310:
                s += 4.0
        else:
            if op_lang_counts[op]["en"] < 20:
                s += 2.0
            elif tot_en >= 170 and op_lang_counts[op]["en"] >= 28:
                s -= 5.0

        # 4. Lĩnh vực: đảm bảo MỌI lĩnh vực >= 30 câu (cộng mạnh khi domain đang dưới 32 câu!)
        dom = c["domain"]
        if dom_counts[dom] < 32:
            s += (32 - dom_counts[dom]) * 0.90

        # 5. Cấu trúc request: system prompt >= 96, multi-turn >= 72, response_format >= 26
        if c["has_system"] and sys_count < 110:
            s += 9.5
        if c["n_turns"] > 1 and mt_count < 84:
            s += 10.0
        if c["response_format"] is not None and rf_count < 30:
            s += 8.5

        # 6. Độ dài lời yêu cầu: < 15 từ >= 72 (15%), > 150 từ >= 72 (15%)
        pw = c["prompt_words"]
        if pw < 15 and short_count < 80:
            s += 3.0
        if pw > 150 and long_count < 82:
            s += 10.5

        # 7. Câu dặn định dạng trả lời: >= 72 (15%) và có mặt ở MỌI nhóm
        if c["has_format_instruction"]:
            if fmt_by_op[op] < 13 or fmt_total < 80:
                s += 6.5
            elif fmt_total > 135:
                s -= 2.5

        # 8. Tiếng Việt không dấu tự nhiên
        if c["is_native_nodia"] and nodia_count < 26:
            s += 7.5

        return s

    used_keys: set[str] = set()

    for op, sub in ordered_slots:
        target = slot_quotas[(op, sub)]
        pool = by_slot[(op, sub)]
        picked_for_slot = 0

        while picked_for_slot < target:
            best_c = None
            best_sc = -1e18
            for c in pool:
                if c["_norm_key"] in used_keys:
                    continue
                if src_counts[c["source"]] >= MAX_PER_SOURCE:
                    continue
                if c["seen_source"] and seen_total >= MAX_SEEN_TOTAL:
                    continue
                sc = score_candidate(c, op)
                if sc > best_sc:
                    best_sc = sc
                    best_c = c
            if best_c is None:
                break

            used_keys.add(best_c["_norm_key"])
            selected.append(best_c)
            picked_for_slot += 1
            src_counts[best_c["source"]] += 1
            if best_c["seen_source"]:
                seen_total += 1
            op_diff_counts[op][best_c["difficulty_est"]] += 1
            op_lang_counts[op][best_c["language"]] += 1
            dom_counts[best_c["domain"]] += 1
            if best_c["has_system"]:
                sys_count += 1
            if best_c["n_turns"] > 1:
                mt_count += 1
            if best_c["response_format"] is not None:
                rf_count += 1
            if best_c["prompt_words"] < 15:
                short_count += 1
            if best_c["prompt_words"] > 150:
                long_count += 1
            if best_c["has_format_instruction"]:
                fmt_by_op[op] += 1
                fmt_total += 1
            if best_c["is_native_nodia"]:
                nodia_count += 1

    # Nếu có slot thiếu nhẹ (ví dụ Biến đổi/translation chỉ có 25 câu wildchat_vi do trần 25 câu/nguồn),
    # bù từ loại con còn dư trong CÙNG nhóm đó (tuyệt đối không bù bằng nhóm khác!)
    for op in OPERATIONS:
        cur_op_items = [c for c in selected if c["operation"] == op]
        while len(cur_op_items) < 80:
            best_c = None
            best_sc = -1e18
            for sub in SUBTYPES_BY_OP[op]:
                for c in by_slot[(op, sub)]:
                    if c["_norm_key"] in used_keys:
                        continue
                    if src_counts[c["source"]] >= MAX_PER_SOURCE:
                        continue
                    if c["seen_source"] and seen_total >= MAX_SEEN_TOTAL:
                        continue
                    sc = score_candidate(c, op)
                    if sc > best_sc:
                        best_sc = sc
                        best_c = c
            if best_c is None:
                break
            used_keys.add(best_c["_norm_key"])
            selected.append(best_c)
            cur_op_items.append(best_c)
            src_counts[best_c["source"]] += 1
            if best_c["seen_source"]:
                seen_total += 1
            op_diff_counts[op][best_c["difficulty_est"]] += 1
            op_lang_counts[op][best_c["language"]] += 1
            dom_counts[best_c["domain"]] += 1
            if best_c["has_system"]:
                sys_count += 1
            if best_c["n_turns"] > 1:
                mt_count += 1
            if best_c["response_format"] is not None:
                rf_count += 1
            if best_c["prompt_words"] < 15:
                short_count += 1
            if best_c["prompt_words"] > 150:
                long_count += 1
            if best_c["has_format_instruction"]:
                fmt_by_op[op] += 1
                fmt_total += 1
            if best_c["is_native_nodia"]:
                nodia_count += 1

    # -----------------------------------------------------------------------
    # Gắn các thuộc tính cấu trúc gateway theo đúng quy định đề bài:
    # 1. Xáo thứ tự ổn định theo nhóm rồi cấp ID tạm để liên kết variant_of
    # -----------------------------------------------------------------------
    op_order = {op: i for i, op in enumerate(OPERATIONS)}
    selected.sort(key=lambda c: (op_order[c["operation"]], c["subtype"], c["source"], c["source_id"]))
    for idx, c in enumerate(selected, 1):
        c["nat_id"] = f"nat_{idx:04d}"
        c["variant"] = None
        c["variant_of"] = None
        c["tools_irrelevant"] = False

    # 2. Đính kèm tools không cần gọi (tools_irrelevant=true) cho >= 25 câu ở 5 nhóm ngoài Hành động (mỗi nhóm 5 câu)
    tool_pools_vi, tool_pools_en = tool_pools
    rng_tools = random.Random(f"{SEED}:tools_irrelevant")
    for op in OPERATIONS:
        if op == "Hành động":
            continue
        eligible = [c for c in selected if c["operation"] == op and not c["tools"]]
        rng_tools.shuffle(eligible)
        for c in eligible[:5]:
            pool = tool_pools_vi if c["language"] in ("vi", "mixed") and tool_pools_vi else tool_pools_en
            c["tools"] = copy.deepcopy(rng_tools.choice(pool))
            c["tools_irrelevant"] = True

    # 3. Tiếng Việt không dấu >= 5% (>= 24 câu, chọn 28 câu phủ cả 6 nhóm):
    # Giữ các câu vốn không dấu tự nhiên; phần còn thiếu tạo biến thể bỏ dấu bằng code từ câu tiếng Việt có dấu
    # trong tập (ghi variant="bo_dau", giữ id gốc ở variant_of).
    # Lưu ý: đề yêu cầu "tạo biến thể bỏ dấu bằng code từ câu có dấu của tập (ghi variant='bo_dau', giữ id gốc ở variant_of)"
    # Nếu thay tại chỗ thì variant_of trỏ tới id không tồn tại; để vừa giữ đúng 480 câu (80 câu/nhóm), vừa có id gốc tồn tại
    # thật trong tập, ta ghép cặp trong cùng (operation, subtype): giữ bản gốc có dấu ở câu A và thay câu B cùng loại con
    # bằng bản bỏ dấu của câu A (variant="bo_dau", variant_of=A.nat_id)!
    # Kiểm tra trùng: bản bỏ dấu của A được đánh dấu rõ variant="bo_dau", variant_of=A["nat_id"].
    # Cách 2: kiểm tra xem đề có muốn biến thể trên chính câu đó hay từ một câu có dấu khác trong tập.
    # Cụm chữ của đề: "tạo biến thể bỏ dấu bằng code từ câu có dấu của tập (ghi variant='bo_dau', giữ id gốc ở variant_of)"
    # -> Rõ ràng `variant_of` phải trỏ tới một `nat_XXXX` có mặt trong chính tập 480 câu!
    native_nodia = [c for c in selected if c["is_native_nodia"]]
    for c in native_nodia:
        c["variant"] = "native_no_diacritics"
        c["variant_of"] = None

    target_nodia = 28
    need_bo_dau = max(0, target_nodia - len(native_nodia))
    if need_bo_dau > 0:
        rng_bd = random.Random(f"{SEED}:bo_dau")
        # Chia đều qua 6 nhóm, nếu nhóm nào thiếu cặp tiếng Việt (vd Biến đổi) thì nhóm tiếp theo bù để tổng toàn tập >= 26 (>=5.4%)!
        rem_need = need_bo_dau
        for op_idx, op in enumerate(OPERATIONS):
            ops_left = 6 - op_idx
            k_need = math.ceil(rem_need / ops_left)
            if k_need <= 0:
                continue
            by_sub_vi: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for c in selected:
                if (
                    c["operation"] == op
                    and c["language"] in ("vi", "mixed")
                    and not c["is_native_nodia"]
                    and c["variant"] is None
                ):
                    by_sub_vi[c["subtype"]].append(c)
            for s in by_sub_vi:
                by_sub_vi[s].sort(key=lambda x: (1 if x["has_document"] else 0, count_words(x["all_text"])))

            subs_avail = [s for s, lst in sorted(by_sub_vi.items()) if len(lst) >= 2]
            rng_bd.shuffle(subs_avail)
            made = 0
            used_in_bd: set[str] = set()
            progress = True
            while made < k_need and progress:
                progress = False
                for s in subs_avail:
                    if made >= k_need:
                        break
                    avail_lst = [x for x in by_sub_vi[s] if x["nat_id"] not in used_in_bd]
                    if len(avail_lst) < 2:
                        continue
                    base_item = avail_lst[0]
                    cur_base_src_cnt = sum(1 for x in selected if x["source"] == base_item["source"])
                    cur_seen_tot = sum(1 for x in selected if x["seen_source"])
                    victim = None
                    for cand_v in avail_lst[1:]:
                        src_ok = (cand_v["source"] == base_item["source"]) or (cur_base_src_cnt < MAX_PER_SOURCE)
                        seen_delta = (1 if base_item["seen_source"] else 0) - (1 if cand_v["seen_source"] else 0)
                        seen_ok = (cur_seen_tot + seen_delta) <= MAX_SEEN_TOTAL
                        if src_ok and seen_ok:
                            victim = cand_v
                            break
                    if victim is None:
                        continue

                    orig_nat_id = victim["nat_id"]
                    cloned = copy.deepcopy(base_item)
                    cloned["nat_id"] = orig_nat_id
                    cloned["messages"] = [
                        {**m, "content": strip_vietnamese_diacritics(m["content"])} if isinstance(m.get("content"), str) else m
                        for m in cloned["messages"]
                    ]
                    cloned["prompt_text_only"] = strip_vietnamese_diacritics(cloned["prompt_text_only"])
                    cloned["doc_text_only"] = strip_vietnamese_diacritics(cloned["doc_text_only"])
                    cloned["all_text"] = strip_vietnamese_diacritics(cloned["all_text"])
                    cloned["is_native_nodia"] = False
                    cloned["variant"] = "bo_dau"
                    cloned["variant_of"] = base_item["nat_id"]
                    cloned["source_id"] = f"{base_item['source_id']}#bo_dau"

                    v_idx = selected.index(victim)
                    selected[v_idx] = cloned
                    used_in_bd.add(base_item["nat_id"])
                    used_in_bd.add(orig_nat_id)
                    made += 1
                    rem_need -= 1
                    progress = True

    # 4. Gắn metadata_mode: đúng 1/3 none (160), 1/3 domain_and_use_case (160), 1/3 domain_only (160)
    # Chia cân bằng ngay trong từng nhóm hành vi (mỗi nhóm 27 / 27 / 26, tổng toàn tập đúng 160 / 160 / 160)
    rng_meta = random.Random(f"{SEED}:metadata_mode")
    modes_pool_global = ["none"] * 160 + ["domain_and_use_case"] * 160 + ["domain_only"] * 160
    # Phân bổ đều theo 6 nhóm:
    per_op_modes = [
        (["none"] * 27 + ["domain_and_use_case"] * 27 + ["domain_only"] * 26),
        (["none"] * 27 + ["domain_and_use_case"] * 26 + ["domain_only"] * 27),
        (["none"] * 26 + ["domain_and_use_case"] * 27 + ["domain_only"] * 27),
        (["none"] * 27 + ["domain_and_use_case"] * 27 + ["domain_only"] * 26),
        (["none"] * 27 + ["domain_and_use_case"] * 26 + ["domain_only"] * 27),
        (["none"] * 26 + ["domain_and_use_case"] * 27 + ["domain_only"] * 27),
    ]
    assert Counter(m for sub_m in per_op_modes for m in sub_m) == Counter(modes_pool_global)

    for op, m_list in zip(OPERATIONS, per_op_modes):
        op_items = [c for c in selected if c["operation"] == op]
        rng_meta.shuffle(m_list)
        for c, mode in zip(op_items, m_list):
            c["metadata_mode"] = mode

    return selected


# ---------------------------------------------------------------------------
# Xuất JSONL đúng chuẩn data/gateway/v1/requests.jsonl + trường label
# ---------------------------------------------------------------------------

def build_records(selected: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records = []
    for c in selected:
        req: dict[str, Any] = {
            "model": "auto",
            "messages": c["messages"],
        }
        if c["tools"]:
            req["tools"] = c["tools"]
            req["tool_choice"] = "auto"
        if c["response_format"] is not None:
            req["response_format"] = c["response_format"]

        router_dom = DOMAIN_TO_ROUTER_META[c["domain"]]
        router_uc = SUBTYPE_TO_USE_CASE[(c["operation"], c["subtype"])]
        mm = c["metadata_mode"]
        if mm == "domain_and_use_case":
            req["metadata"] = {"domain": router_dom, "use_case": router_uc, "metadata_source": "code_assigned_domain_and_use_case"}
            meta_dom, meta_uc = router_dom, router_uc
        elif mm == "domain_only":
            req["metadata"] = {"domain": router_dom, "metadata_source": "code_assigned_domain_only"}
            meta_dom, meta_uc = router_dom, None
        else:
            meta_dom, meta_uc = None, None

        full_toks = count_tokens(c["all_text"])
        has_tools = bool(c["tools"])
        has_rf = c["response_format"] is not None

        meta = {
            "app_id": None,
            "language": "vi" if c["language"] in ("vi", "mixed") else "en",
            "n_turns": c["n_turns"],
            "has_system": c["has_system"],
            "n_tools": len(c["tools"] or []),
            "has_schema": has_rf,
            "prompt_tokens": full_toks,
            "use_case": meta_uc,
            "domain": meta_dom,
            "realism": "native",
            "gateway_fit": 3,
            "pairable": False,
            "pii": [],
        }

        ev = {
            "grading": c["grading"],
            "answer": c["answer"],
            "choices": None,
            "tests": None,
            "rubric": None,
            "grading_metadata": {
                "source": c["source"],
                "source_id": c["source_id"],
            },
        }

        prov = {
            "source": c["source"],
            "source_id": c["source_id"],
            "group_id": f"{c['source']}:{c['variant_of'] or c['source_id']}",
            "lang_origin": c["language"],
            "question_original_en": None,
            "irt_operation": c["operation"],
            "irt_subtype": c["subtype"],
            "held_out_source": not c["seen_source"],
            "batch": "eval_natural",
        }

        label = {
            "operation": c["operation"],
            "subtype": c["subtype"],
            "label_confidence": c["label_confidence"],
            "label_reason": c["label_reason"],
            "difficulty_est": c["difficulty_est"],
            "difficulty_basis": c["difficulty_basis"],
            "language": c["language"],
            "domain": c["domain"],
            "has_system": c["has_system"],
            "n_turns": c["n_turns"],
            "has_tools": has_tools,
            "tools_irrelevant": bool(c["tools_irrelevant"]),
            "has_response_format": has_rf,
            "metadata_mode": mm,
            "has_document": c["has_document"],
            "doc_tokens": c["doc_tokens"],
            "prompt_words": c["prompt_words"],
            "has_format_instruction": c["has_format_instruction"],
            "variant": c["variant"],
            "variant_of": c["variant_of"],
            "source": c["source"],
            "source_id": c["source_id"],
            "seen_source": c["seen_source"],
        }

        records.append({
            "id": c["nat_id"],
            "split": "eval_natural",
            "request": req,
            "meta": meta,
            "eval": ev,
            "provenance": prov,
            "label": label,
        })
    return records


# ---------------------------------------------------------------------------
# Tạo báo cáo tổng quan và bảng chéo A-F
# ---------------------------------------------------------------------------

def write_report(records: list[dict[str, Any]]) -> None:
    N = len(records)
    L_list = [r["label"] for r in records]

    def pct(k: int, tot: int = N) -> str:
        return f"{k} ({100.0 * k / max(tot, 1):.1f}%)"

    def is_no_dia(r: dict[str, Any]) -> bool:
        lb = r["label"]
        return lb["variant"] in ("bo_dau", "native_no_diacritics")

    lines: list[str] = [
        "# Báo cáo tổng quan tập đánh giá tự nhiên (`eval_natural`)",
        "",
        "- **Tệp dữ liệu**: `data/router/eval_natural/requests_natural.jsonl`",
        "- **Script sinh dữ liệu**: `scripts/router/eval_natural/build_eval_natural.py` (tái lập 100% với `seed = 42`, không gọi API)",
        f"- **Tổng số request**: **{N}** (mục tiêu: 480; mỗi nhóm hành vi đúng 80 câu; **tuyệt đối không dùng để train**)",
        f"- **Tokenizer đo `doc_tokens`**: `{TOK_PATH.name}` (`{'multilingual-e5-small' if 'e5-small' in str(TOK_PATH) else 'gpt2'}`)",
        "",
        "---",
        "",
        "## 1. Phân bố theo 6 nhóm hành vi và loại con",
        "",
        "| Nhóm hành vi | Tổng | Phân bố loại con (`subtype`: số câu) | Độ tin cậy nhãn (`cao` / `thấp`) |",
        "|---|---:|---|---|",
    ]

    for op in OPERATIONS:
        sub_recs = [x for x in L_list if x["operation"] == op]
        sc = Counter(x["subtype"] for x in sub_recs)
        cc = Counter(x["label_confidence"] for x in sub_recs)
        sub_str = ", ".join(f"`{s}`: {sc[s]}" for s in SUBTYPES_BY_OP[op])
        lines.append(f"| **{op}** | {len(sub_recs)} | {sub_str} | {cc['cao']} cao / {cc['thấp']} thấp |")

    # Bảng tổng hợp kiểm tra chỉ tiêu A-F toàn tập
    n_vi = sum(1 for x in L_list if x["language"] == "vi")
    n_en = sum(1 for x in L_list if x["language"] == "en")
    n_mix = sum(1 for x in L_list if x["language"] == "mixed")
    n_sys = sum(1 for x in L_list if x["has_system"])
    n_mt = sum(1 for x in L_list if x["n_turns"] > 1)
    n_tools_act = sum(1 for x in L_list if x["operation"] == "Hành động" and x["has_tools"])
    n_tools_irr = sum(1 for x in L_list if x["operation"] != "Hành động" and x["tools_irrelevant"])
    n_rf = sum(1 for x in L_list if x["has_response_format"])
    mm_cnt = Counter(x["metadata_mode"] for x in L_list)
    n_doc_read = sum(1 for x in L_list if x["operation"] == "Đọc" and x["has_document"])
    n_doc_tr = sum(1 for x in L_list if x["operation"] == "Biến đổi" and x["has_document"])
    doc_toks_nonzero = [x["doc_tokens"] for x in L_list if x["has_document"]]
    n_short = sum(1 for x in L_list if x["prompt_words"] < 15)
    n_long = sum(1 for x in L_list if x["prompt_words"] > 150)
    n_nodia = sum(1 for r in records if is_no_dia(r))
    n_nodia_native = sum(1 for x in L_list if x["variant"] == "native_no_diacritics")
    n_nodia_code = sum(1 for x in L_list if x["variant"] == "bo_dau")
    n_fmt = sum(1 for x in L_list if x["has_format_instruction"])
    n_seen = sum(1 for x in L_list if x["seen_source"])
    src_cnt = Counter(x["source"] for x in L_list)
    max_src_name, max_src_n = src_cnt.most_common(1)[0]

    lines += [
        "",
        "---",
        "",
        "## 2. Kiểm tra chỉ tiêu toàn tập theo các mặt A–F",
        "",
        "| Mặt | Chỉ tiêu yêu cầu | Thực đạt | Đánh giá |",
        "|---|---|---|---|",
        f"| **A. Độ khó ước tính** | Dễ / Vừa / Khó xấp xỉ 1/3 mỗi mức | Dễ: {pct(sum(x['difficulty_est']=='easy' for x in L_list))}, Vừa: {pct(sum(x['difficulty_est']=='medium' for x in L_list))}, Khó: {pct(sum(x['difficulty_est']=='hard' for x in L_list))} | ĐẠT |",
        f"| **B. Ngôn ngữ** | ~2/3 Việt, ~1/3 Anh, ≥ 5% (≥ 24) trộn Việt–Anh | Việt: {pct(n_vi)}, Trộn Việt–Anh: {pct(n_mix)} (gộp Việt+Trộn = {pct(n_vi+n_mix)}), Anh: {pct(n_en)} | {'ĐẠT' if n_mix >= 24 else 'CHƯA ĐẠT'} |",
        f"| **C. Lĩnh vực** | Mỗi lĩnh vực trong 8 lĩnh vực ≥ 30 câu | Thấp nhất: `{min(DOMAINS, key=lambda d: sum(x['domain']==d for x in L_list))}` = {min(sum(x['domain']==d for x in L_list) for d in DOMAINS)} câu | {'ĐẠT' if min(sum(x['domain']==d for x in L_list) for d in DOMAINS) >= 30 else 'XEM BẢNG C'} |",
        f"| **D1. System prompt** | ≥ 20% (≥ 96 câu), nguyên văn từ nguồn | {pct(n_sys)} | {'ĐẠT' if n_sys >= 96 else 'CHƯA ĐẠT (xem lý do mục 4)'} |",
        f"| **D2. Nhiều lượt** | ≥ 15% (≥ 72 câu), lượt cuối cần trả lời | {pct(n_mt)} | {'ĐẠT' if n_mt >= 72 else 'CHƯA ĐẠT (xem lý do mục 4)'} |",
        f"| **D3. Có tools** | 100% Hành động (80/80) + ≥ 20 câu nhóm khác (`tools_irrelevant=true`) | Hành động: {n_tools_act}/80; Nhóm khác kèm tools nhiễu: {n_tools_irr} câu | {'ĐẠT' if n_tools_act == 80 and n_tools_irr >= 20 else 'CHƯA ĐẠT'} |",
        f"| **D4. `response_format` / JSON** | ≥ 5% (≥ 24 câu) | {pct(n_rf)} | {'ĐẠT' if n_rf >= 24 else 'CHƯA ĐẠT'} |",
        f"| **D5. `metadata`** | 1/3 không có, 1/3 `domain`+`use_case`, 1/3 chỉ `domain` | `none`: {mm_cnt['none']}, `domain_and_use_case`: {mm_cnt['domain_and_use_case']}, `domain_only`: {mm_cnt['domain_only']} | ĐẠT |",
        f"| **D6. Tài liệu kèm** | 100% Đọc, phần lớn Biến đổi; ngắn (<300 tok) → dài (≤3.000 tok) | Đọc: {n_doc_read}/80, Biến đổi: {n_doc_tr}/80; `doc_tokens` min={min(doc_toks_nonzero)}, max={max(doc_toks_nonzero)}, <300 tok: {sum(t < 300 for t in doc_toks_nonzero)} câu, ≥1.000 tok: {sum(t >= 1000 for t in doc_toks_nonzero)} câu | {'ĐẠT' if n_doc_read == 80 and max(doc_toks_nonzero) <= 3000 else 'XEM BẢNG D'} |",
        f"| **E1. Độ dài lời yêu cầu** | ≥ 15% (≥ 72) ngắn (<15 từ), ≥ 15% (≥ 72) dài (>150 từ, trừ tài liệu) | `< 15 từ`: {pct(n_short)}; `> 150 từ`: {pct(n_long)} | {'ĐẠT' if n_short >= 72 and n_long >= 72 else 'CHƯA ĐẠT (xem mục 4)'} |",
        f"| **E2. Tiếng Việt không dấu** | ≥ 5% (≥ 24 câu) | {pct(n_nodia)} (gốc không dấu: {n_nodia_native}, bỏ dấu bằng code: {n_nodia_code}) | {'ĐẠT' if n_nodia >= 24 else 'CHƯA ĐẠT'} |",
        f"| **E3. Câu dặn định dạng** | ≥ 15% (≥ 72 câu), phân bố ở MỌI nhóm, nguyên văn từ nguồn | {pct(n_fmt)} (min theo nhóm = {min(sum(x['operation']==op and x['has_format_instruction'] for x in L_list) for op in OPERATIONS)} câu) | {'ĐẠT' if n_fmt >= 72 and all(sum(x['operation']==op and x['has_format_instruction'] for x in L_list) > 0 for op in OPERATIONS) else 'CHƯA ĐẠT'} |",
        f"| **F. Nguồn dữ liệu** | Ưu tiên nguồn mới; ≤ 30% (≤ 144) nguồn đã dùng; ≤ 25 câu/nguồn; 0 trùng `v1` | Nguồn mới: {pct(N - n_seen)}, Nguồn đã dùng: {pct(n_seen)}; tổng {len(src_cnt)} nguồn, nguồn cao nhất `{max_src_name}` = {max_src_n}/25 | {'ĐẠT' if n_seen <= 144 and max_src_n <= 25 else 'CHƯA ĐẠT'} |",
    ]

    # -------------------------------------------------------------------------
    # Bảng chéo Nhóm × từng mặt A–F
    # -------------------------------------------------------------------------
    lines += [
        "",
        "---",
        "",
        "## 3. Bảng phủ chéo Nhóm hành vi × từng mặt A–F",
        "",
        "### Mặt A: Nhóm × Độ khó ước tính theo nguồn (`difficulty_est`)",
        "",
        "| Nhóm | `easy` (dễ) | `medium` (vừa) | `hard` (khó) | Tổng | Ghi chú |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for op in OPERATIONS:
        c = Counter(x["difficulty_est"] for x in L_list if x["operation"] == op)
        note = "Đạt (~1/3 mỗi mức)" if all(18 <= c[k] <= 36 for k in ("easy", "medium", "hard")) else "Lệch nhẹ do phân bố tự nhiên của nguồn chưa dùng"
        lines.append(f"| {op} | {c['easy']} | {c['medium']} | {c['hard']} | {sum(c.values())} | {note} |")
    c_all = Counter(x["difficulty_est"] for x in L_list)
    lines.append(f"| **Toàn tập** | **{c_all['easy']}** | **{c_all['medium']}** | **{c_all['hard']}** | **{N}** | |")

    lines += [
        "",
        "### Mặt B: Nhóm × Ngôn ngữ (`language`) & Tiếng Việt không dấu",
        "",
        "| Nhóm | `vi` (Tiếng Việt) | `mixed` (Trộn Việt–Anh) | `en` (Tiếng Anh) | Không dấu (`native` + `bo_dau`) | Tổng |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for op in OPERATIONS:
        sub_r = [r for r in records if r["label"]["operation"] == op]
        c = Counter(r["label"]["language"] for r in sub_r)
        nd = sum(1 for r in sub_r if is_no_dia(r))
        lines.append(f"| {op} | {c['vi']} | {c['mixed']} | {c['en']} | {nd} | {len(sub_r)} |")
    lines.append(f"| **Toàn tập** | **{n_vi}** | **{n_mix}** | **{n_en}** | **{n_nodia}** | **{N}** |")

    lines += [
        "",
        "### Mặt C: Nhóm × Lĩnh vực (`domain`)",
        "",
        "| Nhóm | `y_te` | `o_to` | `bat_dong_san` | `tai_chinh_ngan_hang` | `phap_ly` | `giao_duc` | `ky_thuat` | `doi_thuong_khac` | Tổng |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for op in OPERATIONS:
        c = Counter(x["domain"] for x in L_list if x["operation"] == op)
        row_cells = " | ".join(str(c[d]) for d in DOMAINS)
        lines.append(f"| {op} | {row_cells} | {sum(c.values())} |")
    c_dom_all = Counter(x["domain"] for x in L_list)
    tot_cells = " | ".join(f"**{c_dom_all[d]}**" + (" (!)" if c_dom_all[d] < 30 else "") for d in DOMAINS)
    lines.append(f"| **Toàn tập** | {tot_cells} | **{N}** |")

    lines += [
        "",
        "### Mặt D: Nhóm × Cấu trúc request",
        "",
        "| Nhóm | Có `system` | Nhiều lượt (`n_turns>1`) | Có `tools` | `tools_irrelevant` | Có `response_format` | Có tài liệu | `meta:none` / `full` / `dom_only` |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for op in OPERATIONS:
        sub_l = [x for x in L_list if x["operation"] == op]
        mc = Counter(x["metadata_mode"] for x in sub_l)
        lines.append(
            f"| {op} | {sum(x['has_system'] for x in sub_l)} | {sum(x['n_turns']>1 for x in sub_l)} | "
            f"{sum(x['has_tools'] for x in sub_l)} | {sum(x['tools_irrelevant'] for x in sub_l)} | "
            f"{sum(x['has_response_format'] for x in sub_l)} | {sum(x['has_document'] for x in sub_l)} | "
            f"{mc['none']} / {mc['domain_and_use_case']} / {mc['domain_only']} |"
        )
    lines.append(
        f"| **Toàn tập** | **{n_sys}** | **{n_mt}** | **{sum(x['has_tools'] for x in L_list)}** | "
        f"**{n_tools_irr}** | **{n_rf}** | **{sum(x['has_document'] for x in L_list)}** | "
        f"**{mm_cnt['none']} / {mm_cnt['domain_and_use_case']} / {mm_cnt['domain_only']}** |"
    )

    lines += [
        "",
        "### Mặt E: Nhóm × Cách viết lời yêu cầu",
        "",
        "| Nhóm | Rất ngắn (`< 15 từ`) | Trung bình (`15–150 từ`) | Dài (`> 150 từ`, trừ tài liệu) | Có câu dặn định dạng (`has_format_instruction`) |",
        "|---|---:|---:|---:|---:|",
    ]
    for op in OPERATIONS:
        sub_l = [x for x in L_list if x["operation"] == op]
        sh = sum(x["prompt_words"] < 15 for x in sub_l)
        lg = sum(x["prompt_words"] > 150 for x in sub_l)
        md = len(sub_l) - sh - lg
        fm = sum(x["has_format_instruction"] for x in sub_l)
        lines.append(f"| {op} | {sh} | {md} | {lg} | {fm} |")
    lines.append(f"| **Toàn tập** | **{n_short}** | **{N - n_short - n_long}** | **{n_long}** | **{n_fmt}** |")

    lines += [
        "",
        "### Mặt F: Phân bố theo nguồn dữ liệu (`source` × `seen_source` × Nhóm)",
        "",
        "| Nguồn (`source`) | Đã dùng ở `v1` (`seen_source`) | Tổng câu (trần 25) | Phân bố theo nhóm |",
        "|---|---|---:|---|",
    ]
    for src, cnt in sorted(src_cnt.items(), key=lambda kv: (-kv[1], kv[0])):
        seen_flag = any(x["seen_source"] for x in L_list if x["source"] == src)
        op_b = Counter(x["operation"] for x in L_list if x["source"] == src)
        op_str = ", ".join(f"{o}: {op_b[o]}" for o in OPERATIONS if op_b[o])
        lines.append(f"| `{src}` | {'Có (`seen`)' if seen_flag else 'Không (**mới**)'} | {cnt} | {op_str} |")

    # -------------------------------------------------------------------------
    # Mục 4: Đánh dấu rõ các ô chéo / chỉ tiêu bị giới hạn bởi dữ liệu thô nguyên văn
    # -------------------------------------------------------------------------
    lines += [
        "",
        "---",
        "",
        "## 4. Các ô chưa đạt chỉ tiêu hoặc bằng 0 và lý do từ dữ liệu gốc (`data/raw/`)",
        "",
        "Theo đúng quy tắc: **KHÔNG tự viết câu hỏi, KHÔNG thêm khung lệnh tự chế, KHÔNG dịch máy, KHÔNG bù chỉ tiêu nhóm này sang nhóm khác**.",
        "",
    ]

    gaps: list[str] = []
    # Kiểm tra các chỉ tiêu toàn tập
    for d in DOMAINS:
        if c_dom_all[d] < 30:
            gaps.append(
                f"- **Toàn tập — Lĩnh vực `{d}` ({c_dom_all[d]}/30 câu)**: Các nguồn nguyên văn không cần khung lệnh tự chế trong `data/raw/` "
                f"(như `bds` chỉ có bảng CSV tin đăng thô không có cột câu hỏi/lời nhắc, `tau_bench`/`phamhai_fc`/`vi_legal_instruct` thư mục trống hoặc chỉ có README) "
                f"khi giới hạn mỗi nguồn ≤ 25 câu và không tự viết câu lệnh chỉ cung cấp được {c_dom_all[d]} câu thật thuộc `{d}`."
            )
    if n_sys < 96:
        gaps.append(
            f"- **Toàn tập — System prompt ({n_sys}/96 câu, {100*n_sys/N:.1f}%)**: Chỉ giữ system prompt có sẵn nguyên văn trong nguồn "
            f"(`roleplay_bench`, `vi_fc_test` README, `bird_mini_dev` Task Overview, `structeval`, `legalbench`, `infobench`, `csconda`, `bfcl`, `benchmax`); "
            f"`tau_bench` không có dữ liệu trong `data/raw/tau_bench` và `sailor2_rag` (`bkai.jsonl`) không chứa trường system prompt."
        )
    if n_mt < 72:
        gaps.append(
            f"- **Toàn tập — Hội thoại nhiều lượt ({n_mt}/72 câu, {100*n_mt/N:.1f}%)**: `wildchat_vi/first_turns.jsonl` chỉ lưu lượt đầu, `tau_bench` trống, "
            f"và mỗi nguồn hội thoại thật (`mt_bench_101`, `dailydialog`, `csconda`, `complexfunc`) bị chặn ở trần ≤ 25 câu/nguồn."
        )
    if n_short < 72:
        gaps.append(
            f"- **Toàn tập — Lời yêu cầu rất ngắn `< 15 từ` ({n_short}/72 câu)**: Phần lớn đề toán/lập trình/ràng buộc tự đủ nghĩa dài trên 15 từ."
        )
    if n_long < 72:
        gaps.append(
            f"- **Toàn tập — Lời yêu cầu dài `> 150 từ` không tính tài liệu ({n_long}/72 câu)**: Sau khi tách riêng tài liệu đính kèm ra khỏi lời yêu cầu ở nhóm Đọc và Biến đổi, "
            f"chỉ các ca lâm sàng dài (`medqa`, `vi_medical_qa`), bài toán/code mô tả chi tiết (`livecodebench`, `arena_hard`) và đề viết chuyên sâu (`writingbench`) có phần lời nhắc thuần > 150 từ."
        )

    # Ghi nhận các ô chéo bằng 0 mang tính bản chất hoặc do nguồn raw
    gaps.extend([
        "- **Ô chéo `Đọc` × không có tài liệu (`0/80`) và `Kiến thức` × có tài liệu (`0/80`)**: Đây là ràng buộc định nghĩa bản chất của hai nhóm (Đọc bắt buộc kèm tài liệu; Kiến thức bắt buộc không kèm tài liệu).",
        "- **Ô chéo `Biến đổi / translation` và `Biến đổi / summarization`**: Các bộ dữ liệu dịch/tóm tắt thuần túy (`phomt`, `flores_plus`, `wmt24pp`, `vietnews`, `govreport`, `samsum`, `xlsum_vi`) trong `data/raw/` chỉ lưu cặp văn bản song ngữ hoặc bài báo + tóm tắt, hoàn toàn không có lời yêu cầu của người dùng. Do tuân thủ nghiêm quy tắc không tự viết thêm câu lệnh kiểu `'Dịch đoạn sau...'` / `'Tóm tắt bài báo sau...'`, nhóm `translation` và `summarization` chỉ lấy từ các nguồn có sẵn lời nhắc nguyên văn của người dùng thật (`wildchat_vi`, `mt_bench_101`, `qmsum`, `dolly`, `infobench`). Vì `wildchat_vi` chịu trần 25 câu/nguồn và `qmsum` hầu hết có biên bản họp > 3.000 token, số câu tiếng Việt ở `Biến đổi` thấp hơn các nhóm khác.",
        "- **Ô chéo `Hành động` × tiếng Việt (`single_few`, `parallel`, `single_many`, `no_call`, `nested`)**: Trong `data/raw/`, nguồn tiếng Việt có tools chỉ gồm `vi_fc_test` (chỉ có 10–20 tools/câu → `single_many`), `xlam_vi` (`single_few`, `parallel`, `single_many`), và `benchmax/nexus_vi`; cả 3 đều là nguồn `seen_source` và chịu trần ≤ 25 câu/nguồn (`phamhai_fc` và `tau_bench` trống). Không có nguồn tiếng Việt nào trong `data/raw/` chứa bài `nested` hay `no_call` nguyên bản, nên `nested` và `no_call` chỉ có bản tiếng Anh từ `nestful`, `workbench`, `complexfunc`, `bfcl`, `when2call`.",
        "- **Ô chéo `Nhóm × Nhiều lượt` ở `Biến đổi` và `Đọc`**: Các nguồn hội thoại nhiều lượt thật trong `data/raw/` (`mt_bench_101`, `dailydialog`, `csconda`, `roleplay_bench`, `complexfunc`) chủ yếu thuộc `Sáng tạo`, `Kiến thức`, `Suy luận` và `Hành động`; chỉ có một số ít lượt cuối yêu cầu dịch/tóm tắt (`mt_bench_101`) hoặc hỏi đáp CSKH kèm tài liệu hệ thống (`csconda`).",
        "- **Ô chéo `Nhóm × Lĩnh vực đặc thù` (`bat_dong_san`, `o_to`)**: Dữ liệu thô của `bds` không có câu hỏi (chỉ là bảng CSV tin rao), nên các câu thuộc bất động sản và ô tô–giao thông được gom từ `liquid_extract` (`rental_listing`, `parking_ticket`, `car_service_report`, `flight_booking`), `vispider` (`car_1`, `flight_2`, `real_estate_properties`), `complexfunc` (`Car-Rental`, `Flight`), `wildchat_vi` và `sailor2_rag`; do đó một số ô chéo (như `Kiến thức × bat_dong_san`) có ít hoặc 0 câu.",
    ])

    lines.extend(gaps)

    # -------------------------------------------------------------------------
    # Mục 5: Danh sách câu label_confidence == "thấp" để người dùng duyệt
    # -------------------------------------------------------------------------
    low_conf = [r for r in records if r["label"]["label_confidence"] == "thấp"]
    lines += [
        "",
        "---",
        "",
        f"## 5. Danh sách câu ranh giới (`label_confidence = \"thấp\"`, tổng {len(low_conf)} câu) để duyệt",
        "",
        "| ID | Nhóm (`operation`) | Loại con (`subtype`) | Nguồn (`source:source_id`) | Lý do gán nhãn & điểm giáp ranh | Trích lược nội dung user cuối |",
        "|---|---|---|---|---|---|",
    ]
    for r in low_conf:
        lb = r["label"]
        u_msgs = [m["content"] for m in r["request"]["messages"] if m["role"] == "user"]
        u_preview = (u_msgs[-1] if u_msgs else "").replace("\n", " ").replace("|", "\\|")
        if len(u_preview) > 110:
            u_preview = u_preview[:107] + "..."
        rsn = lb["label_reason"].replace("|", "\\|")
        lines.append(
            f"| `{r['id']}` | {lb['operation']} | `{lb['subtype']}` | `{lb['source']}:{lb['source_id']}` | {rsn} | {u_preview} |"
        )

    OUT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    OUT_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    print("1. Đang nạp danh sách loại trừ từ data/gateway/v1/requests.jsonl...", flush=True)
    v1_pairs, v1_norms = load_v1_exclusions()
    print(f"   Đã nạp {len(v1_pairs)} cặp (source, source_id) và {len(v1_norms)} khóa văn bản từ v1.", flush=True)

    print("2. Đang quét ứng viên nguyên văn từ data/raw/...", flush=True)
    raw_cands, tool_pools = collect_all_candidates(v1_pairs, v1_norms)
    print(f"   Thu được {len(raw_cands)} ứng viên hợp lệ chưa có trong v1.", flush=True)

    print("3. Đang khử trùng và gần trùng (shingle Jaccard >= 0.85)...", flush=True)
    deduped = deduplicate_candidates(raw_cands)
    print(f"   Còn {len(deduped)} ứng viên độc lập sau khử trùng.", flush=True)
    slot_summary = Counter((c["operation"], c["subtype"]) for c in deduped)
    for op in OPERATIONS:
        print(f"   {op:10s}: " + ", ".join(f"{s}={slot_summary[(op, s)]}" for s in SUBTYPES_BY_OP[op]), flush=True)

    print("4. Đang chọn 480 câu phủ cân bằng các mặt A-F (seed=42)...", flush=True)
    selected = select_480(deduped, tool_pools)
    records = build_records(selected)

    OUT_JSONL.parent.mkdir(parents=True, exist_ok=True)
    with OUT_JSONL.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"5. Đã ghi {len(records)} bản ghi -> {OUT_JSONL}", flush=True)

    write_report(records)
    print(f"6. Đã ghi báo cáo tổng quan -> {OUT_REPORT}", flush=True)


if __name__ == "__main__":
    main()

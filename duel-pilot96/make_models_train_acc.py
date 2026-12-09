"""Biến thể "Jev có số đo từ train": thêm tỷ lệ đạt theo 6 nhóm bài của từng model vào mô tả.

Số đo = tỷ lệ đạt kỳ vọng trên cả 3.560 câu train, suy từ θ của model và a, b của câu (đều fit từ train).
Không dùng gì từ data/test. Chạy từ thư mục router/.
Ghi jev_models_train_acc.json (khóa trước khi gọi Jev).
"""
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
LABEL = {"Biến đổi": "transform", "Hành động": "tools", "Kiến thức": "knowledge",
         "Suy luận": "reasoning", "Sáng tạo": "creative", "Đọc": "reading"}
ORDER = ["Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc"]
MAX_DESC = 220          # build_capability_description của production cắt mô tả ở 220 ký tự

group = {}
for line in open("data/anchors/anchor_pool.jsonl", encoding="utf-8"):
    r = json.loads(line)
    group[r["id"]] = r["group"]

base = json.loads((HERE / "jev_models.json").read_text(encoding="utf-8"))
items = [json.loads(line) for line in open("data/anchors/anchor_pool.jsonl", encoding="utf-8")]   # a, b của 3.560 câu train
reg = json.loads(Path("artifacts/registry/models.json").read_text(encoding="utf-8"))["models"]
theta = {(n if isinstance(reg, dict) else m["name"]): m["theta"] for n, m in (reg.items() if isinstance(reg, dict) else [(None, m) for m in reg])}


def expected_rate(model: str, g: str) -> int:
    """Tỷ lệ đạt kỳ vọng của model trên MỌI câu train thuộc nhóm g, theo năng lực θ mà IRT đã fit từ train."""
    ps = [1 / (1 + math.exp(-r["a"] * (theta[model][g] - r["b"]))) for r in items if r["group"] == g]
    return round(100 * sum(ps) / len(ps))


out = dict(base)
out["_note"] = ("Biến thể 'Jev có số đo từ train', khóa 2026-12-09 TRƯỚC khi gọi Jev. Giống jev_models.json, chỉ thêm ở đầu mô tả "
                "tỷ lệ đạt kỳ vọng (%) theo 6 nhóm bài trên cả 3.560 câu train, tính từ năng lực θ của từng model "
                "(router/artifacts/registry/models.json) và độ khó a, b của câu train (router/data/anchors/anchor_pool.jsonl). "
                "Đây đúng là điều router IRT biết về từng model. Không dùng dữ liệu test. "
                "Lý do không dùng tỷ lệ quan sát thô: 7 model đắt chỉ có ô trên ~1.990 câu, nên tỷ lệ thô không so được giữa các model.")
out["train_pass_rate_pct"] = {}
out["models"] = []
for m in base["models"]:
    rates = {g: expected_rate(m["model_id"], g) for g in ORDER}
    prefix = "Measured pass% by task: " + ", ".join(f"{LABEL[g]} {rates[g]}" for g in ORDER) + ". "
    desc = prefix + m["description"]
    assert len(desc) <= MAX_DESC, (m["model_id"], len(desc))
    out["train_pass_rate_pct"][m["model_id"]] = rates
    out["models"].append({**m, "description": desc})
    print(f"{m['model_id']:<24} {len(desc):>3} ký tự  {desc}")
(HERE / "jev_models_train_acc.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

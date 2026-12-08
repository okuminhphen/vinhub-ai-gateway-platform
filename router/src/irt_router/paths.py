"""Đường dẫn chuẩn của project và bảo vệ thư mục cache.

Mọi đường dẫn tương đối với thư mục gốc project (nơi có pyproject.toml), có thể ghi đè bằng biến môi trường:
  IRT_ROUTER_ROOT        gốc project
  IRT_ROUTER_PREDICTOR   gói bộ đoán (mặc định artifacts/predictor/v2)
  IRT_ROUTER_REGISTRY    sổ model (mặc định artifacts/registry/models.json)
  IRT_ROUTER_NUM_THREADS số luồng CPU cho torch (mặc định 1: bản đã đo p50 147 ms, RAM đỉnh < 1 GB)

Trên Windows, cache HuggingFace / torch / temp bị đẩy về `<gốc>/.cache` nếu đang trỏ vào ổ C.
"""
from __future__ import annotations

import os
from pathlib import Path

_HERE = Path(__file__).resolve()


def _find_root() -> Path:
    env = os.environ.get("IRT_ROUTER_ROOT")
    if env:
        return Path(env).resolve()
    for p in _HERE.parents:
        if (p / "pyproject.toml").exists():
            return p
    return _HERE.parents[2]


ROOT = _find_root()
ARTIFACTS = ROOT / "artifacts"
PREDICTOR_DIR = Path(os.environ.get("IRT_ROUTER_PREDICTOR") or (ARTIFACTS / "predictor" / "v2"))
REGISTRY_PATH = Path(os.environ.get("IRT_ROUTER_REGISTRY") or (ARTIFACTS / "registry" / "models.json"))
COST_LATENCY_TABLE = ARTIFACTS / "cost_latency" / "cost_latency_table.json"
LATENCY_PUBLIC = ARTIFACTS / "cost_latency" / "latency_public.json"
VENDOR_MODELS_YAML = ARTIFACTS / "cost_latency" / "vendor_models.yaml"
CONFIGS = ROOT / "configs"
DATA = ROOT / "data"
TRAIN = DATA / "train"   # 3.560 câu train (câu gốc, bản viết lại, điểm, câu trả lời)
TEST = DATA / "test"     # 305 câu test, không dùng để train hay chỉnh tham số
SQL_DBS = DATA / "sql_dbs"
ANCHORS = DATA / "anchors"
WORK = DATA / "work"
LOGS = ROOT / "logs"

NUM_THREADS = int(os.environ.get("IRT_ROUTER_NUM_THREADS") or 1)


def setup_cache_env() -> None:
    """Phải gọi TRƯỚC khi import torch / transformers."""
    if os.name == "nt":
        local = ROOT / ".cache"
        for k, sub in (("HF_HOME", "hf"), ("TORCH_HOME", "torch"), ("TEMP", "tmp"), ("TMP", "tmp"),
                       ("MPLCONFIGDIR", "mpl")):
            cur = os.environ.get(k, "")
            if not cur or cur.upper().startswith("C:"):
                os.environ[k] = str(local / sub)
            Path(os.environ[k]).mkdir(parents=True, exist_ok=True)
    t = str(NUM_THREADS)
    # Đặt cứng (không setdefault): torch (libiomp) và lightgbm (vcomp) cùng chạy trong một tiến trình;
    # nhiều luồng OpenMP trên Windows từng gây access violation trong forward của BERT.
    for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[k] = t
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def enforce_torch_threads() -> None:
    import torch

    torch.set_num_threads(NUM_THREADS)
    try:
        torch.set_num_interop_threads(1)
    except RuntimeError:
        pass

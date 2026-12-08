"""Chạy 5-fold OOF cho 4 cấu hình đặc trưng (C0, C1, C2, C3), chọn cấu hình theo quy tắc
(log-loss nhóm OOF thấp nhất trên bản viết lại; chênh < 0,01 thì chọn cấu hình ít đặc trưng hơn),
rồi CHỈ train bản cuối trên toàn bộ train và xuất gói mô hình cho đúng cấu hình được chọn.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
V1_SCRIPTS = ROOT / "scripts" / "router" / "v1"
sys.path.insert(0, str(V1_SCRIPTS))
sys.path.insert(0, str(HERE))

import env_guard  # noqa: E402

env_guard.setup_env(num_threads=1)

from step3_experiments import run_all_4_candidates  # noqa: E402
from step3_export_model import ARTIFACT_V2_DIR, FINAL_DIR, train_and_export_config  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.perf_counter()
    summary = run_all_4_candidates(force=True)
    chosen_name = summary["chosen_config"]
    print(f"\n[v2/retrain_chosen_only] Train toàn bộ train cho cấu hình được chọn: {chosen_name}", flush=True)
    train_and_export_config(chosen_name, out_dir=FINAL_DIR, mirror_artifact_dir=ARTIFACT_V2_DIR)
    print(f"[v2/retrain_chosen_only] Hoàn tất toàn bộ trong {time.perf_counter()-t0:.2f}s", flush=True)


if __name__ == "__main__":
    main()

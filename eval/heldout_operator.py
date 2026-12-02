"""Kiểm tra điều kiện vận hành Router v2 trước khi chuyển quyền gọi cho runner."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace

from dotenv import dotenv_values
from psycopg import Error as PostgresError

from eval.guarded import EGRESS_ENV
from eval.register_pilot_apps import PILOT_APPS
from eval.run_router_comparison import require_egress_app
from eval.run_router_heldout_final import OUT, candidate
from src.db import is_postgres
from src.services.active_gateway import ActiveRoutingSettings

FAMILIES = Path("data/family-best")
LOCK = Path("data/heldout-candidate.json")


def preflight(main_repo: Path, sealed_path: Path, digest: str, budget: Decimal) -> dict[str, str]:
    if not FAMILIES.is_dir() or not LOCK.is_file():
        raise ValueError("Cần worktree đã có data/family-best và data/heldout-candidate.json.")
    print("Đạt · worktree có đủ artifact và khóa.")
    try:
        saved_lock = json.loads(LOCK.read_bytes())
        valid_lock = saved_lock == candidate(FAMILIES)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise ValueError("Khóa không hợp lệ hoặc thiếu artifact trong data/family-best.") from None
    if not valid_lock:
        raise ValueError("Khóa khác cấu hình hiện tại hoặc SHA của artifact.")
    print("Đạt · khóa hợp lệ và judge tắt.")

    path = sealed_path.resolve()
    if path.is_relative_to(main_repo.resolve()) or path.is_relative_to(Path.cwd().resolve()):
        raise ValueError("SealedPath phải nằm ngoài repo gốc và worktree.")
    print("Đạt · SealedPath nằm ngoài repo.")

    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("ExpectedSha256 phải có 64 ký tự hex.")
    if not budget.is_finite() or budget <= 0:
        raise ValueError("BudgetUsd phải hữu hạn và dương.")
    print("Đạt · định dạng SHA-256 và ngân sách.")

    target = OUT / digest
    if target.exists() or target.is_symlink():
        raise ValueError("SHA-256 này đã có lượt trong eval/results/heldout-final/.")
    print("Đạt · chưa có lượt cho SHA-256 đã truyền.")

    env = dotenv_values(main_repo / ".env", encoding="utf-8-sig")
    key = (env.get("OPENAI_API_KEY") or "").strip()
    if not key:
        raise ValueError("Thiếu OPENAI_API_KEY trong .env của repo gốc.")
    print("Đạt · đã nạp OPENAI_API_KEY cho phiên vận hành.")
    dsn = (env.get("DATABASE_URL") or "").strip()
    if not is_postgres(dsn):
        raise ValueError("DATABASE_URL trong .env của repo gốc phải là PostgreSQL.")
    if os.environ.get(EGRESS_ENV) != ",".join(PILOT_APPS):
        raise ValueError("Phiên vận hành phải cấp egress đúng cho hai app pilot.")

    settings = SimpleNamespace(database_url=dsn)
    config = ActiveRoutingSettings()
    for app in PILOT_APPS:
        try:
            require_egress_app(app, settings, config)
        except SystemExit as error:
            raise ValueError(f"{app} · {error.code}") from None
        except PostgresError:
            raise ValueError("Không thể kiểm tra hai app pilot trên PostgreSQL của repo gốc.") from None
        print(f"Đạt · {app} đang hoạt động và có egress trong phiên.")
    return {**os.environ, "OPENAI_API_KEY": key, "DATABASE_URL": dsn, "PYTHONUTF8": "1"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main-repo", required=True, type=Path)
    parser.add_argument("--sealed-path", required=True, type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--budget-usd", required=True)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args(argv)
    digest = args.expected_sha256.lower()
    try:
        budget = Decimal(args.budget_usd)
        env = preflight(args.main_repo, args.sealed_path, digest, budget)
    except InvalidOperation:
        print("Dừng preflight · BudgetUsd phải là số USD, dùng dấu chấm thập phân.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Dừng preflight · {error}", file=sys.stderr)
        return 1
    except (OSError, RuntimeError):
        print("Dừng preflight · không thể kiểm tra đường dẫn hoặc đọc cấu hình repo.", file=sys.stderr)
        return 1
    if args.preflight_only:
        print("Preflight đạt. Tệp niêm phong chưa được mở.")
        return 0

    print("Preflight đạt. Bắt đầu lượt đánh giá.", flush=True)
    result = subprocess.run([
        sys.executable, "-m", "eval.run_router_heldout_final", "--families", str(FAMILIES),
        "--candidate-lock", str(LOCK), "--sealed-test", str(args.sealed_path),
        "--expected-sha256", digest, "--budget-usd", str(budget),
    ], env=env, check=False)
    report = (OUT / digest / "report.json").resolve()
    status = "đã tạo" if report.is_file() else "chưa tạo"
    print(f"Báo cáo ({status}) · {report}")
    print(f"Khi có báo cáo, công bố bằng lệnh python -m eval.run_router_heldout_final publish --sha256 {digest}")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())

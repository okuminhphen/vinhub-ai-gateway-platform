"""Kiểm tra điều kiện vận hành Router v2 trước khi chuyển quyền gọi cho runner."""

from __future__ import annotations

import argparse
import hashlib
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
from eval.heldout_rate_preflight import PREFLIGHT_REPORT
from eval.heldout_runs import run_attempt
from eval.register_pilot_apps import PILOT_APPS
from eval.router_pair2 import ARTIFACTS as PAIR2_ARTIFACTS
from eval.router_pair2 import LOCK_SCHEMA as PAIR2_SCHEMA
from eval.router_pair2 import candidate_lock as pair2_candidate
from eval.run_router_comparison import require_egress_app
from eval.run_router_heldout_final import OUT, candidate
from src.core.db import is_postgres
from src.gateway.active_gateway import ActiveRoutingSettings

FAMILIES = Path("data/family-best")
LOCK = Path("data/heldout-candidate.json")


def candidate_files(lock_path: Path) -> tuple[Path, bool]:
    if not lock_path.is_file():
        raise ValueError("Không tìm thấy file khóa ứng viên.")
    try:
        saved_lock = json.loads(lock_path.read_bytes())
        pair2 = saved_lock.get("schema") == PAIR2_SCHEMA
        families = lock_path.parent / PAIR2_ARTIFACTS.name if pair2 else FAMILIES
        current = pair2_candidate(families) if pair2 else candidate(families)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise ValueError("Khóa không hợp lệ hoặc thiếu artifact của ứng viên.") from None
    if saved_lock != current:
        raise ValueError("Khóa khác cấu hình hiện tại hoặc SHA của artifact.")
    return families, pair2


def preflight(main_repo: Path, sealed_path: Path, digest: str, budget: Decimal,
              lock_path: Path | None = None) -> dict[str, str]:
    _, pair2 = candidate_files(lock_path if lock_path is not None else LOCK)
    print("Đạt · worktree có đủ artifact và khóa.")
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

    lock_sha = hashlib.sha256((lock_path or LOCK).read_bytes()).hexdigest() if pair2 else None
    try:
        attempt = run_attempt(OUT, digest, lock_sha)
    except FileExistsError:
        raise ValueError("SHA-256 này đã có lượt trong eval/results/heldout-final/.") from None
    print(f"Đạt · lượt số {attempt['attempt']} được phép theo trạng thái của SHA-256.")

    env = dotenv_values(main_repo / ".env", encoding="utf-8-sig")
    key = (env.get("OPENAI_API_KEY") or "").strip()
    if not key:
        raise ValueError("Thiếu OPENAI_API_KEY trong .env của repo gốc.")
    print("Đạt · đã nạp OPENAI_API_KEY cho phiên vận hành.")
    gemini_key = (env.get("GEMINI_API_KEY") or "").strip()
    if pair2 and not gemini_key:
        raise ValueError("Thiếu GEMINI_API_KEY trong .env của repo gốc.")
    if pair2:
        print("Đạt · đã nạp GEMINI_API_KEY cho phiên vận hành Pair 2.")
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
    prepared = {**os.environ, "OPENAI_API_KEY": key, "DATABASE_URL": dsn, "PYTHONUTF8": "1"}
    if pair2:
        prepared["GEMINI_API_KEY"] = gemini_key
    return prepared


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main-repo", required=True, type=Path)
    parser.add_argument("--sealed-path", required=True, type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--budget-usd", required=True)
    parser.add_argument("--candidate-lock", type=Path)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--automatic-cases", type=int, default=100)
    parser.add_argument("--tool-cases", type=int)
    parser.add_argument("--provider-daily-limit", action="append", default=[])
    parser.add_argument("--provider-daily-remaining", action="append", default=[])
    parser.add_argument("--rate-preflight", type=Path, default=PREFLIGHT_REPORT)
    args = parser.parse_args(argv)
    digest = args.expected_sha256.lower()
    try:
        budget = Decimal(args.budget_usd)
        lock_path = args.candidate_lock if args.candidate_lock is not None else LOCK
        env = preflight(args.main_repo, args.sealed_path, digest, budget, lock_path)
    except InvalidOperation:
        print("Dừng preflight · BudgetUsd phải là số USD, dùng dấu chấm thập phân.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Dừng preflight · {error}", file=sys.stderr)
        return 1
    except (OSError, RuntimeError):
        print("Dừng preflight · không thể kiểm tra đường dẫn hoặc đọc cấu hình repo.", file=sys.stderr)
        return 1
    families, pair2 = candidate_files(lock_path)
    if args.preflight_only:
        if not pair2:
            print("Preflight đạt. Tệp niêm phong chưa được mở.")
            return 0
        print("Đã kiểm cấu hình và quyền của app. Tệp niêm phong chưa được mở.", flush=True)
        command = [
            sys.executable, "-m", "eval.run_router_pair2_heldout", "preflight",
            "--families", str(families), "--candidate-lock", str(lock_path),
            "--automatic-cases", str(args.automatic_cases), "--output", str(args.rate_preflight),
        ]
        if args.tool_cases is not None:
            command += ["--tool-cases", str(args.tool_cases)]
        for option, values in (("--provider-daily-limit", args.provider_daily_limit),
                               ("--provider-daily-remaining", args.provider_daily_remaining)):
            for value in values:
                command += [option, value]
        return subprocess.run(command, env=env, check=False).returncode

    print("Đã kiểm cấu hình. Kiểm preflight trước khi bắt đầu lượt đánh giá.", flush=True)
    runner = "eval.run_router_pair2_heldout" if pair2 else "eval.run_router_heldout_final"
    result = subprocess.run([
        sys.executable, "-m", runner, "--families", str(families),
        "--candidate-lock", str(lock_path), "--sealed-test", str(args.sealed_path),
        "--expected-sha256", digest, "--budget-usd", str(budget),
        *(["--rate-preflight", str(args.rate_preflight)] if pair2 else []),
    ], env=env, check=False)
    report = (OUT / digest / "report.json").resolve()
    status = "đã tạo" if report.is_file() else "chưa tạo"
    print(f"Báo cáo ({status}) · {report}")
    if not pair2:
        print(f"Khi có báo cáo, công bố bằng lệnh python -m eval.run_router_heldout_final publish --sha256 {digest}")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())

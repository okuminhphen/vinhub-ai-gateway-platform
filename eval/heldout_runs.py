"""Quản lý metadata và khóa của lượt held-out trên đĩa."""

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from eval.guarded import BudgetLedger
from eval.router_pair2_metrics import STRATEGIES

PAIR2_SCHEMA = "p135-heldout-pair2-v1"
VOID_ERROR_RATE = Decimal(".05")


def write_new(path: Path, value: dict) -> None:
    with path.open("x", encoding="utf-8") as file:
        file.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def validate_sha(digest: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("SHA-256 phải có 64 ký tự hex thường")


def run_attempt(out: Path, digest: str, lock_sha: str | None = None) -> dict:
    validate_sha(digest)
    run = out / digest
    if run.exists() or run.is_symlink():
        raise FileExistsError("SHA-256 đã có lượt bắt đầu")
    void_dir = out.with_name(out.name + "-void")
    archives = list(void_dir.glob(f"{digest}-*"))
    if not archives:
        return {"attempt": 1}
    if len(archives) != 1 or archives[0].name != f"{digest}-1":
        raise ValueError("Đã dùng hết một lần chạy lại sau void")
    receipt_path = archives[0] / "VOID.json"
    receipt = json.loads(receipt_path.read_bytes())
    if (receipt["test_sha256"] != digest or receipt["attempt"] != 1 or not lock_sha
            or receipt["candidate_lock_sha256"] != lock_sha):
        raise ValueError("Chạy lại sau void yêu cầu đúng SHA của khóa cũ")
    return {"attempt": 2, "void_record": receipt_path.as_posix()}


def claim(out: Path, digest: str, locked: dict, count: int, *, lock_sha: str | None = None) -> Path:
    metadata = run_attempt(out, digest, lock_sha)
    run = out / digest
    run.mkdir(parents=True, exist_ok=False)
    write_new(run / "started.json", {"test_sha256": digest, "candidate": locked, "cases": count,
                                     "candidate_lock_sha256": lock_sha, **metadata})
    return run


def void_run(out: Path, digest: str, reason: str, lock_path: Path | None = None) -> Path:
    validate_sha(digest)
    reason = reason.strip()
    if not reason:
        raise ValueError("Cần ghi lý do void")
    run = out / digest
    started = json.loads((run / "started.json").read_bytes())
    report = json.loads((run / "report.json").read_bytes())
    if report["schema"] != PAIR2_SCHEMA or report["test_sha256"] != digest or started["test_sha256"] != digest:
        raise ValueError("Metadata không khớp lượt Pair 2")
    if report.get("finish_status") == "completed":
        raise ValueError("Lượt đã hoàn tất")
    ledger = BudgetLedger(run / "budget_ledger.jsonl", None)
    totals = ledger.totals()
    rows = errors = 0
    with (run / "progress.jsonl").open(encoding="utf-8") as progress:
        for line in progress:
            rows += 1
            errors += json.loads(line)["status"] == "provider_error"
    expected = started["cases"] * len(STRATEGIES)
    stopped_by_budget = report.get("finish_status") == "budget_stopped" and rows < expected
    stopped_by_quota = report.get("finish_status") == "daily_quota_stopped" and rows < expected
    if "finish_status" not in report and 0 <= rows < expected:
        # Runner trước O4 không ghi lỗi reserve. Đối chiếu biên còn lại với sổ chốt của báo cáo cũ.
        largest = max((Decimal(call["amount"]) for call in ledger.call_entries()), default=Decimal(0))
        stopped_by_budget = (
            report["ledger"] == {key: str(value) for key, value in totals.items()}
            and totals["committed_usd"] + largest > ledger.limit
        )
    excess_errors = bool(rows and Decimal(errors) / rows > VOID_ERROR_RATE)
    if not stopped_by_budget and not stopped_by_quota and not excess_errors:
        raise ValueError("Chỉ void lượt dừng vì ngân sách, hạn mức ngày hoặc có hơn 5% provider_error")
    lock_sha = started.get("candidate_lock_sha256")
    if lock_sha is None:
        if lock_path is None:
            raise ValueError("Lượt cũ cần --candidate-lock để đối chiếu SHA của tệp gốc")
        raw = lock_path.read_bytes()
        if json.loads(raw) != started["candidate"] or started["candidate"] != report["candidate"]:
            raise ValueError("Khóa được cung cấp khác ứng viên đã chạy")
        lock_sha = hashlib.sha256(raw).hexdigest()
    validate_sha(lock_sha)
    attempt = started.get("attempt", 1)
    archive = out.with_name(out.name + "-void") / f"{digest}-{attempt}"
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.exists() or archive.is_symlink():
        raise ValueError("Đã tồn tại bản void")
    receipt_path = run / "VOID.json"
    receipt = {
        "reason": reason, "candidate_lock_sha256": lock_sha, "test_sha256": digest, "attempt": attempt,
        "time_utc": datetime.now(UTC).isoformat(), "measurements": rows, "expected_measurements": expected,
        "provider_errors": errors, "budget_stopped": stopped_by_budget, "daily_quota_stopped": stopped_by_quota,
        "budget_limit_usd": str(ledger.limit),
        "ledger": {key: str(value) for key, value in totals.items()},
    }
    write_new(receipt_path, receipt)
    try:
        run.rename(archive)
    except OSError:
        receipt_path.unlink()
        raise
    return archive / "VOID.json"


def void_main(argv: list[str], out: Path) -> int:
    parser = argparse.ArgumentParser(description="Lưu lượt hỏng vào thư mục void")
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--candidate-lock", type=Path)
    parser.add_argument("--results-dir", type=Path, default=out)
    options = parser.parse_args(argv)
    try:
        print(void_run(options.results_dir, options.sha256, options.reason, options.candidate_lock))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        message = error.args[0] if type(error) is ValueError else "Không đọc hoặc lưu được metadata lượt chạy"
        print(f"Dừng void · {message}")
        return 1
    return 0

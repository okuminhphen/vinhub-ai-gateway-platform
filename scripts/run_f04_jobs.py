"""CLI for F04 scheduled/manual operational jobs: alert evaluation (T031) and retention purge (T032)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from time import monotonic, sleep

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.config import get_settings
from src.core.db import is_postgres, migrate
from src.evaluation.adapters.postgres_experiments import recover_reservations
from src.manage_policy_optimization import run_analysis
from src.observability.adapters.postgres_store import (
    DEFAULT_LATE_GRACE_MINUTES,
    DEFAULT_RETENTION_DAYS,
    PostgresAlertMonitor,
    PostgresTraceStore,
    PostgresVersionedPricing,
)
from src.observability.alert_delivery import deliver_pending


def _write_result(command: str, **data: object) -> None:
    print(json.dumps({"command": command, "run_at": datetime.now(UTC).isoformat(), **data}), flush=True)


def evaluate_alerts(url: str, grace: int) -> None:
    traces = PostgresTraceStore(url)
    pricing = PostgresVersionedPricing(url, use_recorded_cost=True)
    monitor = PostgresAlertMonitor(url, traces, pricing, late_grace_minutes=grace)
    created = monitor.evaluate()
    _write_result(
        "evaluate-alerts",
        late_grace_minutes=grace,
        created_count=len(created),
        alerts=[alert.model_dump(mode="json") for alert in created],
    )


def evaluate_and_deliver(url: str, grace: int) -> None:
    evaluate_alerts(url, grace)
    _write_result("deliver-alerts", processed=deliver_pending(url, limit=25))
    _write_result("recover-experiment-reservations", **recover_reservations(url))


def analyze_policies(url: str) -> None:
    results = run_analysis(url)
    _write_result("analyze-policies", statuses=results)


def purge_expired(url: str, retention: int) -> None:
    traces = PostgresTraceStore(url)
    pricing = PostgresVersionedPricing(url, use_recorded_cost=True)
    monitor = PostgresAlertMonitor(url, traces, pricing)
    _write_result(
        "purge-expired",
        retention_days=retention,
        deleted_traces=traces.purge_expired(retention_days=retention),
        deleted_alerts=monitor.purge_expired(retention_days=retention),
    )


def run_schedule(
    jobs: dict[str, tuple[int, Callable[[], None]]],
    runs: int | None,
) -> int:
    # Each process starts by catching up once. Jobs then run on independent elapsed-time intervals.
    due = dict.fromkeys(jobs, monotonic())
    completed = dict.fromkeys(jobs, 0)
    failed = False
    while due:
        name = min(due, key=due.__getitem__)
        sleep(max(0, due[name] - monotonic()))
        interval, job = jobs[name]
        try:
            job()
        except Exception as exc:  # noqa: BLE001 — keep the other job and future runs alive
            failed = True
            _write_result(name, error=type(exc).__name__)
        completed[name] += 1
        if completed[name] == runs:
            del due[name]
        else:
            due[name] = monotonic() + interval
    return int(failed)


def _positive(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def _alert_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--late-grace-minutes",
        type=int,
        default=os.getenv("F04_ALERT_LATE_GRACE_MINUTES", str(DEFAULT_LATE_GRACE_MINUTES)),
    )


def _retention_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--retention-days",
        type=_positive,
        default=os.getenv("F04_RETENTION_DAYS", str(DEFAULT_RETENTION_DAYS)),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="F04 Observability alert evaluation and retention jobs")
    sub = parser.add_subparsers(dest="command", required=True)
    _alert_options(sub.add_parser("evaluate-alerts", help="Evaluate closed UTC alert windows (T030/T031)"))
    _alert_options(sub.add_parser("evaluate-and-deliver", help="Evaluate F04 windows and drain the notification outbox"))
    _retention_options(sub.add_parser("purge-expired", help="Purge expired traces and alerts (T030/T032)"))
    schedule = sub.add_parser("schedule", help="Run both jobs periodically outside the API process")
    _alert_options(schedule)
    _retention_options(schedule)
    schedule.add_argument("--alert-every-seconds", type=_positive, default=300)
    schedule.add_argument("--purge-every-seconds", type=_positive, default=86400)
    schedule.add_argument("--policy-optimization", action="store_true")
    schedule.add_argument("--runs", type=_positive, help="Stop after this many runs per job (local verification)")
    args = parser.parse_args(argv)
    if getattr(args, "late_grace_minutes", 0) < 0:
        parser.error("--late-grace-minutes must be non-negative")

    url = get_settings().database_url
    if not is_postgres(url):
        print("F04 jobs require a PostgreSQL DATABASE_URL", file=sys.stderr)
        return 2
    migrate(url)
    if args.command == "evaluate-alerts":
        evaluate_alerts(url, args.late_grace_minutes)
    elif args.command == "evaluate-and-deliver":
        evaluate_and_deliver(url, args.late_grace_minutes)
    elif args.command == "purge-expired":
        purge_expired(url, args.retention_days)
    else:
        jobs = {
            "evaluate-alerts": (args.alert_every_seconds, partial(evaluate_and_deliver, url, args.late_grace_minutes)),
            "purge-expired": (args.purge_every_seconds, partial(purge_expired, url, args.retention_days)),
        }
        if args.policy_optimization:
            jobs["analyze-policies"] = (900, partial(analyze_policies, url))
        return run_schedule(jobs, args.runs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

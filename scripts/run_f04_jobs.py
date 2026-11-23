"""CLI for F04 scheduled/manual operational jobs: alert evaluation (T031) and retention purge (T032)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import get_settings
from src.db import is_postgres, migrate
from src.services.postgres_observability import (
    DEFAULT_LATE_GRACE_MINUTES,
    DEFAULT_RETENTION_DAYS,
    PostgresAlertMonitor,
    PostgresTraceStore,
    PostgresVersionedPricing,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="F04 Observability alert evaluation and retention jobs")
    sub = parser.add_subparsers(dest="command", required=True)

    eval_parser = sub.add_parser("evaluate-alerts", help="Evaluate closed UTC alert windows (T030/T031)")
    eval_parser.add_argument(
        "--late-grace-minutes",
        type=int,
        default=int(os.getenv("F04_ALERT_LATE_GRACE_MINUTES", str(DEFAULT_LATE_GRACE_MINUTES))),
    )

    purge_parser = sub.add_parser("purge-expired", help="Purge expired traces and alerts (T030/T032)")
    purge_parser.add_argument(
        "--retention-days",
        type=int,
        default=int(os.getenv("F04_RETENTION_DAYS", str(DEFAULT_RETENTION_DAYS))),
    )

    args = parser.parse_args(argv)
    settings = get_settings()
    if not is_postgres(settings.database_url):
        print("F04 jobs require a PostgreSQL DATABASE_URL", file=sys.stderr)
        return 2

    migrate(settings.database_url)
    traces = PostgresTraceStore(settings.database_url)
    pricing = PostgresVersionedPricing(settings.database_url, use_recorded_cost=True)

    if args.command == "evaluate-alerts":
        monitor = PostgresAlertMonitor(
            settings.database_url, traces, pricing, late_grace_minutes=args.late_grace_minutes
        )
        created = monitor.evaluate()
        print(
            json.dumps(
                {
                    "command": "evaluate-alerts",
                    "late_grace_minutes": args.late_grace_minutes,
                    "created_count": len(created),
                    "alerts": [alert.model_dump(mode="json") for alert in created],
                },
                indent=2,
            )
        )
        return 0

    monitor = PostgresAlertMonitor(settings.database_url, traces, pricing)
    deleted_traces = traces.purge_expired(retention_days=args.retention_days)
    deleted_alerts = monitor.purge_expired(retention_days=args.retention_days)
    print(
        json.dumps(
            {
                "command": "purge-expired",
                "retention_days": args.retention_days,
                "deleted_traces": deleted_traces,
                "deleted_alerts": deleted_alerts,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

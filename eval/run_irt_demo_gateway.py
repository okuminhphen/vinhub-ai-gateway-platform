"""List eligible apps or start the local IRT demo Gateway against an explicit DB."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psycopg
from dotenv import dotenv_values
from psycopg.rows import dict_row

from eval.irt_demo_local import DEFAULT_DASHBOARD_ORIGIN, dashboard_origin, require_free_port
from eval.irt_demo_preflight import (
    DEMO_GATEWAY_URL,
    LOCAL_ROUTER_URL,
    DemoError,
    local_database_url,
    policy_model_ids,
    read_irt_catalog,
    readonly_url,
    router_model_names,
)
from src.api.security import parse_cors_origins
from src.services.postgres_policy_store import read_active_snapshot


def eligible_apps(dsn: str, catalog: dict[str, tuple[str, str]]) -> list[dict[str, str]]:
    dsn = readonly_url(dsn)
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        apps = conn.execute("""
            SELECT a.id, a.name FROM applications a
            WHERE a.status = 'active' AND a.allow_external_egress
              AND EXISTS (SELECT 1 FROM api_keys k WHERE k.application_id = a.id AND k.revoked_at IS NULL
                          AND (k.expires_at IS NULL OR k.expires_at > statement_timestamp()))
            ORDER BY a.id
        """).fetchall()
    result = []
    for app in apps:
        policy = read_active_snapshot(dsn, app["id"])
        if policy is not None and policy_model_ids(policy, catalog):
            result.append({
                "app_id": app["id"], "app_name": app["name"],
                "policy_id": policy.policy_id, "policy_name": policy.snapshot.name, "policy_version": policy.version,
            })
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--database", required=True, help="Tên DB IRT đã có sẵn")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--list-apps", action="store_true")
    action.add_argument("--serve", action="store_true")
    parser.add_argument("--dashboard-origin", default=DEFAULT_DASHBOARD_ORIGIN,
                        help=f"Origin Dashboard cho --serve (mặc định {DEFAULT_DASHBOARD_ORIGIN})")
    args = parser.parse_args(argv)
    try:
        endpoint = urlsplit(DEMO_GATEWAY_URL)
        if args.serve:
            origin = dashboard_origin(args.dashboard_origin)
            require_free_port(endpoint.port)
        if not args.env_file.is_file():
            raise DemoError("Không tìm thấy file .env gốc.")
        values = {name: value for name, value in dotenv_values(args.env_file).items() if value is not None}
        dsn = local_database_url(values, args.database)
        catalog = read_irt_catalog(dsn, for_startup=args.serve)
        if args.list_apps:
            apps = eligible_apps(dsn, catalog)
            print(json.dumps(apps, ensure_ascii=False, indent=2))
            if not apps:
                print("Chưa có app phù hợp. Dùng Dashboard để tạo app, bật egress, cấu hình policy và tạo Gateway key.",
                      file=sys.stderr)
            return 0

        if args.database.casefold() == "p135":
            raise DemoError("p135 là DB dev dùng chung. Hãy chọn DB IRT dành cho demo.")
        with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
            names = router_model_names(client, LOCAL_ROUTER_URL)
        if not any(model_name in names for _, model_name in catalog.values()):
            raise DemoError("DB đã chọn và Router IRT không có model API đang bật trùng nhau.")

        cors_origins = dict.fromkeys([
            *parse_cors_origins(values.get("CORS_ORIGINS", "")),
            *parse_cors_origins(os.getenv("CORS_ORIGINS", "")),
            origin,
        ])
        # Child-only settings select this worktree, keep the old Gateway separate, and skip user upserts.
        env = {
            **os.environ, **values, "DATABASE_URL": dsn, "ROUTER_URL": LOCAL_ROUTER_URL,
            "CORS_ORIGINS": ",".join(cors_origins),
            "LIVE_DEMO_ENABLED": "false", "AUTH_ADMIN_PASSWORD": "", "AUTH_ENGINEER_PASSWORD": "",
            "LITELLM_LOCAL_MODEL_COST_MAP": "True",
        }
        env.pop("P135_GATEWAY_KEY", None)
        print(f"Khởi động Gateway IRT tại {DEMO_GATEWAY_URL}. Dùng Ctrl+C để dừng.", flush=True)
        return subprocess.call(
            [sys.executable, "-m", "uvicorn", "src.main:app", "--host", endpoint.hostname, "--port", str(endpoint.port)],
            cwd=Path(__file__).resolve().parents[1], env=env,
        )
    except DemoError as error:
        print(f"Dừng. {error}", file=sys.stderr)
    except (OSError, psycopg.Error, ValueError) as error:
        print(f"Không thể chuẩn bị Gateway demo ({type(error).__name__}).", file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

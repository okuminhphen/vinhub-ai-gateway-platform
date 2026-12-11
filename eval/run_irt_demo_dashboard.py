"""Start the local Next.js Dashboard for the demo Gateway on port 8010."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from eval.irt_demo_local import DEFAULT_DASHBOARD_ORIGIN, dashboard_origin, require_free_port
from eval.irt_demo_preflight import DEMO_GATEWAY_URL, DemoError

CLIENT_DIR = Path(__file__).resolve().parents[1] / "client"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashboard-origin", default=DEFAULT_DASHBOARD_ORIGIN,
                        help=f"Origin Dashboard (mặc định {DEFAULT_DASHBOARD_ORIGIN})")
    args = parser.parse_args(argv)
    try:
        origin = dashboard_origin(args.dashboard_origin)
        port = urlsplit(origin).port
        require_free_port(port)
        node = shutil.which("node")
        next_cli = CLIENT_DIR / "node_modules/next/dist/bin/next"
        if not node or not next_cli.is_file():
            raise DemoError("Cần Node.js và Next.js. Chạy npm ci trong client/ nếu thiếu dependency.")
        env = {**os.environ, "NEXT_PUBLIC_API_BASE_URL": DEMO_GATEWAY_URL, "NEXT_PUBLIC_F02_MOCK": "false"}
        print(f"Mở Dashboard tại {origin}/login. API {DEMO_GATEWAY_URL}. Dùng Ctrl+C để dừng.", flush=True)
        return subprocess.call(
            [node, str(next_cli), "dev", "--webpack", "--hostname", "127.0.0.1", "--port", str(port)],
            cwd=CLIENT_DIR, env=env,
        )
    except DemoError as error:
        print(f"Dừng. {error}", file=sys.stderr)
    except OSError as error:
        print(f"Không khởi động được Dashboard ({type(error).__name__}).", file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

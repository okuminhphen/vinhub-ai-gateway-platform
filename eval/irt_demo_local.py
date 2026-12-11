"""Local-only endpoints shared by the Gateway and Dashboard launchers."""

import re
import socket

from eval.irt_demo_preflight import DemoError

DEFAULT_DASHBOARD_ORIGIN = "http://localhost:5173"


def dashboard_origin(value: str) -> str:
    match = re.fullmatch(r"http://(localhost|127\.0\.0\.1):([1-9][0-9]{0,4})", value)
    if match is None or int(match[2]) > 65535:
        raise DemoError("--dashboard-origin cần http://localhost:CỔNG hoặc http://127.0.0.1:CỔNG, không có path.")
    return value


def require_free_port(port: int) -> None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", port))
    except OSError as error:
        raise DemoError(f"Cổng {port} trên 127.0.0.1 đang bận hoặc không thể mở.") from error

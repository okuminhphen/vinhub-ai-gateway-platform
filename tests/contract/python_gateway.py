"""Chạy Gateway Python thật cho kiểm thử hợp đồng.

Chạy đúng `src.main:app` với PostgreSQL và Redis thật. Chỉ hai chỗ khác bản production, và chỉ trong
tiến trình này:

- Lời gọi tới địa chỉ thật của từng hãng được đổi sang máy chủ giả.
- Mọi kết nối ra ngoài máy bị chặn và ghi ra stderr bằng dấu `EGRESS_MARKER`.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from ipaddress import ip_address
from typing import Any

EGRESS_MARKER = "CONTRACT_EGRESS_BLOCKED"


class EgressBlockedError(OSError):
    pass


def is_local(host: object) -> bool:
    if host is None:
        return True
    name = host.decode("ascii", "replace") if isinstance(host, (bytes, bytearray)) else str(host)
    if name.lower() in {"", "localhost"}:
        return True
    try:
        return ip_address(name).is_loopback
    except ValueError:
        return False


def block_egress() -> None:
    """Audit hook bắt cả tra tên miền lẫn kết nối bằng địa chỉ số. Không gỡ được sau khi cài."""
    def hook(event: str, args: tuple[Any, ...]) -> None:
        if event == "socket.getaddrinfo":
            host = args[0]
        elif event == "socket.connect" and isinstance(args[1], tuple):
            host = args[1][0]
        else:
            return
        if not is_local(host):
            print(EGRESS_MARKER, host, file=sys.stderr, flush=True)
            raise EgressBlockedError("Contract tests permit loopback connections only")

    sys.addaudithook(hook)


def redirect_providers(upstream_url: str) -> None:
    import litellm

    from tests.contract.mock_upstream import VENDOR_PATHS

    complete = litellm.acompletion

    async def redirected(*args: Any, api_base: str, **kwargs: Any) -> Any:
        return await complete(*args, api_base=upstream_url + VENDOR_PATHS[api_base], **kwargs)

    litellm.acompletion = redirected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    port = parser.parse_args().port

    block_egress()
    redirect_providers(os.environ["CONTRACT_UPSTREAM_URL"])

    import uvicorn

    from src.main import app

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    # Vòng lặp mặc định trên Windows mở kết nối không qua socket.connect nên lọt audit hook ở trên.
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(server.serve())


if __name__ == "__main__":
    main()

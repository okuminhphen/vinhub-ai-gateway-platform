"""Mẫu request mà Gateway Go dùng để so với Python phải khớp với schema hiện tại (specs/013)."""

import subprocess
import sys


def test_request_golden_is_up_to_date() -> None:
    """Hỏng nghĩa là schema của /v1/chat/completions đã đổi: chạy python -m scripts.export_request_golden."""
    result = subprocess.run(
        [sys.executable, "-m", "scripts.export_request_golden", "--check"], capture_output=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr

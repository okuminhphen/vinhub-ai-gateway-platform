"""Mẫu tính chi phí và chọn model mà Gateway Go dùng để so với Python phải khớp với code hiện tại (specs/013)."""

import subprocess
import sys


def test_routing_golden_is_up_to_date() -> None:
    """Hỏng nghĩa là cách tính của Python đã đổi: chạy python -m scripts.export_routing_golden, rồi sửa gateway/internal/routing."""
    result = subprocess.run(
        [sys.executable, "-m", "scripts.export_routing_golden", "--check"], capture_output=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr

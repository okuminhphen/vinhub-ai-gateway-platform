"""Những phần Gateway Python và Gateway Go phải viết giống hệt nhau vì cùng dùng một Redis (specs/013)."""

from pathlib import Path

from src.services import rate_limit

AUTH = Path(__file__).resolve().parents[2] / "gateway" / "internal" / "auth"


def test_both_gateways_count_requests_with_the_same_script() -> None:
    assert (AUTH / "sliding_window.lua").read_text(encoding="utf-8").strip() == rate_limit._SLIDING_WINDOW.strip()


def test_both_gateways_count_under_the_same_key() -> None:
    assert f'"{rate_limit.REDIS_KEY_PREFIX}:" + environment + ":"' in (AUTH / "ratelimit.go").read_text(encoding="utf-8")

"""Cấu hình triển khai không được mở endpoint nội bộ ra ngoài."""

from pathlib import Path

import pytest

NGINX = sorted((Path(__file__).parents[1] / "deploy/ec2/nginx").iterdir())


def test_every_nginx_file_is_checked():
    assert [path.name for path in NGINX] == ["internal.conf", "public-http.conf.template", "public-https.conf.template"]


@pytest.mark.parametrize("path", NGINX, ids=lambda path: path.name)
def test_nginx_blocks_internal_endpoints(path):
    text = path.read_text(encoding="utf-8")

    assert text.count("location ^~ /internal/ { return 404; }") == text.count("server {") == 1

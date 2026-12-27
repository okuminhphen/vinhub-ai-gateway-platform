"""Cấu hình triển khai: endpoint nội bộ không mở ra ngoài, và chia traffic /v1 cho Gateway Go."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
DEPLOY = ROOT / "deploy/ec2"
NGINX = sorted(path for path in (DEPLOY / "nginx").iterdir() if path.is_file())


def test_every_nginx_file_is_checked():
    assert [path.name for path in NGINX] == ["internal.conf", "public-http.conf.template", "public-https.conf.template"]


@pytest.mark.parametrize("path", NGINX, ids=lambda path: path.name)
def test_nginx_blocks_internal_endpoints(path):
    text = path.read_text(encoding="utf-8")

    assert text.count("location ^~ /internal/ { return 404; }") == text.count("server {") == 1


@pytest.mark.parametrize("name", ["internal.conf", "public-https.conf.template"])
def test_both_proxies_split_v1_the_same_way(name):
    text = (DEPLOY / "nginx" / name).read_text(encoding="utf-8")

    assert "include /etc/nginx/gateway/*.conf;" in text
    assert "proxy_pass http://$v1_upstream;" in text.split("location ^~ /v1/ {")[1].split("}")[0]


def test_committed_share_sends_everything_to_python():
    assert "{ * python; }" in (DEPLOY / "nginx/gateway/share.conf").read_text(encoding="utf-8")


def test_reload_does_not_drop_idle_connections():
    assert "\nkeepalive_min_timeout 10s;" in (DEPLOY / "nginx/gateway/v1.conf").read_text(encoding="utf-8")


def test_go_gateway_does_not_get_secrets_it_does_not_need():
    service = yaml.safe_load((DEPLOY / "compose.gateway.yml").read_text(encoding="utf-8"))["services"]["gateway"]

    assert "env_file" not in service
    assert not {"AUTH_SECRET", "POSTGRES_PASSWORD", "INTERNAL_AUTH_PUBLIC_KEYS"} & set(service["environment"])
    assert service["environment"]["DATABASE_URL"].startswith("postgresql://vinhub_gateway:")


def test_go_gateway_is_given_every_setting_it_reads():
    config = (ROOT / "gateway/internal/config/config.go").read_text(encoding="utf-8")
    service = yaml.safe_load((DEPLOY / "compose.gateway.yml").read_text(encoding="utf-8"))["services"]["gateway"]

    # Ba biến do image đặt sẵn và một biến chỉ dùng khi test.
    built_in = {"GATEWAY_ADDRESS", "GATEWAY_SHUTDOWN_TIMEOUT", "GATEWAY_TRACE_DIR", "GATEWAY_TEST_PROVIDER_URL"}
    assert set(re.findall(r'env:"([A-Z0-9_]+)', config)) - built_in == set(service["environment"])
    assert {"F01_RESPONSE_CACHE_KEY", "F01_RESPONSE_CACHE_REDIS_URL", "F01_RESPONSE_CACHE_TIMEOUT_MS"} <= set(service["environment"])


def test_database_role_covers_exactly_the_tables_go_reads():
    role = (DEPLOY / "postgres/gateway-role.sql").read_text(encoding="utf-8")
    queries = "".join(path.read_text(encoding="utf-8") for path in (ROOT / "gateway/internal/store").glob("*.sql.go"))

    granted = re.search(r"GRANT SELECT ON (.+) TO vinhub_gateway;", role)[1]
    assert set(granted.split(", ")) == set(re.findall(r"(?:FROM|JOIN) (\w+)", queries))


FAKE_DOCKER = """#!/bin/sh
echo "$*" >> "$CALLS"
case "$1 $3 $4" in
  "ps "*) case "$*" in *service=proxy) echo box1 ;; esac ;;
  "exec nginx -t") exit "$NGINX_TEST" ;;
esac
[ "$1" != logs ] || cat "$LOGS"
"""


@pytest.fixture
def go_share(tmp_path):
    if not (shell := shutil.which("sh")):
        pytest.skip("sh is not installed")
    (tmp_path / "nginx/gateway").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    for name in ("go-share.sh", "nginx/gateway/share.conf"):
        (tmp_path / name).write_bytes((DEPLOY / name).read_bytes().replace(b"\r\n", b"\n"))
    docker = tmp_path / "bin/docker"
    docker.write_bytes(FAKE_DOCKER.encode())
    docker.chmod(0o755)

    def run(*arguments, nginx_test=0, log=""):
        (tmp_path / "log").write_text(log, encoding="utf-8")
        done = subprocess.run(
            [shell, "go-share.sh", *arguments], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "NGINX_TEST": str(nginx_test),
                 "CALLS": (tmp_path / "calls").as_posix(), "LOGS": (tmp_path / "log").as_posix()},
        )
        rule = re.search(r"\{ (.*) \}", (tmp_path / "nginx/gateway/share.conf").read_text(encoding="utf-8"))[1]
        return done, rule

    run.calls = lambda: (tmp_path / "calls").read_text(encoding="utf-8").splitlines()
    return run


@pytest.mark.parametrize("share, rule", [
    ("0", "* python;"), ("5", "5% go; * python;"), ("099", "99% go; * python;"), ("100", "* go;"),
])
def test_share_is_written_and_reloaded(go_share, share, rule):
    done, written = go_share(share)

    assert (done.returncode, written) == (0, rule), done.stderr
    assert go_share.calls()[-1] == "exec box1 nginx -s reload"
    assert f"{int(share)}%" in go_share()[0].stdout


@pytest.mark.parametrize("share", ["101", "-1", "5%", "abc", "", "1000"])
def test_bad_share_changes_nothing(go_share, share):
    done, written = go_share(share)

    assert done.returncode == 1 and written == "* python;"
    assert not any("reload" in call for call in go_share.calls())


def test_share_is_restored_when_nginx_rejects_it(go_share):
    go_share("25")
    done, written = go_share("50", nginx_test=1)

    assert done.returncode == 1 and written == "25% go; * python;"
    assert sum("reload" in call for call in go_share.calls()) == 1


def test_report_counts_the_gateway_that_answered(go_share):
    line = '10.0.0.1 [26/Dec/2026:16:54:56 +0000] POST /v1/chat/completions gateway={} status={} time=0.1 request=r upstream="{}"\n'
    done, _ = go_share("report", "5m", log="".join(line.format(*values) for values in (
        ("python", 200, "10.0.0.2:8000"), ("go", 200, "10.0.0.3:8100"), ("go", 502, "10.0.0.3:8100"),
        ("go", 429, "10.0.0.3:8100"), ("go", 200, "10.0.0.3:8100, 10.0.0.2:8000"), ("go", 200, "10.0.0.2:8000"),
    )) + "10.0.0.1 - - GET /api/v1/apps\n")

    rows = {row.split()[0]: row.split()[1:] for row in done.stdout.splitlines()[1:3]}
    assert rows == {"python": ["3", "0", "0", "0.00"], "go": ["3", "1", "1", "33.33"]}
    assert done.stdout.splitlines()[3].endswith(": 2")

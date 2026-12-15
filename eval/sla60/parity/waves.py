"""Controller on the review machine. SSH config aliases parEC, parGC."""

import base64
import subprocess as sp
import sys
import time
from pathlib import Path


def remote(host, cmd):
    payload = base64.b64encode(("set -eo pipefail\ncd /tmp/vhpar\n" + cmd).encode()).decode()
    return sp.check_output(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ServerAliveInterval=8",
            "-F",
            str(root / "hosts"),
            host,
            "echo " + payload + "|base64 -d|bash",
        ],
        text=True,
    ).strip()


check = """test ! -f stop
systemctl is-active --quiet vhparwatch
test $(($(date +%s)-$(stat -c %Y host.jsonl))) -lt 5"""
drive = """sudo docker run --rm --network host --name vhpar-driver --label com.docker.compose.project=vhpar --ulimit nofile=65536:65536 --add-host c5-app-t135.vinhub.duckdns.org:10.200.0.1 -v "$PWD:/measure" -w /measure -e PYTHONPATH=/measure/deps python:3.11-slim python driver.py"""
health = """test "$(curl --max-time 3 -so /dev/null -w '%{http_code}' https://c5-app-t135.vinhub.duckdns.org/health)" = 200"""


def wave(spec):
    name, b, r, n, hz, c = spec.split(",")
    assert name.isalnum() and all(x.isdecimal() for x in (b, r, n, hz, c))
    assert int(n) <= 4000 or 0 < int(hz) <= 100
    remote(
        "parEC",
        check
        + "\ntest ! -e data/blocked\npython3 tune.py "
        + b
        + " "
        + r
        + " "
        + c
        + " 2>tune.log\nsleep 3\n"
        + health,
    )
    print("start", name, time.strftime("%H:%M:%S"), flush=True)
    out = remote("parGC", check + "\ntest ! -e " + name + ".json\n" + drive + " " + name + " " + n + " " + hz)
    print(out, flush=True)
    print(
        remote(
            "parEC",
            check
            + "\ntest ! -e data/blocked\n"
            + health
            + f"""\nawk '$1=="{name}" {{a[$3]++}}END{{for(k in a)print k,a[k]}}' public.log
echo '{spec}' >>cases""",
        ),
        flush=True,
    )
    time.sleep(6 if name in {"Natural", "F800", "F1000", "F1500", "F2000"} else 32)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    for spec in sys.argv[2:]:
        wave(spec)

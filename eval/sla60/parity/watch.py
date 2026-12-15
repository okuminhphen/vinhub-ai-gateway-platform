"""Host and container counters, no application payloads."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

side = sys.argv[1]


def fields(p):
    return dict(x.split()[:2] for x in Path(p).read_text().splitlines())


def read():
    v = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return sum(v), sum(v[3:5])


def inventory():
    s = subprocess.check_output(["docker", "ps", "--no-trunc", "--format", "{{.Names}} {{.ID}}"], text=True)
    return {
        n: Path("/sys/fs/cgroup/system.slice/docker-" + i + ".scope") for n, i in (x.split() for x in s.splitlines())
    }


last = {}


def stats(name, p, t):
    u = int(fields(p / "cpu.stat")["usage_usec"])
    x, old = last.get(name, (u, t - 1))
    last[name] = (u, t)
    v = [
        round((u - x) / max(0.001, t - old) / 1e4, 2),
        int((p / "memory.current").read_text()) // 1048576,
        int(fields(p / "memory.events")["oom_kill"]),
    ]
    if name.startswith("vhpar-backend") or name == "vhpar-nginx-1":
        fd = sockets = 0
        for pid in (p / "cgroup.procs").read_text().split():
            try:
                for f in Path("/proc/" + pid + "/fd").iterdir():
                    fd += 1
                    try:
                        sockets += os.readlink(f).startswith("socket:")
                    except OSError:
                        pass
            except OSError:
                pass
        v.extend([fd, sockets])
    return v


prev = read()
start = time.monotonic()
hot = 0
for i in range(14400):
    if Path("finish").exists():
        break
    if i % 3 == 0:
        paths = inventory()
    t = time.time()
    a, b = read()
    mem = fields("/proc/meminfo")
    row = dict(
        t=t,
        cpu=round(100 * (1 - (b - prev[1]) / max(1, a - prev[0])), 3),
        ram=(int(mem["MemTotal:"]) - int(mem["MemAvailable:"])) // 1024,
        oom=int(fields("/proc/vmstat")["oom_kill"]),
        containers={},
    )
    prev = a, b
    for name, p in paths.items():
        try:
            row["containers"][name] = stats(name, p, t)
        except (OSError, KeyError):
            pass
    prod = sum(v[0] for k, v in row["containers"].items() if k.startswith("smartroute-")) / os.cpu_count()
    row["prod"] = round(prod, 3)
    hot = hot + 1 if prod > 90 else 0
    if side == "ec2":
        row["health"] = subprocess.run(
            [
                "curl",
                "--max-time",
                "2",
                "-so",
                "/dev/null",
                "-w",
                "%{http_code}",
                "https://c5-app-t135.vinhub.duckdns.org/health",
            ],
            capture_output=True,
            text=True,
        ).stdout
    row["abort"] = hot >= 15 or row.get("health", "200") != "200" or int(mem["MemAvailable:"]) < 800000
    print(json.dumps(row), flush=True)
    if row["abort"]:
        Path("stop").touch()
        project = "vhpar"
        ids = subprocess.check_output(
            ["docker", "ps", "-q", "--filter", "label=com.docker.compose.project=" + project], text=True
        ).split()
        if ids:
            subprocess.run(["docker", "kill", *ids], stdout=subprocess.DEVNULL)
        break
    time.sleep(max(0, start + i + 1 - time.monotonic()))

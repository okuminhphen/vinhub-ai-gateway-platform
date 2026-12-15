"""Run from the checkout on a machine with existing SSH and gcloud access."""

import argparse
import base64
import json
import re
import shlex
import shutil
import subprocess as sp
import sys
import tarfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REMOTE = "/tmp/vhsla15"
PROJECT = "vhzero-sla"
IMAGE = "smartroute-irt:0b50bb6e20a1b419824ebf5989d50527cdd7f63c"


def encode(script):
    return "echo " + base64.b64encode(("set -eo pipefail\n" + script).encode()).decode() + " | base64 -d | bash"


def check(cmd):
    return sp.check_output(cmd, text=True, stderr=sp.DEVNULL).strip()


def checked_id(stdout):
    value = stdout.splitlines()[-1]
    if not re.fullmatch("[0-9a-f]{64}", value):
        raise RuntimeError("No unambiguous temporary container ID")
    return value


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--ec2", required=True)
    cli.add_argument("--key", required=True)
    cli.add_argument("--project", required=True)
    cli.add_argument("--vm", default="smartroute-router")
    cli.add_argument("--zone", default="australia-southeast1-c")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    d = args.out.resolve()
    d.mkdir(parents=True, exist_ok=False)
    flags = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-i", args.key]
    cloud = [
        shutil.which("gcloud") or "gcloud",
        "compute",
        "ssh",
        args.vm,
        "--quiet",
        "--project=" + args.project,
        "--zone=" + args.zone,
    ]

    def ec(cmd):
        return check(["ssh", *flags, args.ec2, encode(cmd)])

    def local(cmd):
        return ec("cd " + REMOTE + "\n" + cmd)

    def gcp(cmd):
        return check([*cloud, "--command=" + encode(cmd)])

    def post():
        info = ec("""sudo docker ps --format '{{.Names}} {{.Status}}'
for kind in container network volume;do sudo docker "$kind" ls -q --filter name=vhzero|wc -l;done
cat /sys/class/net/wg0/statistics/{tx_dropped,rx_dropped}
sudo docker exec smartroute-postgres-1 sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from requests"'
curl -fsS -o /dev/null -w '%{http_code}' https://c5-app-t135.vinhub.duckdns.org/health""")
        return [
            info,
            gcp("""sudo docker ps --filter name=smartroute-gcp-router --format '{{.Names}} {{.Status}}'
for kind in container network volume;do sudo docker "$kind" ls -q --filter name=vhzero|wc -l;done
cat /sys/class/net/wg0/statistics/{tx_dropped,rx_dropped}
test -z "$(sudo ss -ltnH 'sport = :8091')" """),
        ]

    (d / "before.json").write_text(json.dumps(post()))
    with tarfile.open(d / "source.tgz", "w:gz") as t:
        for file in HERE.iterdir():
            if file.suffix in {".py", ".json", ".yml", ".sh", ".conf"}:
                t.add(file, "src/" + file.name)
    ec(
        """for kind in container network volume; do
 test -z "$(sudo docker "$kind" ls -q --filter name=vhzero)"
done
test -z "$(sudo docker ps -aq --filter name=vhzero)"
test -z "$(sudo docker ps -aq --filter label=com.docker.compose.project=vhzero-sla)"
for unit in vhsla15A vhsla15B vhsla15health;do
 if systemctl is-active --quiet "$unit";then exit 1;fi
done
mkdir -m700 """
        + REMOTE
    )
    irt = ""
    stop = threading.Event()
    closed = threading.Event()

    def remove_irt():
        if irt:
            gcp(f"sudo docker rm -fv {shlex.quote(irt)};test -z \"$(sudo ss -ltnH 'sport = :8091')\"")

    def watch():
        cmd = encode("sudo python3 -u - gcp <<'PY'\n" + (HERE / "monitor.py").read_text() + "\nPY")
        with (
            (d / "gcp.jsonl").open("w") as f,
            sp.Popen([*cloud, "--command=" + cmd], stdout=sp.PIPE, text=True, stderr=sp.DEVNULL) as proc,
        ):
            try:
                for line in proc.stdout:
                    if closed.is_set():
                        break
                    if not line.startswith("{"):
                        continue
                    f.write(line)
                    f.flush()
                    if json.loads(line)["abort"]:
                        break
            finally:
                proc.terminate()
                if not closed.is_set():
                    stop.set()
                    local("sudo bash src/stop.sh")

    try:
        sp.run(["scp", "-q", *flags, str(d / "source.tgz"), args.ec2 + ":" + REMOTE + "/source.tgz"], check=True)
        local("""tar -xzf source.tgz
sed -i 's/\\r$//' src/*.sh src/*.conf
cp src/nginx.conf src/nginx.base
sudo systemd-run --quiet --unit=vhsla15health --working-directory="$PWD" -p StandardOutput=file:$PWD/health.jsonl /usr/bin/python3 "$PWD/src/monitor.py" ec2""")
        irt = checked_id(
            gcp(
                "sudo docker run -d --name vhzero-sla-irt --cpus=1 --memory=2300m -e IRT_ROUTER_NUM_THREADS=1 -p 10.200.0.2:8091:8090 "
                + IMAGE
            )
        )
        thread = threading.Thread(target=watch, daemon=True)
        thread.start()
        for _ in range(60):
            if stop.is_set():
                raise RuntimeError("GCP monitor stopped")
            if (d / "gcp.jsonl").exists() and (d / "gcp.jsonl").stat().st_size:
                break
            time.sleep(1)
        else:
            raise RuntimeError("No GCP samples")
        for mode in "AB":
            port = 8091 if mode == "A" else 8090
            local(f"""curl --retry 8 --retry-connrefused -fsS http://10.200.0.2:{port}/health >/dev/null
sudo systemd-run --unit=vhsla15{mode} --working-directory="$PWD" -p StandardOutput=file:$PWD/{mode}.log -p StandardError=file:$PWD/{mode}.err /bin/bash "$PWD/src/run.sh" {mode}""")
            while True:
                time.sleep(5)
                if stop.is_set() or not thread.is_alive() or time.time() - (d / "gcp.jsonl").stat().st_mtime > 15:
                    local("sudo bash src/stop.sh")
                    raise RuntimeError("GCP abort or stale monitor")
                state = local(
                    f"test ! -e stop;systemctl is-active --quiet vhsla15health;tail -1 {mode}.log;systemctl is-active vhsla15{mode} || true"
                )
                print(state, flush=True)
                if "measured" in state:
                    break
                if not state.endswith("\nactive"):
                    raise RuntimeError("load unit stopped")
            if mode == "A":
                remove_irt()
                irt = ""
            local("sudo bash src/finish.sh " + mode)
        closed.set()
        local("""touch finish;sleep 2
tar -czf raw.tgz health.jsonl A.log B.log {A,B}/*.{txt,json,jsonl,gz,time} {A,B}/states B/timing.log B/pool""")
        sp.run(["scp", "-q", *flags, args.ec2 + ":" + REMOTE + "/raw.tgz", str(d / "raw.tgz")], check=True)
        with tarfile.open(d / "raw.tgz") as t:
            t.extractall(d, filter="data")
        thread.join(15)
        sp.run([sys.executable, str(HERE / "analyze.py"), str(d)], check=True)
    finally:
        closed.set()
        try:
            remove_irt()
        finally:
            local("""touch finish stop
sudo systemctl stop vhsla15A vhsla15B vhsla15health 2>/dev/null || true
if test -f src/B.yml && test -d data;then sudo docker compose -p vhzero-sla -f src/B.yml --project-directory "$PWD" down -v --remove-orphans;fi
test "$(pwd -P)" = /tmp/vhsla15
cd /tmp && sudo rm -r --one-file-system -- /tmp/vhsla15""")
            (d / "after.json").write_text(json.dumps(post()))


if __name__ == "__main__":
    main()

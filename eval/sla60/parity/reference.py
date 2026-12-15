import collections
import json
import subprocess
import time
import urllib.request
from pathlib import Path

picks = []
for i, body in enumerate(json.loads(Path("prompts.json").read_text())):
    if Path("stop").exists():
        raise SystemExit(1)
    if i % 10 == 0:
        subprocess.run(
            ["curl", "--max-time", "3", "-fsS", "https://c5-app-t135.vinhub.duckdns.org/health"],
            stdout=subprocess.DEVNULL,
            check=True,
        )
    data = json.dumps(dict(body, mode="can_bang")).encode()
    req = urllib.request.Request("http://10.200.0.2:8090/route", data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=4) as resp:
        picks.append(json.load(resp)["model"].removeprefix("chat-"))
    time.sleep(0.07)
print(collections.Counter(picks))
Path("mix.json").write_text(json.dumps(picks))

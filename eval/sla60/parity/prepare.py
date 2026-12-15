"""Extend the original SLA60 instrumentation without editing the Gateway."""

import shutil
import sys
from pathlib import Path


def prepare(dest):
    root = Path(__file__).resolve().parent
    dest.mkdir(exist_ok=True, parents=True)
    for name in ["experiment.py", "estimates.json", "pg.py"]:
        shutil.copy(root.parent / name, dest / name)
    for name in [
        "seed_many.py",
        "watch.py",
        "driver.py",
        "reference.py",
        "clone.py",
        "tune.py",
        "inputs.py",
        "export.sh",
    ]:
        if (root / name).exists():
            shutil.copy(root / name, dest / name)
    s = (root.parent / "server.py").read_text()
    s = (
        s[: s.index("app_id, _, auth")]
        + """
from urllib.parse import urlsplit
sys.path.insert(0,"/app")
assert urlsplit(os.environ["DATABASE_URL"]).hostname=="postgres"
assert urlsplit(os.environ["DATABASE_URL"]).path=="/zero"
os.environ["F01_EXTERNAL_EGRESS_APP_IDS"]=Path('/out/allow').read_text()
for vendor in ["GROQ","OPENAI","GEMINI","ANTHROPIC","DEEPSEEK","DASHSCOPE"]:
    os.environ.setdefault(vendor+"_API_KEY",secrets.token_hex(24))
"""
        + s[s.index("allowed = {") :]
    )
    s = s.replace('socket.gethostbyname("db")', 'socket.gethostbyname("postgres")')
    s = s.replace(
        'planned = delay(group, model, row["index"], row["calls"])',
        """simulated=model
    if group.startswith("F") and row["calls"]==1:
        simulated=json.loads(Path("/bench/forced.json").read_text())[row["index"]%304]
    if row["calls"]==1:
        row["simulated"]=simulated
        row["leak"]=any(v in str(kwargs.get("messages")) for v in ("pilot-parity@example.test","0901234567"))
    planned=delay("Variable", simulated, row["index"], row["calls"])""",
    )
    (dest / "entry.py").write_text(s, newline="\n")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))

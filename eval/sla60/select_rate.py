import json
from pathlib import Path


def choose(rows):
    return (
        max(int(k[1:]) for k, v in rows.items() if k.startswith("S") and good(v)),
        round(0.7 * max(v["rate"] for k, v in rows.items() if k.startswith("B") and good(v))),
    )


def good(v):
    return v["ok"] == v["count"] and not v["late"] and not v["errors"]


if __name__ == "__main__":
    print(*choose({p.stem: json.loads(p.read_text()) for p in Path("data").glob("[BS][0-9]*.json")}))

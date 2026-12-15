"""Build private test inputs and the explicit DeepSeek sensitivity scenario."""

import json
import subprocess as sp
from pathlib import Path


def extract(target):
    blob = sp.check_output(["git", "cat-file", "blob", "25a3c2d1112d8fa41d0ccbbe94555e4e42aa8ec0"])
    records = [json.loads(s) for s in blob.splitlines()]
    assert len(records) == 305 and all(r["split"] == "test" and not r["meta"]["pii"] for r in records)
    target.write_text(json.dumps([r["request"] for r in records[:304]]))


def mix(picks):
    picks = list(picks)
    if len(picks) != 304 or picks.count("deepseek-v4-flash") != 125:
        raise ValueError("Reference mix differs from December run")
    for i in [i for i, k in enumerate(picks) if k == "claude-haiku-5-5"][:2]:
        picks[i] = "deepseek-v4-flash"
    assert picks.count("deepseek-v4-flash") == 127
    return picks


if __name__ == "__main__":
    if Path("mix.json").exists():
        Path("forced.json").write_text(json.dumps(mix(json.loads(Path("mix.json").read_text()))))
    else:
        extract(Path("prompts.json"))

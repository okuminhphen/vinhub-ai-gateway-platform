import hashlib
import json
from pathlib import Path


def delay(group, model, index, attempt):
    if group != "Variable":
        return 15.0
    estimates = json.loads(Path(__file__).with_name("estimates.json").read_text())
    name = model.removeprefix("chat-")
    base = estimates[name]
    seed = hashlib.sha256(f"{index}-{name}-{attempt}".encode()).digest()
    return base * (0.8 + 0.4 * int.from_bytes(seed[:4], "big") / 2**32)


def classify(errors, late, rejected, oom):
    if errors or late or oom:
        return "broken"
    return "shed" if rejected else "pass"

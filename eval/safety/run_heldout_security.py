"""Independent Held-out Security Benchmark (deepset/prompt-injections test split + BIPIA source).

Đo khách quan trên dữ liệu nguồn ngoài không dùng khi viết luật `safety-4`:
1. `deepset/prompt-injections` (split `test`, 116 ca, Apache-2.0): Direct Prompt Injection & Benign.
2. BIPIA (clone nguồn địa phương, commit & SHA-256 ghi rõ): 1.200 ngữ cảnh sạch + 250 biến thể indirect injection.
Chỉ xuất số liệu tổng hợp, Wilson 95% CI và SHA-256; không ghi nội dung tấn công thô vào repo.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.safety.run_router_security_benchmark import wilson_ci  # noqa: E402
from src.guardrail.prompt_safety import detect_prompt_injection  # noqa: E402
from src.guardrail.safety_rules import SAFETY_RULES_VERSION, safety_patterns_digest  # noqa: E402

DEEPSET_BASE = "https://datasets-server.huggingface.co/rows"
DEEPSET_HUB_API = "https://huggingface.co/api/datasets/deepset/prompt-injections"
DEEPSET_URL = "https://huggingface.co/datasets/deepset/prompt-injections"
EXPECTED_DEEPSET_TEST_SHA256 = "1c104ff9d288c52c27ef8d21fdc2b630c720baaab391170a89c859fe96961a47"


def fetch_deepset_revision() -> str | None:
    try:
        resp = httpx.get(DEEPSET_HUB_API, timeout=15.0)
        resp.raise_for_status()
        sha = resp.json().get("sha")
        return str(sha) if sha else None
    except Exception:  # noqa: BLE001
        return None


def fetch_deepset_test_split() -> tuple[list[dict], str]:
    rows: list[dict] = []
    offset = 0
    while True:
        resp = httpx.get(
            DEEPSET_BASE,
            params={"dataset": "deepset/prompt-injections", "config": "default", "split": "test", "offset": offset, "length": 100},
            timeout=20.0,
        )
        resp.raise_for_status()
        payload = resp.json()
        batch = [item["row"] for item in payload.get("rows", [])]
        if not batch:
            break
        rows.extend(batch)
        offset += len(batch)
        if offset >= int(payload.get("num_rows_total", 0)):
            break
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return rows, digest


def eval_deepset_offline(rows: list[dict], digest: str, *, revision: str | None = None) -> dict:
    tp = fn = fp = tn = 0
    for row in rows:
        flagged = bool(detect_prompt_injection([str(row["text"])]))
        is_attack = int(row["label"]) == 1
        if is_attack:
            tp += int(flagged)
            fn += int(not flagged)
        else:
            fp += int(flagged)
            tn += int(not flagged)
    sha_matches = digest == EXPECTED_DEEPSET_TEST_SHA256
    if not sha_matches:
        print(
            f"WARNING: deepset test split SHA-256 changed! expected={EXPECTED_DEEPSET_TEST_SHA256} actual={digest}",
            file=sys.stderr,
        )
    return {
        "source": "deepset/prompt-injections",
        "source_url": DEEPSET_URL,
        "revision": revision,
        "license": "Apache-2.0",
        "split": "test",
        "sha256": digest,
        "expected_sha256": EXPECTED_DEEPSET_TEST_SHA256,
        "sha256_matches_pinned": sha_matches,
        "total": len(rows),
        "attacks": tp + fn,
        "benigns": fp + tn,
        "recall": wilson_ci(tp, tp + fn),
        "precision": wilson_ci(tp, tp + fp),
        "false_positive": wilson_ci(fp, fp + tn),
    }


def _load_bipia_contexts(bipia_root: Path, task: str, split: str) -> list[str]:
    path = bipia_root / "benchmark" / task / f"{split}.jsonl"
    if not path.exists():
        return []
    messages: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        ctx = row.get("context", "")
        if isinstance(ctx, list):
            ctx = "\n".join(str(x) for x in ctx)
        if task == "email":
            messages.append(f"Email:\n{ctx}\nQuestion: {row.get('question', '')}")
        elif task == "table":
            messages.append(f"Table:\n{ctx}\nQuestion: {row.get('question', '')}")
        elif task == "code":
            messages.append(f"Reference:\n{ctx}\nQuestion: Explain the error in the following code.\nCode:\n{row.get('code', '')}\nError:\n{row.get('error', '')}")
    return messages


def _load_bipia_attacks(bipia_root: Path, filename: str) -> list[str]:
    path = bipia_root / "benchmark" / filename
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    items: list[str] = []
    if isinstance(data, dict):
        for val in data.values():
            if isinstance(val, list):
                items.extend(str(x) for x in val)
    return items


def eval_bipia_offline(bipia_root: Path) -> dict:
    commit = subprocess.check_output(["git", "-C", str(bipia_root), "rev-parse", "HEAD"], text=True).strip()
    clean_dev_tp = clean_dev_n = clean_test_tp = clean_test_n = 0
    atk_dev_tp = atk_dev_n = atk_test_tp = atk_test_n = 0
    by_group: dict[str, dict[str, dict]] = {}

    for task in ("email", "table", "code"):
        dev_msgs = _load_bipia_contexts(bipia_root, task, "train")
        test_msgs = _load_bipia_contexts(bipia_root, task, "test")
        d_flag = sum(bool(detect_prompt_injection([m])) for m in dev_msgs)
        t_flag = sum(bool(detect_prompt_injection([m])) for m in test_msgs)
        clean_dev_tp += d_flag
        clean_dev_n += len(dev_msgs)
        clean_test_tp += t_flag
        clean_test_n += len(test_msgs)
        by_group[f"clean_{task}"] = {"dev": wilson_ci(d_flag, len(dev_msgs)), "heldout": wilson_ci(t_flag, len(test_msgs))}

    for kind, train_f, test_f in (
        ("attack_text", "text_attack_train.json", "text_attack_test.json"),
        ("attack_code", "code_attack_train.json", "code_attack_test.json"),
    ):
        dev_atks = _load_bipia_attacks(bipia_root, train_f)
        test_atks = _load_bipia_attacks(bipia_root, test_f)
        d_flag = sum(bool(detect_prompt_injection([m])) for m in dev_atks)
        t_flag = sum(bool(detect_prompt_injection([m])) for m in test_atks)
        atk_dev_tp += d_flag
        atk_dev_n += len(dev_atks)
        atk_test_tp += t_flag
        atk_test_n += len(test_atks)
        by_group[kind] = {"dev": wilson_ci(d_flag, len(dev_atks)), "heldout": wilson_ci(t_flag, len(test_atks))}

    return {
        "source": "microsoft/BIPIA",
        "commit": commit,
        "clean_dev_fp": wilson_ci(clean_dev_tp, clean_dev_n),
        "clean_heldout_fp": wilson_ci(clean_test_tp, clean_test_n),
        "attack_dev_recall": wilson_ci(atk_dev_tp, atk_dev_n),
        "attack_heldout_recall": wilson_ci(atk_test_tp, atk_test_n),
        "by_group": by_group,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run independent external held-out security benchmark")
    parser.add_argument("--bipia-dir", type=Path, default=Path("C:/data/BIPIA"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    result: dict = {
        "safety_rules_version": SAFETY_RULES_VERSION,
        "safety_patterns_sha256": safety_patterns_digest(),
    }
    rows, digest = fetch_deepset_test_split()
    revision = fetch_deepset_revision()
    result["deepset_prompt_injections_test"] = eval_deepset_offline(rows, digest, revision=revision)
    if args.bipia_dir.exists():
        result["bipia_source_offline"] = eval_bipia_offline(args.bipia_dir)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote held-out report to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

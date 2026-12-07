"""Chấm benchmark công khai với rule, hoặc EvalPlus trong Docker cách ly."""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from fractions import Fraction
from uuid import uuid4

HUMANEVAL_IMAGE = "ganler/evalplus:latest"
CONTAINER_TIMEOUT = 60
_BOX = re.compile(r"\\(?:boxed|fbox)\s*\{")
_FRACTION = re.compile(r"([+-]?)\\(?:dfrac|tfrac|frac)\{([+-]?\d+)\}\{([+-]?\d+)\}")
_PYTHON_FENCE = re.compile(r"```(?:python|py)?[ \t]*\r?\n(.+?)```", re.DOTALL | re.IGNORECASE)

# Chạy bên trong Docker. Chỉ giữ verdict, không đẩy code/đáp án ra stdout.
_SANDBOX = """
import contextlib
import importlib
import json
import os
import sys
from hashlib import sha256
from pathlib import Path

data = json.load(sys.stdin)
problem = data["problem"]
task = problem["task_id"]
os.chdir("/tmp")
with open(os.devnull, "w") as silence:
    with contextlib.redirect_stdout(silence), contextlib.redirect_stderr(silence):
        module = importlib.import_module("evalplus.evaluate")
        module.get_human_eval_plus = lambda **options: {task: problem}
        module.get_human_eval_plus_hash = lambda **options: sha256(json.dumps(problem).encode()).hexdigest()
        Path("/tmp/samples.jsonl").write_text(json.dumps({"task_id": task, "solution": data["solution"]}) + "\\n")
        module.evaluate(dataset="humaneval", samples="/tmp/samples.jsonl", parallel=1)
        result = json.loads(Path("/tmp/samples_eval_results.json").read_text())["eval"][task][0]
print(json.dumps({"passed": result["base_status"] == result["plus_status"] == "pass"}))
"""


def _boxed(text: str) -> str | None:
    matches = list(_BOX.finditer(text))
    for match in reversed(matches):
        level = 1
        for end in range(match.end(), len(text)):
            if text[end] == "{":
                level += 1
            elif text[end] == "}":
                level -= 1
            if level == 0:
                return text[match.end():end]
    return None


def normalize_math(text: str) -> str | Fraction:
    lines = text.strip().splitlines()
    text = _boxed(text) or (lines[-1] if lines else "")
    text = re.sub(r"\s+|\\left|\\right|\\,|\$", "", text.strip().rstrip("."))
    if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
        text = text.replace(",", "")
    fraction = _FRACTION.fullmatch(text)
    if fraction:
        sign, numerator, denominator = fraction.groups()
        text = f"{-int(numerator) if sign == '-' else int(numerator)}/{denominator}"
    try:
        return Fraction(text)
    except (ValueError, ZeroDivisionError):
        return text


def grade_answer(dataset: str, answer: str, reference: str) -> bool:
    if not answer.strip():
        return False
    if dataset == "math-500":
        return normalize_math(answer) == normalize_math(reference)
    letter = (_boxed(answer) or answer.strip().splitlines()[-1]).strip()
    match = re.fullmatch(r"(?:answer:\s*)?\(?([A-Z])\)?[.)]?", letter, re.IGNORECASE)
    return bool(match and match[1].upper() == reference)


def resolve_sandbox(image: str) -> str:
    if shutil.which("docker") is None:
        raise RuntimeError("HumanEval+ cần Docker và image EvalPlus đã có sẵn")
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image],
            capture_output=True, text=True, timeout=CONTAINER_TIMEOUT, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Không truy cập được Docker hoặc chưa có image EvalPlus local") from exc
    image_id = result.stdout.strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise RuntimeError("Không nhận diện được image EvalPlus local")
    return image_id


def _solution(answer: str, problem: dict) -> str:
    fenced = _PYTHON_FENCE.search(answer)
    candidate = fenced[1] if fenced else answer
    try:
        tree = ast.parse(candidate)
    except (SyntaxError, ValueError):
        return problem["prompt"] + "\n" + candidate
    if any(isinstance(node, ast.FunctionDef) and node.name == problem["entry_point"] for node in tree.body):
        return candidate
    return problem["prompt"] + "\n" + candidate


def grade_humaneval(answer: str, problem: dict, image_id: str) -> bool:
    name = f"p135-evalplus-{uuid4().hex}"
    command = [
        "docker", "run", "--rm", "-i", "--pull", "never", "--name", name, "--network", "none",
        "--read-only", "--cpus", "1", "--memory", "2g", "--memory-swap", "2g", "--pids-limit", "32",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=512m", "-e", "HOME=/tmp", "-e", "XDG_CACHE_HOME=/tmp",
        "-e", "OPENBLAS_NUM_THREADS=1", image_id, "python", "-I", "-c", _SANDBOX,
    ]
    payload = json.dumps({"solution": _solution(answer, problem), "problem": problem})
    try:
        result = subprocess.run(command, input=payload, capture_output=True, text=True, timeout=CONTAINER_TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15, check=False)
        except (OSError, subprocess.SubprocessError):
            pass
        return False
    if result.returncode:
        err_tail = (result.stderr or "").strip().splitlines()[-1:] or [""]
        raise RuntimeError(f"Sandbox EvalPlus lỗi (rc={result.returncode}): {err_tail[0]}")
    try:
        verdict = json.loads(result.stdout)["passed"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Sandbox EvalPlus thiếu verdict") from exc
    if type(verdict) is not bool:
        raise RuntimeError("Sandbox EvalPlus trả verdict sai schema")
    return verdict

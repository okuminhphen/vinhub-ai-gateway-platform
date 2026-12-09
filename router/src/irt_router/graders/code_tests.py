"""Chấm code_tests: trích code Python từ câu trả lời, ghép với test của nguồn (mbpp / humaneval), chạy trong Docker sandbox
(--network none, mount chỉ đọc, giới hạn RAM 512m / 1 CPU / 128 pid). KHÔNG BAO GIỜ chạy code trên máy chủ.

Không có Docker (thiếu lệnh, daemon không chạy) -> ném GraderUnavailable.
Ảnh sandbox: IRT_ROUTER_SANDBOX_IMAGE (mặc định router-sandbox:1); không có ảnh đó thì dùng python:3.12-slim như bản cũ.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .base import GraderUnavailable, clean

DEFAULT_IMAGE = "router-sandbox:1"  # python:3.12-slim + numpy + sortedcontainers
FALLBACK_IMAGE = "python:3.12-slim"
CODE_PRELUDE = (
    "from typing import *\n"
    "import math, re, sys, heapq, bisect, itertools, functools, collections, string\n"
    "from collections import *\n"
)
PASS_MARK = "__ALL_TESTS_PASSED__"
SUPPORTED_SOURCES = ("mbpp", "humaneval")

_sandbox_image_cache: list[str] = []


def extract_code(resp: str) -> str:
    """Khối code dài nhất: ưu tiên khối ```python```; rồi khối ``` không nhãn trông như code; rồi khối thiếu dấu đóng; rồi cả câu."""
    resp = clean(resp)
    tagged = re.findall(r"```(?:python|py|Python|python3)[ \t]*\n(.*?)```", resp, re.S)
    plain = re.findall(r"```[ \t]*\n(.*?)```", resp, re.S)

    def looks_code(b):
        return re.search(r"^\s*(def |class |import |from |print\(|for |while |if __name__)", b, re.M)

    for cands in (tagged, [b for b in plain if looks_code(b)]):
        if cands:
            return max(cands, key=len)  # khối code dài nhất (thường là lời giải đầy đủ)
    m = re.search(r"```(?:python|py|Python|python3)?[ \t]*\n(.*)$", resp, re.S)  # thiếu dấu đóng ``` (bị cắt)
    if m:
        return m.group(1)
    return resp


def build_program(response, tests: list[str]) -> str:
    """Chương trình chạy trong sandbox: prelude + code model + test của nguồn + in dấu đạt."""
    code = extract_code(str(response))
    return CODE_PRELUDE + code + "\n\n" + "\n".join(tests) + f'\nprint("{PASS_MARK}")\n'


def docker_available() -> bool:
    """Có lệnh docker và daemon trả lời?"""
    if shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def sandbox_image() -> str:
    """Ảnh Docker dùng để chấm; kiểm một lần. Không có Docker -> GraderUnavailable."""
    if not _sandbox_image_cache:
        if not docker_available():
            raise GraderUnavailable("không có Docker (thiếu lệnh hoặc daemon không chạy); không chấm code trên máy chủ")
        img = os.environ.get("IRT_ROUTER_SANDBOX_IMAGE") or DEFAULT_IMAGE
        ok = subprocess.run(["docker", "image", "inspect", img], capture_output=True).returncode == 0
        _sandbox_image_cache.append(img if ok else FALLBACK_IMAGE)
    return _sandbox_image_cache[0]


def docker_run(files: dict[str, str], cmd: list[str], timeout: int) -> tuple[int, str, str]:
    """Chạy `cmd` trong sandbox với các file đã ghi vào thư mục tạm (mount chỉ đọc). Trả (rc, stdout, stderr) cắt 3000 ký tự."""
    image = sandbox_image()
    d = Path(tempfile.mkdtemp(prefix="sbx_"))
    try:
        for name, content in files.items():
            (d / name).write_text(content, encoding="utf-8")
        full = [
            "docker", "run", "--rm", "--network", "none", "--memory", "512m", "--cpus", "1", "--pids-limit", "128",
            "-v", f"{d}:/w:ro", "-w", "/w", image, "timeout", str(timeout),
        ] + cmd
        p = subprocess.run(full, capture_output=True, text=True, timeout=timeout + 60, encoding="utf-8", errors="replace")
        return p.returncode, p.stdout[-3000:], p.stderr[-3000:]
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def grade_code_tests(response, rec: dict, meta: dict, timeout: int = 30) -> tuple[bool, dict]:
    """Chạy test của nguồn trong Docker sandbox; đạt khi rc == 0 và có dấu đạt trong stdout."""
    s = str(response or "").strip()
    if not s:
        return False, {"why": "câu trả lời rỗng"}
    if rec.get("source") not in SUPPORTED_SOURCES or not rec.get("tests"):
        raise ValueError(f"nguồn code không hỗ trợ hoặc thiếu tests: {rec.get('source')!r}")
    prog = build_program(response, rec["tests"])
    rc, out, err = docker_run({"t.py": prog}, ["python", "t.py"], timeout)
    ok = rc == 0 and PASS_MARK in out
    info = {"rc": rc, "out": out[-300:], "err": err[-300:]}
    if not ok:
        info["code_head"] = extract_code(str(response))[:400]  # để soát lỗi trích code
    return ok, info

"""Chấm sql_exec: chạy SQL của model và SQL đáp án trên cùng DB SQLite (chỉ đọc), so tập hàng kết quả.

Thư mục chứa DB: biến môi trường IRT_ROUTER_SQL_DBS, mặc định data/benchmark/sql_dbs; file `<db_id>.sqlite`.
Thiếu file DB -> ném GraderUnavailable (không phải False). SQL của model lỗi -> False.
"""
from __future__ import annotations

import math
import os
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path

from ..paths import BENCHMARK
from .base import GraderUnavailable

MAX_ROWS = 10000


def sql_dbs_dir() -> Path:
    """Thư mục DB SQLite (đọc biến môi trường mỗi lần gọi để test dễ đổi)."""
    env = os.environ.get("IRT_ROUTER_SQL_DBS")
    return Path(env) if env else BENCHMARK / "sql_dbs"


def db_path(db: str) -> Path:
    """Đường dẫn file `<db>.sqlite`; thiếu -> GraderUnavailable."""
    if not re.fullmatch(r"[\w\-.]+", str(db or "")):
        raise GraderUnavailable(f"db_id không hợp lệ: {db!r}")
    p = sql_dbs_dir() / f"{db}.sqlite"
    if not p.is_file():
        raise GraderUnavailable(f"không tìm thấy DB SQLite {p} (đặt biến môi trường IRT_ROUTER_SQL_DBS)")
    return p


def sql_of(s: str) -> str:
    """SQL trong câu trả lời: khối mã đầu tiên (không nhãn hoặc nhãn sql/sqlite), bỏ lời giải thích quanh nó;
    không có khối thì cả câu (bỏ dấu ``` dư)."""
    for lang, body in re.findall(r"```([\w+-]*)[ \t]*\r?\n(.*?)```", s, re.S):
        if lang.lower() in ("", "sql", "sqlite"):
            return body.strip()
    return re.sub(r"^\s*```(?:sqlite|sql)?\s*|\s*```\s*$", "", s, flags=re.I)


def sql_rows(query: str, db: str, timeout: float = 30) -> Counter:
    """Chạy `query` chỉ đọc trên DB `db`; trả Counter các hàng (tuple). Quá 10.000 hàng -> ValueError."""
    path = db_path(db)
    c = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    start = time.monotonic()
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
    c.set_authorizer(lambda action, *args: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY)
    c.set_progress_handler(lambda: time.monotonic() - start > timeout, 5000)
    try:
        rs = c.execute(query).fetchmany(MAX_ROWS + 1)
        if len(rs) > MAX_ROWS:
            raise ValueError("quá nhiều hàng kết quả")
        return Counter(tuple(row) for row in rs)
    finally:
        c.close()


def _sql_cell_close(a, b) -> bool:
    if isinstance(a, (int, float)) and not isinstance(a, bool) and isinstance(b, (int, float)) and not isinstance(b, bool):
        return math.isfinite(a) and math.isfinite(b) and math.isclose(float(a), float(b), rel_tol=1e-6, abs_tol=1e-9)
    return type(a) is type(b) and a == b


def sql_rows_equal(pred: Counter, gold: Counter) -> bool:
    """Hai túi hàng bằng nhau: khớp hẳn, hoặc ghép 1-1 các hàng khác nhau với sai số số thực 1e-6."""
    if pred == gold:
        return True
    if sum(pred.values()) != sum(gold.values()):
        return False
    common = pred & gold
    rp = list((pred - common).elements())
    rg = list((gold - common).elements())
    if len(rp) != len(rg):
        return False
    if not rp:
        return True
    if len(rp) <= 500:
        adj = [[] for _ in range(len(rp))]
        for i, r1 in enumerate(rp):
            for j, r2 in enumerate(rg):
                if len(r1) == len(r2) and all(_sql_cell_close(x, y) for x, y in zip(r1, r2)):
                    adj[i].append(j)
            if not adj[i]:
                return False
        match = [-1] * len(rg)

        def dfs(u, seen):
            for v in adj[u]:
                if seen[v]:
                    continue
                seen[v] = True
                if match[v] == -1 or dfs(match[v], seen):
                    match[v] = u
                    return True
            return False

        return all(dfs(i, [False] * len(rg)) for i in range(len(rp)))

    def key(row):
        return tuple(
            (0, round(float(x), 4)) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
            else (1, type(x).__name__, repr(x))
            for x in row
        )

    sp = sorted(rp, key=key)
    sg = sorted(rg, key=key)
    return all(len(r1) == len(r2) and all(_sql_cell_close(x, y) for x, y in zip(r1, r2)) for r1, r2 in zip(sp, sg))


def grade_sql_exec(response, rec: dict, meta: dict) -> tuple[bool, dict]:
    """Đạt khi kết quả SQL của model bằng kết quả SQL đáp án. Thiếu DB -> GraderUnavailable."""
    s = str(response or "").strip()
    if not s:
        return False, {"why": "câu trả lời rỗng"}
    db = meta.get("db_id")
    if not db:
        return False, {"why": "thiếu grading_metadata.db_id"}
    db_path(db)  # ném GraderUnavailable sớm, trước khi chạy SQL của model
    q = sql_of(s)
    try:
        pred = sql_rows(q, db)
    except (sqlite3.Error, ValueError) as e:
        return False, {"why": f"SQL của model lỗi: {str(e)[:150]}", "sql": q[:300]}
    try:
        gold = sql_rows(str(rec.get("answer") or ""), db)
    except (sqlite3.Error, ValueError) as e:
        return False, {"why": f"SQL đáp án lỗi: {str(e)[:150]}"}
    ok = sql_rows_equal(pred, gold)
    return ok, {"sql": q[:300], "pred_rows": sum(pred.values()), "gold_rows": sum(gold.values())}

"""Quy tắc chọn model.

Chọn model RẺ NHẤT có P ≥ τ trong danh sách xếp từ rẻ đến đắt. Không model nào đạt τ thì chọn model có P
cao nhất (hòa thì model rẻ hơn). Chuỗi dự phòng khi model lỗi: các model kế tiếp đạt τ theo thứ tự rẻ → đắt,
hết thì các model còn lại theo P giảm dần.
"""
from __future__ import annotations

from typing import Sequence


def select_cheapest_above_tau(order_cheap: Sequence[str], P: dict[str, float], tau: float) -> tuple[str, bool]:
    """Trả về (model, fallback). fallback=True khi không model nào đạt τ."""
    cand = [m for m in order_cheap if m in P]
    if not cand:
        raise ValueError("không có model nào để chọn")
    for m in cand:
        if P[m] >= tau:
            return m, False
    best = cand[0]
    for m in cand[1:]:
        if P[m] > P[best]:
            best = m
    return best, True


def fallback_chain(order_cheap: Sequence[str], P: dict[str, float], tau: float, chosen: str) -> list[str]:
    cand = [m for m in order_cheap if m in P and m != chosen]
    above = [m for m in cand if P[m] >= tau]
    rest = sorted((m for m in cand if P[m] < tau), key=lambda m: (-P[m], list(order_cheap).index(m)))
    return above + rest

"""IRT 2PL đa chiều theo nhóm hành vi, ước lượng MAP bằng PyTorch (L-BFGS).

Mô hình:
    θ[m, g] = θ_chung[m] + δ[m, g]                      (m: model, g: nhóm hành vi)
    P(đúng | m, i) = σ(a_i · (θ[m, g(i)] − b_i)),  a_i = exp(log_a_i) > 0
    Quan sát nhị thức: k đạt / n lần cho mỗi ô (câu, model).
Prior (độ lệch chuẩn): θ_chung ~ N(0,1), δ ~ N(0,0,5), log a ~ N(0,0,5), b ~ N(0,2).

Hai việc chính:
    fit_irt(cells)                 ước lượng toàn bộ θ, δ, a, b (dùng khi train lại từ đầu)
    fit_new_model(fit, cells_mới)  CỐ ĐỊNH a, b của câu mốc, chỉ ước lượng θ cho 1 model mới
                                   + độ lệch chuẩn Laplace từ Hessian (để biết θ chắc đến đâu)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np

from .. import paths

paths.setup_cache_env()

import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

PRIOR = dict(theta=1.0, delta=0.5, log_a=0.5, b=2.0)

Cell = tuple[str, str, str, int, int]  # (item_id, group, model, k, n)


def prob_correct(a: float, theta: float, b: float) -> float:
    return 1.0 / (1.0 + math.exp(-a * (theta - b)))


@dataclass
class Fit:
    items: list[str]
    groups: list[str]
    models: list[str]
    item_group: dict[str, str]
    theta: np.ndarray  # [M]
    delta: np.ndarray  # [M, G]
    a: np.ndarray      # [I]
    b: np.ndarray      # [I]
    extra: dict = field(default_factory=dict)

    def theta_mg(self) -> np.ndarray:
        return self.theta[:, None] + self.delta

    def to_json(self) -> dict:
        return {
            "groups": self.groups, "models": self.models,
            "theta": {m: {"chung": float(self.theta[j]),
                          **{g: float(self.theta[j] + self.delta[j, k]) for k, g in enumerate(self.groups)}}
                      for j, m in enumerate(self.models)},
            "items": {it: {"group": self.item_group[it], "a": float(self.a[i]), "b": float(self.b[i])}
                      for i, it in enumerate(self.items)},
            "prior": PRIOR,
        }

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> "Fit":
        """Dựng Fit (chỉ a, b của câu; θ nếu có) từ irt_params.json."""
        items = list(params["items"])
        groups = list(params["groups"])
        models = list(params.get("models", []))
        th = params.get("theta", {})
        theta = np.array([th[m]["chung"] for m in models], dtype=np.float64) if models and th else np.zeros(0)
        delta = (np.array([[th[m][g] - th[m]["chung"] for g in groups] for m in models], dtype=np.float64)
                 if models and th else np.zeros((0, len(groups))))
        return cls(items=items, groups=groups, models=models,
                   item_group={i: params["items"][i]["group"] for i in items},
                   theta=theta, delta=delta,
                   a=np.array([params["items"][i]["a"] for i in items], dtype=np.float64),
                   b=np.array([params["items"][i]["b"] for i in items], dtype=np.float64))


def _nll(z, k, n):
    return -(k * F.logsigmoid(z) + (n - k) * F.logsigmoid(-z)).sum()


def _lbfgs(params, closure_fn, max_iter=500):
    opt = torch.optim.LBFGS(params, lr=1, max_iter=max_iter, tolerance_grad=1e-7, tolerance_change=1e-10,
                            history_size=50, line_search_fn="strong_wolfe")

    def closure():
        opt.zero_grad()
        loss = closure_fn()
        loss.backward()
        return loss

    for _ in range(5):
        prev = closure_fn().item()
        opt.step(closure)
        if abs(prev - closure_fn().item()) < 1e-8:
            break
    return closure_fn().item()


def fit_irt(cells: Iterable[Cell], prior: dict = PRIOR, max_iter: int = 500) -> Fit:
    """MAP toàn bộ tham số (a riêng từng câu)."""
    cells = list(cells)
    items = sorted({c[0] for c in cells})
    groups = sorted({c[1] for c in cells})
    models = sorted({c[2] for c in cells})
    ii, gi, mi = ({x: k for k, x in enumerate(xs)} for xs in (items, groups, models))
    item_group = {c[0]: c[1] for c in cells}
    with torch.no_grad():
        d = dict(i=torch.tensor([ii[c[0]] for c in cells]), g=torch.tensor([gi[c[1]] for c in cells]),
                 m=torch.tensor([mi[c[2]] for c in cells]),
                 k=torch.tensor([float(c[3]) for c in cells], dtype=torch.float64),
                 n=torch.tensor([float(c[4]) for c in cells], dtype=torch.float64))
    I, G, M = len(items), len(groups), len(models)
    theta = torch.zeros(M, dtype=torch.float64, requires_grad=True)
    delta = torch.zeros(M, G, dtype=torch.float64, requires_grad=True)
    log_a = torch.zeros(I, dtype=torch.float64, requires_grad=True)
    b = torch.zeros(I, dtype=torch.float64, requires_grad=True)

    def loss_fn():
        a = torch.exp(log_a)
        th = theta[d["m"]] + delta[d["m"], d["g"]]
        z = a[d["i"]] * (th - b[d["i"]])
        lp = ((0.5 * (theta / prior["theta"]) ** 2).sum() + (0.5 * (delta / prior["delta"]) ** 2).sum()
              + (0.5 * (b / prior["b"]) ** 2).sum() + (0.5 * (log_a / prior["log_a"]) ** 2).sum())
        return _nll(z, d["k"], d["n"]) + lp

    obj = _lbfgs([theta, delta, b, log_a], loss_fn, max_iter)
    with torch.no_grad():
        return Fit(items, groups, models, item_group, theta.numpy().copy(), delta.numpy().copy(),
                   torch.exp(log_a).numpy().copy(), b.numpy().copy(), {"objective": obj})


def fit_new_model(fit: Fit, cells: Iterable[Cell], prior: dict = PRIOR) -> dict[str, Any]:
    """Cố định a, b của câu mốc; ước lượng θ_chung và δ[nhóm] cho MỘT model mới.

    cells: (item_id, group, model, k, n) của model mới; câu không có trong `fit` bị bỏ.
    Trả về θ từng nhóm, độ lệch chuẩn Laplace và số câu dùng.
    """
    pos = {it: k for k, it in enumerate(fit.items)}
    gi = {g: k for k, g in enumerate(fit.groups)}
    cs = [c for c in cells if c[0] in pos]
    if not cs:
        raise ValueError("không có câu nào trùng với tập câu đã hiệu chỉnh (a, b)")
    i = torch.tensor([pos[c[0]] for c in cs])
    g = torch.tensor([gi[fit.item_group[c[0]]] for c in cs])
    k = torch.tensor([float(c[3]) for c in cs], dtype=torch.float64)
    n = torch.tensor([float(c[4]) for c in cs], dtype=torch.float64)
    a = torch.tensor(fit.a, dtype=torch.float64)[i]
    b = torch.tensor(fit.b, dtype=torch.float64)[i]
    theta = torch.zeros(1, dtype=torch.float64, requires_grad=True)
    delta = torch.zeros(len(fit.groups), dtype=torch.float64, requires_grad=True)

    def loss_fn():
        z = a * (theta + delta[g] - b)
        return (_nll(z, k, n) + 0.5 * (theta / prior["theta"]) ** 2 + (0.5 * (delta / prior["delta"]) ** 2).sum()).sum()

    _lbfgs([theta, delta], loss_fn)
    flat = torch.cat([theta.detach(), delta.detach()])

    def f(v):
        z = a * (v[0] + v[1:][g] - b)
        return _nll(z, k, n) + 0.5 * (v[0] / prior["theta"]) ** 2 + (0.5 * (v[1:] / prior["delta"]) ** 2).sum()

    H = torch.autograd.functional.hessian(f, flat)
    cov = torch.linalg.inv(H)
    sd = {}
    for kk, gname in enumerate(fit.groups):
        v = cov[0, 0] + cov[kk + 1, kk + 1] + 2 * cov[0, kk + 1]
        sd[gname] = float(torch.sqrt(v))
    th = float(theta.detach())
    per_group_n = {gname: int((g == kk).sum()) for kk, gname in enumerate(fit.groups)}
    return {
        "theta_chung": th, "theta_chung_sd": float(torch.sqrt(cov[0, 0])),
        "theta": {gname: th + float(delta.detach()[kk]) for kk, gname in enumerate(fit.groups)},
        "theta_sd": sd, "n_items": len(cs), "n_items_by_group": per_group_n,
    }


def log_loss(y: np.ndarray, q: np.ndarray) -> float:
    q = np.clip(q, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(q) + (1 - y) * np.log(1 - q)))

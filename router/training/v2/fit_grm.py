"""Ước lượng IRT theo điểm 3 bậc (Graded Response Model - GRM, ngưỡng chung theo cách chấm) trên data/gateway/v1.

Thiết lập:
  - θ[m, g] = θ_chung[m] + δ[m, g] (12 model, 6 nhóm hành vi).
  - Đọc trực tiếp bậc điểm y ∈ {0, 1, 2} từ trường "bucket" của data/gateway/v1/cell_scores.jsonl:
      * llm_judge, ifeval: 0–4 → 0, 5–6 → 1, 7–10 → 2
      * code_tests, json_schema, tool_call: < 5 → 0, 5 đến < 10 → 1, đúng 10 → 2
      * mcq, exact_match, sql_exec: 0 → 0, 10 → 2
      (bậc 2 = "đạt").
  - Với cách chấm đa bậc t(i) ∈ {code_tests, ifeval, json_schema, llm_judge, tool_call}:
      P(bậc ≥ 1 | m, i) = σ(a_i · (θ[m, nhóm(i)] − b_i − d[t(i), 1])),  d[t, 1] < 0
      P(bậc ≥ 2 | m, i) = σ(a_i · (θ[m, nhóm(i)] − b_i))                (cố định d[t, 2] = 0, b_i giữ nghĩa "mức đạt"; bỏ hẳn d[t, 3]).
  - Với cách chấm nhị phân t(i) ∈ {mcq, exact_match, sql_exec} (chỉ có bậc 0 và 2):
      rút về 2PL một ngưỡng b_i: P(bậc = 2) = σ(a_i · (θ[m, nhóm(i)] − b_i)), P(bậc = 0) = 1 − P(bậc = 2).
  - Prior/regularization giữ nguyên:
      θ_chung ~ N(0, 1.0²), δ ~ N(0, 0.5²), log a ~ N(0, 0.5²), b ~ N(0, 2.0²), và d[t, 1] ~ N(0, 2.0²).
  - Dùng đúng a_mode đã chọn trong data/router/v1/irt_fit_analysis.json (item; không chia fold, không CV).
  - Điền câu dễ (chỉ trên train, trong bộ nhớ khi fit):
      câu train mà cả 5 model yếu đều có ô thật và đều ở bậc 2 → điền bậc 2 cho ô model mạnh còn thiếu; còn lại để trống.
  - Bootstrap mặc định B=0, seed=42 (có thể truyền --boot 100 khi cần tính SE sau).
  - Tuyệt đối KHÔNG chạm 305 câu test, KHÔNG gọi API, KHÔNG ghi đè data/router/v1/*, KHÔNG đụng *_4bac / v2_rewrite / eval_natural.

Đầu ra:
  - data/router/v2/irt_grm_params.json
  - reports/router/irt_diem/fit_grm.md
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "router" / "v1"))

import env_guard  # noqa: E402

env_guard.setup_env(num_threads=1)

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

env_guard.enforce_torch_single_thread()
torch.set_default_dtype(torch.float64)

V1_GATEWAY_DIR = ROOT / "data" / "gateway" / "v1"
V1_ROUTER_DIR = ROOT / "data" / "router" / "v1"
OUT_DIR = ROOT / "data" / "router" / "v2"
REPORT_PATH = ROOT / "reports" / "router" / "irt_diem" / "fit_grm.md"

WEAK_MODELS = [
    "qwen-flash",
    "gpt-5.6-luna",
    "gemini-3.1-flash-lite",
    "deepseek-v4-flash",
    "chat-claude-haiku-5-5",
]
STRONG_MODELS = [
    "chat-claude-sonnet-5-5",
    "chat-claude-opus-5-5",
    "chat-gpt-6.2-sol",
    "chat-gemini-4-neon",
    "chat-gemini-4-carbon",
    "chat-gemini-4-hydrogen",
    "chat-gpt-6.2-astra",
]
FIT_MODELS = sorted(WEAK_MODELS + STRONG_MODELS)
FIT_MODEL_SET = set(FIT_MODELS)
GROUPS = ["Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc"]

BINARY_GRADINGS = ("exact_match", "mcq", "sql_exec")
BINARY_GRADING_SET = set(BINARY_GRADINGS)
POLY_GRADINGS = ("code_tests", "ifeval", "json_schema", "llm_judge", "tool_call")
POLY_GRADING_SET = set(POLY_GRADINGS)
ALL_GRADINGS = tuple(sorted(BINARY_GRADING_SET | POLY_GRADING_SET))

SANGTAO_FOCUS_MODELS = [
    "chat-gemini-4-carbon",
    "chat-gemini-4-neon",
    "chat-gemini-4-hydrogen",
    "chat-claude-opus-5-5",
    "chat-claude-sonnet-5-5",
]
BIENDOI_FOCUS_ITEMS = [
    "biendoi_0197",
    "biendoi_0188",
    "biendoi_0172",
    "biendoi_0291",
]

PRIOR_GRM = dict(theta=1.0, delta=0.5, log_a=0.5, b=2.0, d=2.0)
D_MIN_GAP = 1e-5
U_ANCHOR_REG = 1e-4

# Kiểu ô GRM: (item_id, group, grading, model, bucket ∈ {0, 1, 2})
GrmCell = tuple[str, str, str, str, int]


def _log1mexp(x: torch.Tensor) -> torch.Tensor:
    """Tính log(1 - exp(-x)) chính xác cho mọi x > 0 (Mächler 2012), không tràn/hụt số."""
    ln2 = 0.6931471805599453
    return torch.where(
        x <= ln2,
        torch.log(-torch.expm1(-x)),
        torch.log1p(-torch.exp(-x)),
    )


@dataclass
class GrmFit:
    items: list[str]
    groups: list[str]
    models: list[str]
    poly_gradings: list[str]
    binary_gradings: list[str]
    item_group: dict[str, str]
    item_grading: dict[str, str]
    theta: np.ndarray          # [M]
    delta: np.ndarray          # [M, G]
    a: np.ndarray              # [I]
    b: np.ndarray              # [I]
    d_poly: np.ndarray         # [T_poly, 2] với cột (d1 < 0, d2 = 0)
    fix_a: bool = False
    a_mode: str = "item"
    prior: dict[str, float] = field(default_factory=lambda: dict(PRIOR_GRM))
    extra: dict[str, Any] = field(default_factory=dict)

    def theta_mg(self) -> np.ndarray:
        return self.theta[:, None] + self.delta

    def d_dict(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        p_idx = {g: k for k, g in enumerate(self.poly_gradings)}
        for g in ALL_GRADINGS:
            if g in p_idx:
                row = self.d_poly[p_idx[g]]
                out[g] = {
                    "1": float(row[0]),
                    "2": 0.0,
                    "reduced_to_2pl": False,
                }
            else:
                out[g] = {
                    "1": 0.0,
                    "2": 0.0,
                    "reduced_to_2pl": True,
                }
        return out

    def to_json(self) -> dict[str, Any]:
        return {
            "model_type": "grm_shared_grading_thresholds",
            "n_buckets": 3,
            "groups": self.groups,
            "models": self.models,
            "binary_gradings": self.binary_gradings,
            "polytomous_gradings": self.poly_gradings,
            "theta": {
                m: {
                    "chung": float(self.theta[j]),
                    **{g: float(self.theta[j] + self.delta[j, k]) for k, g in enumerate(self.groups)},
                }
                for j, m in enumerate(self.models)
            },
            "d": self.d_dict(),
            "items": {
                it: {
                    "group": self.item_group[it],
                    "grading": self.item_grading[it],
                    "a": float(self.a[i]),
                    "b": float(self.b[i]),
                    "log_a": float(math.log(max(float(self.a[i]), 1e-12))),
                }
                for i, it in enumerate(self.items)
            },
            "prior": self.prior,
            "fix_a": self.fix_a,
            "a_mode": self.a_mode,
            **({"a_by_subtype": self.extra["a_by_subtype"]} if "a_by_subtype" in self.extra else {}),
        }


def _lbfgs(params: list[torch.Tensor], closure_fn, max_iter: int = 500) -> float:
    opt = torch.optim.LBFGS(
        params,
        lr=1.0,
        max_iter=max_iter,
        tolerance_grad=1e-7,
        tolerance_change=1e-10,
        history_size=50,
        line_search_fn="strong_wolfe",
    )

    def closure():
        opt.zero_grad()
        loss = closure_fn()
        loss.backward()
        return loss

    for _ in range(5):
        prev = float(closure_fn().item())
        opt.step(closure)
        cur = float(closure_fn().item())
        if abs(prev - cur) < 1e-8:
            break
    return float(closure_fn().item())


def fit_grm(
    cells: list[GrmCell],
    a_mode: str = "item",
    item_subtype: dict[str, str] | None = None,
    prior: dict[str, float] = PRIOR_GRM,
    max_iter: int = 500,
) -> GrmFit:
    """Ước lượng MAP cho GRM 3 bậc đa chiều với ngưỡng d[t, 1] < 0 dùng chung theo eval.grading."""
    fix_a = a_mode == "fixed"
    items = sorted({c[0] for c in cells})
    groups = sorted({c[1] for c in cells})
    models = sorted({c[3] for c in cells})
    poly_gradings = list(POLY_GRADINGS)
    binary_gradings = list(BINARY_GRADINGS)

    ii = {x: k for k, x in enumerate(items)}
    gi = {x: k for k, x in enumerate(groups)}
    mi = {x: k for k, x in enumerate(models)}
    pi = {x: k for k, x in enumerate(poly_gradings)}

    item_group: dict[str, str] = {}
    item_grading: dict[str, str] = {}
    for c in cells:
        item_group[c[0]] = c[1]
        item_grading[c[0]] = c[2]

    I, G, M, T = len(items), len(groups), len(models), len(poly_gradings)

    bin_i, bin_g, bin_m, bin_sign = [], [], [], []
    p0_i, p0_g, p0_t, p0_m = [], [], [], []
    p1_i, p1_g, p1_t, p1_m = [], [], [], []
    p2_i, p2_g, p2_t, p2_m = [], [], [], []

    for it, grp, grd, mod, y in cells:
        i_idx = ii[it]
        g_idx = gi[grp]
        m_idx = mi[mod]
        if grd in BINARY_GRADING_SET:
            assert y in (0, 2), f"Cách chấm nhị phân {grd} có bậc lạ {y} tại ({it}, {mod})"
            bin_i.append(i_idx)
            bin_g.append(g_idx)
            bin_m.append(m_idx)
            bin_sign.append(1.0 if y == 2 else -1.0)
        else:
            t_idx = pi[grd]
            if y == 0:
                p0_i.append(i_idx); p0_g.append(g_idx); p0_t.append(t_idx); p0_m.append(m_idx)
            elif y == 1:
                p1_i.append(i_idx); p1_g.append(g_idx); p1_t.append(t_idx); p1_m.append(m_idx)
            elif y == 2:
                p2_i.append(i_idx); p2_g.append(g_idx); p2_t.append(t_idx); p2_m.append(m_idx)
            else:
                raise ValueError(f"Bậc không hợp lệ: {y}")

    t_long = lambda xs: torch.tensor(xs, dtype=torch.long)
    bi_i, bi_g, bi_m = t_long(bin_i), t_long(bin_g), t_long(bin_m)
    bi_s = torch.tensor(bin_sign, dtype=torch.float64)

    q0_i, q0_g, q0_t, q0_m = t_long(p0_i), t_long(p0_g), t_long(p0_t), t_long(p0_m)
    q1_i, q1_g, q1_t, q1_m = t_long(p1_i), t_long(p1_g), t_long(p1_t), t_long(p1_m)
    q2_i, q2_g, q2_t, q2_m = t_long(p2_i), t_long(p2_g), t_long(p2_t), t_long(p2_m)

    theta = torch.zeros(M, requires_grad=True)
    delta = torch.zeros(M, G, requires_grad=True)
    b = torch.zeros(I, requires_grad=True)

    if a_mode == "subtype":
        if item_subtype is None:
            raise ValueError('a_mode="subtype" cần item_subtype')
        subs = sorted({item_subtype[it] for it in items})
        si = {x: k for k, x in enumerate(subs)}
        a_idx = torch.tensor([si[item_subtype[it]] for it in items], dtype=torch.long)
        log_a = torch.zeros(len(subs), requires_grad=True)
    elif a_mode in ("item", "fixed"):
        subs, a_idx = None, None
        log_a = torch.zeros(I, requires_grad=not fix_a)
    else:
        raise ValueError(f"a_mode không hợp lệ: {a_mode}")

    u_init = math.log(math.exp(0.5) - 1.0)
    u1 = torch.full((T,), u_init, requires_grad=True)

    params = [theta, delta, b] + ([] if fix_a else [log_a]) + [u1]

    def a_items() -> torch.Tensor:
        if fix_a:
            return torch.ones(I)
        return torch.exp(log_a[a_idx]) if a_idx is not None else torch.exp(log_a)

    def gap1_fn() -> torch.Tensor:
        return F.softplus(u1) + D_MIN_GAP

    def loss_fn() -> torch.Tensor:
        a = a_items()
        th_mg = theta[:, None] + delta
        gap1 = gap1_fn()  # d[t, 1] = -gap1[t] < 0

        nll = torch.zeros((), dtype=torch.float64)
        if len(bi_i) > 0:
            zb = a[bi_i] * (th_mg[bi_m, bi_g] - b[bi_i])
            nll = nll - F.logsigmoid(bi_s * zb).sum()
        if len(q0_i) > 0:
            z1_0 = a[q0_i] * (th_mg[q0_m, q0_g] - b[q0_i] + gap1[q0_t])
            nll = nll - F.logsigmoid(-z1_0).sum()
        if len(q1_i) > 0:
            a1 = a[q1_i]
            g1 = gap1[q1_t]
            eta1 = th_mg[q1_m, q1_g] - b[q1_i]
            z1_1 = a1 * (eta1 + g1)
            z2_1 = a1 * eta1
            ll1 = F.logsigmoid(z1_1) + F.logsigmoid(-z2_1) + _log1mexp(a1 * g1)
            nll = nll - ll1.sum()
        if len(q2_i) > 0:
            z2_2 = a[q2_i] * (th_mg[q2_m, q2_g] - b[q2_i])
            nll = nll - F.logsigmoid(z2_2).sum()

        lp = (
            0.5 * (theta / prior["theta"]).pow(2).sum()
            + 0.5 * (delta / prior["delta"]).pow(2).sum()
            + 0.5 * (b / prior["b"]).pow(2).sum()
            + 0.5 * (gap1 / prior["d"]).pow(2).sum()
            + 0.5 * U_ANCHOR_REG * u1.pow(2).sum()
        )
        if not fix_a:
            lp = lp + 0.5 * (log_a / prior["log_a"]).pow(2).sum()
        return nll + lp

    obj = _lbfgs(params, loss_fn, max_iter=max_iter)
    with torch.no_grad():
        a_np = a_items().numpy().copy()
        g1_np = gap1_fn().numpy().copy()
        d_poly = np.stack([-g1_np, np.zeros_like(g1_np)], axis=1)
        assert np.all(d_poly[:, 0] < 0.0), "Vi phạm điều kiện d[t,1] < 0!"
        extra: dict[str, Any] = {
            "objective": float(obj),
            "n_a_params": 0 if fix_a else int(log_a.numel()),
            "n_d_params": int(T),
        }
        if subs is not None:
            extra["a_by_subtype"] = {x: float(math.exp(log_a[k].item())) for k, x in enumerate(subs)}
        return GrmFit(
            items=items,
            groups=groups,
            models=models,
            poly_gradings=poly_gradings,
            binary_gradings=binary_gradings,
            item_group=item_group,
            item_grading=item_grading,
            theta=theta.numpy().copy(),
            delta=delta.numpy().copy(),
            a=a_np,
            b=b.numpy().copy(),
            d_poly=d_poly,
            fix_a=fix_a,
            a_mode=a_mode,
            prior=dict(prior),
            extra=extra,
        )


def predict_grm_probs(fit: GrmFit, cells: list[GrmCell]) -> np.ndarray:
    """Dự đoán phân bố xác suất 3 bậc [N, 3] (p0, p1, p2) cho từng ô."""
    pos = {it: k for k, it in enumerate(fit.items)}
    mi = {m: k for k, m in enumerate(fit.models)}
    gi = {g: k for k, g in enumerate(fit.groups)}
    pi = {g: k for k, g in enumerate(fit.poly_gradings)}

    out = np.zeros((len(cells), 3), dtype=np.float64)
    for r, (it, grp, grd, mod, _) in enumerate(cells):
        a = float(fit.a[pos[it]]) if it in pos else 1.0
        b = float(fit.b[pos[it]]) if it in pos else 0.0
        th = float(fit.theta[mi[mod]] + fit.delta[mi[mod], gi[grp]]) if (mod in mi and grp in gi) else 0.0
        eta = th - b
        if grd in BINARY_GRADING_SET:
            z = a * eta
            p2 = 1.0 / (1.0 + math.exp(-max(min(z, 60.0), -60.0)))
            out[r, 0] = 1.0 - p2
            out[r, 2] = p2
        else:
            d1, _ = fit.d_poly[pi[grd]]
            z1 = max(min(a * (eta - float(d1)), 60.0), -60.0)
            z2 = max(min(a * eta, 60.0), -60.0)
            s1 = 1.0 / (1.0 + math.exp(-z1))
            s2 = 1.0 / (1.0 + math.exp(-z2))
            p0 = max(0.0, 1.0 - s1)
            p1 = max(0.0, s1 - s2)
            p2 = max(0.0, s2)
            s_tot = p0 + p1 + p2
            out[r, 0] = p0 / s_tot
            out[r, 1] = p1 / s_tot
            out[r, 2] = p2 / s_tot
    return out


def build_imputed_grm_from_observed_real(
    obs_real_cells: list[GrmCell],
    item_group: dict[str, str],
    item_grading: dict[str, str],
) -> list[GrmCell]:
    """Điền câu dễ bậc 2 CHỈ khi cả 5 model yếu đều có mặt trong obs_real_cells và đều đạt bậc 2."""
    obs_map = {(c[0], c[3]): c[4] for c in obs_real_cells}
    items = sorted({c[0] for c in obs_real_cells})
    imp: list[GrmCell] = []
    for it in items:
        if all(obs_map.get((it, wm)) == 2 for wm in WEAK_MODELS):
            grp = item_group[it]
            grd = item_grading[it]
            for sm in STRONG_MODELS:
                if (it, sm) not in obs_map:
                    imp.append((it, grp, grd, sm, 2))
    return imp


def load_v2_train_data() -> dict[str, Any]:
    """Đọc requests.jsonl, cell_scores.jsonl và matrix.jsonl CHỈ cho split='train' (3.560 câu)."""
    req_path = V1_GATEWAY_DIR / "requests.jsonl"
    score_path = V1_GATEWAY_DIR / "cell_scores.jsonl"
    mat_path = V1_GATEWAY_DIR / "matrix.jsonl"

    reqs = [json.loads(l) for l in req_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    req_by_id = {r["id"]: r for r in reqs}
    assert len(req_by_id) == len(reqs) == 3865, f"Kỳ vọng 3865 câu, gặp {len(reqs)}"

    train_reqs = [r for r in reqs if r["split"] == "train"]
    test_reqs = [r for r in reqs if r["split"] == "test"]
    assert len(train_reqs) == 3560 and len(test_reqs) == 305, "Sai kích thước train/test!"

    train_ids = sorted(r["id"] for r in train_reqs)
    train_id_set = set(train_ids)
    test_id_set = {r["id"] for r in test_reqs}
    assert not (train_id_set & test_id_set)

    item_group_train = {r["id"]: r["provenance"]["irt_operation"] for r in train_reqs}
    item_subtype_train = {r["id"]: r["provenance"]["irt_subtype"] for r in train_reqs}
    item_grading_train = {r["id"]: r["eval"]["grading"] for r in train_reqs}
    assert set(item_grading_train.values()) == set(ALL_GRADINGS)

    # Đọc cell_scores.jsonl: bỏ qua ngay mọi dòng không thuộc train_id_set (0 ô test nạp vào bộ nhớ).
    # Đọc bậc trực tiếp từ trường "bucket" và kiểm tra tính hợp lệ {0, 1, 2} / {0, 2}.
    score_map_train: dict[tuple[str, str], dict[str, Any]] = {}
    n_total_score_rows = 0
    n_test_score_rows_skipped = 0
    for line in score_path.open(encoding="utf-8"):
        if not line.strip():
            continue
        n_total_score_rows += 1
        c = json.loads(line)
        it = c["item_id"]
        if it not in train_id_set:
            assert it in test_id_set, f"item_id lạ trong cell_scores.jsonl: {it}"
            n_test_score_rows_skipped += 1
            continue
        mod = c["model"]
        assert mod in FIT_MODEL_SET, f"Model lạ: {mod}"
        key = (it, mod)
        assert key not in score_map_train, f"Trùng ô {key} trong cell_scores.jsonl"
        assert c["split"] == "train"
        assert c["grading"] == item_grading_train[it]
        raw_bkt = c["bucket"]
        assert isinstance(raw_bkt, int) and not isinstance(raw_bkt, bool) and raw_bkt in (0, 1, 2), (
            f"Bucket không thuộc {{0,1,2}} tại {key}: {raw_bkt!r}"
        )
        bkt = int(raw_bkt)
        if c["grading"] in BINARY_GRADING_SET:
            assert bkt in (0, 2), f"Cách chấm nhị phân {c['grading']} có bậc {bkt} (ngoài {{0,2}}) tại {key}"
        score_map_train[key] = c

    # Đọc matrix.jsonl CHỈ trên train để đối chiếu pass cũ với bậc 2 mới
    pass_map_train: dict[tuple[str, str], bool] = {}
    for line in mat_path.open(encoding="utf-8"):
        if not line.strip():
            continue
        c = json.loads(line)
        it = c["item_id"]
        if it not in train_id_set:
            continue
        key = (it, c["model"])
        assert key not in pass_map_train
        assert isinstance(c["pass"], bool)
        pass_map_train[key] = c["pass"]

    assert set(score_map_train.keys()) == set(pass_map_train.keys()), "Tập ô train giữa cell_scores và matrix không khớp!"

    real_grm_cells_train: list[GrmCell] = []
    bucket_by_model_train: dict[str, Counter] = defaultdict(Counter)
    bucket_by_grading_train: dict[str, Counter] = defaultdict(Counter)
    item_count_by_grading_train: Counter = Counter(item_grading_train.values())
    n_pass_match_b2_train = 0

    for it in train_ids:
        grp = item_group_train[it]
        grd = item_grading_train[it]
        for m in FIT_MODELS:
            sc = score_map_train.get((it, m))
            if sc is not None:
                bkt = int(sc["bucket"])
                real_grm_cells_train.append((it, grp, grd, m, bkt))
                bucket_by_model_train[m][bkt] += 1
                bucket_by_grading_train[grd][bkt] += 1
                if (bkt == 2) == pass_map_train[(it, m)]:
                    n_pass_match_b2_train += 1

    easy_b2_train_ids = [
        it for it in train_ids if all(score_map_train.get((it, wm), {}).get("bucket") == 2 for wm in WEAK_MODELS)
    ]
    easy_pass_old_train_ids = [
        it for it in train_ids if all(pass_map_train.get((it, wm)) is True for wm in WEAK_MODELS)
    ]

    easy_b2_strong_hist: Counter = Counter()
    for it in easy_b2_train_ids:
        for sm in STRONG_MODELS:
            sc = score_map_train.get((it, sm))
            if sc is not None:
                easy_b2_strong_hist[int(sc["bucket"])] += 1
    easy_b2_strong_n = sum(easy_b2_strong_hist.values())

    imputed_grm_cells_train = build_imputed_grm_from_observed_real(
        real_grm_cells_train, item_group_train, item_grading_train
    )
    imputed_by_model = Counter(c[3] for c in imputed_grm_cells_train)
    all_fit_grm_cells_train = sorted(real_grm_cells_train + imputed_grm_cells_train, key=lambda x: (x[0], x[3]))
    fit_keys = {(c[0], c[3]) for c in all_fit_grm_cells_train}
    missing_train_after_impute = [
        (it, m) for it in train_ids for m in FIT_MODELS if (it, m) not in fit_keys
    ]

    return {
        "n_total_requests": len(reqs),
        "n_total_score_rows": n_total_score_rows,
        "n_test_score_rows_skipped": n_test_score_rows_skipped,
        "train_ids": train_ids,
        "n_train_items": len(train_ids),
        "n_test_items": len(test_reqs),
        "item_group_train": item_group_train,
        "item_subtype_train": item_subtype_train,
        "item_grading_train": item_grading_train,
        "item_count_by_grading_train": dict(sorted(item_count_by_grading_train.items())),
        "score_map_train": score_map_train,
        "pass_map_train": pass_map_train,
        "n_pass_match_b2_train": n_pass_match_b2_train,
        "real_grm_cells_train": real_grm_cells_train,
        "imputed_grm_cells_train": imputed_grm_cells_train,
        "all_fit_grm_cells_train": all_fit_grm_cells_train,
        "imputed_by_model": dict(sorted(imputed_by_model.items())),
        "missing_train_after_impute_count": len(missing_train_after_impute),
        "easy_b2_train_ids": easy_b2_train_ids,
        "easy_pass_old_train_ids": easy_pass_old_train_ids,
        "easy_b2_hypothesis_check": {
            "n_real_strong7_on_easy_b2_train": int(easy_b2_strong_n),
            "bucket_counts": {str(k): int(easy_b2_strong_hist[k]) for k in range(3)},
            "bucket2_rate": float(easy_b2_strong_hist[2] / max(easy_b2_strong_n, 1)),
        },
        "bucket_by_model_train": {
            m: {str(k): int(bucket_by_model_train[m][k]) for k in range(3)} for m in FIT_MODELS
        },
        "bucket_by_grading_train": {
            g: {str(k): int(bucket_by_grading_train[g][k]) for k in range(3)} for g in ALL_GRADINGS
        },
    }


def run_bootstrap_grm(
    fit_cells: list[GrmCell],
    a_mode: str,
    item_subtype: dict[str, str],
    B: int = 100,
    seed: int = 42,
):
    rng = random.Random(seed)
    by_item: dict[str, list[GrmCell]] = defaultdict(list)
    for c in fit_cells:
        by_item[c[0]].append(c)
    ids = sorted(by_item.keys())
    draws = []
    for bi in range(B):
        sample: list[GrmCell] = []
        sample_sub: dict[str, str] = {}
        for r, it in enumerate(rng.choices(ids, k=len(ids))):
            new_id = f"{it}#{r}"
            if a_mode == "subtype":
                sample_sub[new_id] = item_subtype[it]
            sample.extend((new_id, c[1], c[2], c[3], c[4]) for c in by_item[it])
        f = fit_grm(
            sample,
            a_mode=a_mode,
            item_subtype=sample_sub if a_mode == "subtype" else None,
            max_iter=300,
        )
        draws.append((
            f.models,
            f.groups,
            f.theta_mg().copy(),
            f.theta.copy(),
            f.poly_gradings,
            f.d_poly.copy(),
        ))
        if (bi + 1) % 20 == 0:
            print(f"  [bootstrap] {bi + 1}/{B}", flush=True)
    return draws


def summarize_bootstrap_grm(fit: GrmFit, draws) -> dict[str, Any]:
    models, groups, poly_g = fit.models, fit.groups, fit.poly_gradings
    M, G, T = len(models), len(groups), len(poly_g)
    B = len(draws)
    arr = np.full((B, M, G), np.nan)
    arr_chung = np.full((B, M), np.nan)
    arr_d = np.full((B, T, 2), np.nan)

    for bi, (dm, dg, dth, dchung, dp, dd) in enumerate(draws):
        mi = {m: k for k, m in enumerate(dm)}
        gi = {g: k for k, g in enumerate(dg)}
        pi = {g: k for k, g in enumerate(dp)}
        for j, m in enumerate(models):
            if m in mi:
                arr_chung[bi, j] = dchung[mi[m]]
                for k, g in enumerate(groups):
                    if g in gi:
                        arr[bi, j, k] = dth[mi[m], gi[g]]
        for t_idx, tg in enumerate(poly_g):
            if tg in pi:
                arr_d[bi, t_idx, :] = dd[pi[tg], :]

    overall = np.nanmean(arr, axis=2)
    theta_se: dict[str, Any] = {}
    for j, m in enumerate(models):
        theta_se[m] = {
            "mean_6g_se": float(np.nanstd(overall[:, j], ddof=1)),
            "theta_chung_se": float(np.nanstd(arr_chung[:, j], ddof=1)),
            **{g: float(np.nanstd(arr[:, j, k], ddof=1)) for k, g in enumerate(groups)},
        }

    d_se: dict[str, Any] = {}
    for g in ALL_GRADINGS:
        if g in BINARY_GRADING_SET:
            d_se[g] = {"1": 0.0, "2": 0.0}
        else:
            t_idx = poly_g.index(g)
            d_se[g] = {
                "1": float(np.nanstd(arr_d[:, t_idx, 0], ddof=1)),
                "2": 0.0,
            }
    return {"bootstrap_se": theta_se, "d_bootstrap_se": d_se}


def compare_with_v1_and_4bac(grm_params: dict[str, Any], ds: dict[str, Any]) -> dict[str, Any]:
    """Đối chiếu θ, a_i, b_i của GRM 3 bậc mới với 2PL cũ (v1) và GRM 4 bậc cũ (chỉ đọc)."""
    v1_params = json.loads((V1_ROUTER_DIR / "irt_params.json").read_text(encoding="utf-8"))
    grm4_params = json.loads((OUT_DIR / "irt_grm_params_4bac.json").read_text(encoding="utf-8"))

    old_theta = v1_params["theta"]
    old_se = v1_params.get("bootstrap_se") or {}
    old_items = v1_params["items"]

    g4_theta = grm4_params["theta"]
    g4_items = grm4_params["items"]
    g4_d = grm4_params["d"]

    new_theta = grm_params["theta"]
    new_se = grm_params.get("bootstrap_se") or {}
    new_items = grm_params["items"]

    theta_comp: dict[str, Any] = {}
    old_flat, g4_flat, new_flat = [], [], []
    for m in FIT_MODELS:
        ot = old_theta[m]
        t4 = g4_theta[m]
        nt = new_theta[m]
        ose = old_se.get(m, {})
        nse = new_se.get(m, {})
        old_m6 = float(np.mean([ot[g] for g in GROUPS]))
        g4_m6 = float(np.mean([t4[g] for g in GROUPS]))
        new_m6 = float(np.mean([nt[g] for g in GROUPS]))
        for g in GROUPS:
            old_flat.append(float(ot[g]))
            g4_flat.append(float(t4[g]))
            new_flat.append(float(nt[g]))
        theta_comp[m] = {
            "chung": {
                "old": float(ot["chung"]),
                "old_se": ose.get("theta_chung_se"),
                "grm4": float(t4["chung"]),
                "new": float(nt["chung"]),
                "new_se": nse.get("theta_chung_se"),
                "diff_vs_2pl": float(nt["chung"] - ot["chung"]),
                "diff_vs_grm4": float(nt["chung"] - t4["chung"]),
            },
            "mean_6g": {
                "old": old_m6,
                "old_se": ose.get("mean_6g_se"),
                "grm4": g4_m6,
                "new": new_m6,
                "new_se": nse.get("mean_6g_se"),
                "diff_vs_2pl": float(new_m6 - old_m6),
                "diff_vs_grm4": float(new_m6 - g4_m6),
            },
            "groups": {
                g: {
                    "old": float(ot[g]),
                    "old_se": ose.get(g),
                    "grm4": float(t4[g]),
                    "new": float(nt[g]),
                    "new_se": nse.get(g),
                    "diff_vs_2pl": float(nt[g] - ot[g]),
                    "diff_vs_grm4": float(nt[g] - t4[g]),
                }
                for g in GROUPS
            },
        }

    sc_map = ds["score_map_train"]
    pm_map = ds["pass_map_train"]
    easy_b2_set = set(ds["easy_b2_train_ids"])
    easy_old_set = set(ds["easy_pass_old_train_ids"])

    item_diffs: list[dict[str, Any]] = []
    item_diff_by_id: dict[str, dict[str, Any]] = {}
    a_old_arr, a_g4_arr, a_new_arr = [], [], []
    b_old_arr, b_g4_arr, b_new_arr = [], [], []

    for it in ds["train_ids"]:
        oi = old_items[it]
        i4 = g4_items[it]
        ni = new_items[it]
        ao, bo = float(oi["a"]), float(oi["b"])
        a4, b4 = float(i4["a"]), float(i4["b"])
        an, bn = float(ni["a"]), float(ni["b"])
        lao, lan = math.log(max(ao, 1e-12)), math.log(max(an, 1e-12))

        a_old_arr.append(ao); a_g4_arr.append(a4); a_new_arr.append(an)
        b_old_arr.append(bo); b_g4_arr.append(b4); b_new_arr.append(bn)

        hist = [0, 0, 0]
        n_real_it = 0
        n_pass_old = 0
        n_pass_mismatch = 0
        for m in FIT_MODELS:
            sc = sc_map.get((it, m))
            if sc is not None:
                n_real_it += 1
                bk = int(sc["bucket"])
                hist[bk] += 1
                po = bool(pm_map[(it, m)])
                n_pass_old += int(po)
                if po != (bk == 2):
                    n_pass_mismatch += 1

        was_imp_old = (it in easy_old_set) and (n_real_it < 12)
        is_imp_new = (it in easy_b2_set) and (n_real_it < 12)
        reasons = []
        if n_pass_mismatch > 0:
            reasons.append(f"{n_pass_mismatch} ô lệch pass vs bậc=2")
        if was_imp_old != is_imp_new:
            if was_imp_old and not is_imp_new:
                reasons.append("bỏ điền 7 model mạnh")
            else:
                reasons.append("thêm điền 7 model mạnh")
        if hist[1] > 0:
            reasons.append(f"tách {hist[1]} ô trượt thành bậc 1 (gần đạt)")
        if not reasons:
            reasons.append("dịch nhẹ thang θ / ngưỡng d[t,1]")

        row = {
            "id": it,
            "group": ni["group"],
            "grading": ni["grading"],
            "n_real": n_real_it,
            "pass_old": n_pass_old,
            "buckets": hist,
            "imputed_old": was_imp_old,
            "imputed_new": is_imp_new,
            "n_pass_vs_b2_diff": n_pass_mismatch,
            "a_old": ao,
            "a_grm4": a4,
            "a_new": an,
            "da": an - ao,
            "abs_da": abs(an - ao),
            "d_log_a": lan - lao,
            "abs_d_log_a": abs(lan - lao),
            "b_old": bo,
            "b_grm4": b4,
            "b_new": bn,
            "db": bn - bo,
            "abs_db": abs(bn - bo),
            "reason": "; ".join(reasons),
        }
        item_diffs.append(row)
        item_diff_by_id[it] = row

    ao_np, a4_np, an_np = np.array(a_old_arr), np.array(a_g4_arr), np.array(a_new_arr)
    bo_np, b4_np, bn_np = np.array(b_old_arr), np.array(b_g4_arr), np.array(b_new_arr)
    sd_da = float(np.std(an_np - ao_np, ddof=1))
    sd_db = float(np.std(bn_np - bo_np, ddof=1))
    for row in item_diffs:
        row["max_z_change"] = max(row["abs_da"] / max(sd_da, 1e-9), row["abs_db"] / max(sd_db, 1e-9))

    return {
        "correlations": {
            "theta_chung_12_r": float(
                np.corrcoef(
                    [old_theta[m]["chung"] for m in FIT_MODELS],
                    [new_theta[m]["chung"] for m in FIT_MODELS],
                )[0, 1]
            ),
            "theta_72_cells_r": float(np.corrcoef(old_flat, new_flat)[0, 1]),
            "b_3560_r": float(np.corrcoef(bo_np, bn_np)[0, 1]),
            "a_3560_r": float(np.corrcoef(ao_np, an_np)[0, 1]),
            "log_a_3560_r": float(np.corrcoef(np.log(ao_np), np.log(an_np))[0, 1]),
        },
        "correlations_grm4_vs_2pl": {
            "theta_chung_12_r": float(
                np.corrcoef(
                    [old_theta[m]["chung"] for m in FIT_MODELS],
                    [g4_theta[m]["chung"] for m in FIT_MODELS],
                )[0, 1]
            ),
            "theta_72_cells_r": float(np.corrcoef(old_flat, g4_flat)[0, 1]),
            "b_3560_r": float(np.corrcoef(bo_np, b4_np)[0, 1]),
            "a_3560_r": float(np.corrcoef(ao_np, a4_np)[0, 1]),
            "log_a_3560_r": float(np.corrcoef(np.log(ao_np), np.log(a4_np))[0, 1]),
        },
        "grm4_d": g4_d,
        "item_diff_summary": {
            "a_old_mean": float(np.mean(ao_np)),
            "a_grm4_mean": float(np.mean(a4_np)),
            "a_new_mean": float(np.mean(an_np)),
            "b_old_mean": float(np.mean(bo_np)),
            "b_grm4_mean": float(np.mean(b4_np)),
            "b_new_mean": float(np.mean(bn_np)),
            "sd_da": sd_da,
            "sd_db": sd_db,
        },
        "theta_comparison": theta_comp,
        "biendoi_focus": [item_diff_by_id[it] for it in BIENDOI_FOCUS_ITEMS],
        "top20_combined_z": sorted(item_diffs, key=lambda r: r["max_z_change"], reverse=True)[:20],
        "top20_abs_db": sorted(item_diffs, key=lambda r: r["abs_db"], reverse=True)[:20],
        "top20_abs_da": sorted(item_diffs, key=lambda r: r["abs_da"], reverse=True)[:20],
    }


def write_markdown_report(
    ds: dict[str, Any],
    grm_params: dict[str, Any],
    comp: dict[str, Any],
) -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    has_new_se = grm_params.get("bootstrap_se") is not None
    d_se_map = grm_params.get("d_bootstrap_se") or {}
    hc = ds["easy_b2_hypothesis_check"]
    rp = grm_params["run_params"]
    corr = comp["correlations"]
    corr4 = comp["correlations_grm4_vs_2pl"]
    tc = comp["theta_comparison"]

    lines: list[str] = []
    lines.append("# Báo cáo Fit IRT theo điểm 3 bậc — Graded Response Model (`fit_grm`)")
    lines.append("")
    lines.append("## 1. Thiết lập chạy & Thời gian / Số lượng ô")
    lines.append("")
    lines.append(
        f"- **Tập dữ liệu**: `split='train'` (**{ds['n_train_items']}** câu) từ `data/gateway/v1/requests.jsonl` và "
        f"`data/gateway/v1/cell_scores.jsonl`. Tuyệt đối **không dùng 305 câu `test`** "
        f"(bỏ qua ngay toàn bộ {ds['n_test_score_rows_skipped']} ô `test` khi đọc)."
    )
    lines.append("- **Bậc điểm 3 mức (`bucket` ∈ `{0, 1, 2}` đọc trực tiếp từ `cell_scores.jsonl`)**:")
    lines.append("  - `llm_judge`, `ifeval`: `0–4 → 0`, `5–6 → 1`, `7–10 → 2` (bỏ mốc 9 phụ thuộc giám khảo).")
    lines.append("  - `code_tests`, `json_schema`, `tool_call`: `< 5 → 0`, `5 đến < 10 → 1`, `đúng 10 → 2`.")
    lines.append("  - `mcq`, `exact_match`, `sql_exec`: `0 → 0`, `10 → 2`.")
    lines.append(
        f"  - Bậc `2` = \"đạt\": trên tập `train`, `bucket == 2` khớp `pass` cũ ở "
        f"**{ds['n_pass_match_b2_train']} / {grm_params['n_real_cells']}** ô thật."
    )
    lines.append("- **Mô hình GRM 3 bậc (ngưỡng dùng chung theo `eval.grading`)**:")
    lines.append(
        "  - 5 cách chấm đa bậc (`code_tests`, `ifeval`, `json_schema`, `llm_judge`, `tool_call`): "
        "$P(\\text{bậc} \\ge 1 \\mid m, i) = \\sigma\\!\\left(a_i(\\theta_{m, g(i)} - b_i - d_{t(i), 1})\\right)$ với $d_{t, 1} < 0$; "
        "$P(\\text{bậc} \\ge 2 \\mid m, i) = \\sigma\\!\\left(a_i(\\theta_{m, g(i)} - b_i)\\right)$ "
        "(cố định $d_{t, 2} = 0$ để $b_i$ giữ nguyên ý nghĩa \"mức đạt\"; bỏ hẳn $d_{t, 3}$)."
    )
    lines.append(
        "  - 3 cách chấm nhị phân (`mcq`, `exact_match`, `sql_exec`): rút về **2PL** một ngưỡng $b_i$ "
        "($P(\\text{bậc}=2) = \\sigma(a_i(\\theta_{m, g(i)} - b_i))$, $P(\\text{bậc}=0) = 1 - P(\\text{bậc}=2)$)."
    )
    lines.append(
        "  - Cấu trúc năng lực và prior giữ nguyên: $\\theta_{m, g} = \\theta_{\\text{chung}}[m] + \\delta[m, g]$; "
        "$\\theta_{\\text{chung}} \\sim \\mathcal{N}(0, 1)$, $\\delta \\sim \\mathcal{N}(0, 0.5^2)$, "
        "$\\log a \\sim \\mathcal{N}(0, 0.5^2)$, $b \\sim \\mathcal{N}(0, 2^2)$, $d_{t, 1} \\sim \\mathcal{N}(0, 2^2)$."
    )
    lines.append(f"- **`a_mode`**: `{grm_params['a_mode']}` (kế thừa từ `data/router/v1/irt_fit_analysis.json`, không chia fold, không CV).")
    lines.append(
        f"- **Điền câu dễ bậc 2** (chỉ trên `train`, trong bộ nhớ khi fit): **{len(ds['easy_b2_train_ids'])} / {ds['n_train_items']}** "
        f"câu train có cả 5 model yếu đều có ô thật và đều đạt **bậc 2** (2PL cũ theo `pass=True`: {len(ds['easy_pass_old_train_ids'])} câu). "
        f"Kiểm chứng trên {hc['n_real_strong7_on_easy_b2_train']} ô thật của 7 model mạnh tại nhóm câu dễ bậc 2: "
        f"**{hc['bucket_counts']['2']}/{hc['n_real_strong7_on_easy_b2_train']} ({hc['bucket2_rate']*100:.2f}%) đạt bậc 2**."
    )
    lines.append(
        f"- **Số lượng ô & Thời gian chạy**: tổng **{grm_params['n_cells']}** ô đưa vào fit = "
        f"**{grm_params['n_real_cells']}** ô thật + **{grm_params['n_imputed_cells']}** ô điền "
        f"(còn trống **{grm_params['n_missing_cells']}** ô / {ds['n_train_items']*12}). "
        f"Hàm mục tiêu MAP = `{rp['objective']:.2f}`, thời gian fit L-BFGS = `{rp['fit_elapsed_s']:.2f}s`, "
        f"**tổng thời gian chạy = `{rp['elapsed_s']:.2f}s`**, `seed = {rp['seed']}`, `B = {rp['n_boot']}`."
    )
    lines.append("")

    # Mục 2: Tương quan Pearson với 2PL cũ
    lines.append("## 2. Hệ số tương quan Pearson với 2PL cũ (`data/router/v1/irt_params.json`)")
    lines.append("")
    lines.append("| Tham số | GRM 3 bậc mới vs 2PL cũ | GRM 4 bậc cũ vs 2PL cũ | Ghi chú |")
    lines.append("|---|---:|---:|---|")
    lines.append(f"| $\\theta_{{\\text{{chung}}}}$ (12 model) | **`{corr['theta_chung_12_r']:.4f}`** | `{corr4['theta_chung_12_r']:.4f}` | Năng lực nền của model |")
    lines.append(f"| $\\theta_{{m, g}}$ (72 ô model × nhóm) | **`{corr['theta_72_cells_r']:.4f}`** | `{corr4['theta_72_cells_r']:.4f}` | Năng lực theo 6 nhóm hành vi |")
    lines.append(f"| $b_i$ (3.560 câu train) | **`{corr['b_3560_r']:.4f}`** | `{corr4['b_3560_r']:.4f}` | Độ khó \"mức đạt\" (bậc 2) |")
    lines.append(f"| $a_i$ (3.560 câu train) | **`{corr['a_3560_r']:.4f}`** | `{corr4['a_3560_r']:.4f}` | Độ phân biệt câu hỏi |")
    lines.append(f"| $\\log a_i$ (3.560 câu train) | **`{corr['log_a_3560_r']:.4f}`** | `{corr4['log_a_3560_r']:.4f}` | Log độ phân biệt |")
    lines.append("")

    # Mục 3: Bảng θ_chung 12 model và θ Sáng tạo 5 model
    lines.append("## 3. Đối chiếu $\\theta$ giữa 2PL cũ, GRM 4 bậc và GRM 3 bậc mới")
    lines.append("")
    if not has_new_se:
        lines.append("- *Ghi chú SE*: lần chạy này đặt `B = 0` nên cột GRM ghi ước lượng điểm; cột 2PL cũ giữ kèm `± SE` (`B = 100`) từ `data/router/v1/irt_params.json`.")
        lines.append("")

    models_sorted = sorted(FIT_MODELS, key=lambda m: tc[m]["chung"]["new"])

    def _fmt_val_se(val: float, se: float | None, bold: bool = False) -> str:
        v_s = f"**{val:.2f}**" if bold else f"{val:.2f}"
        return f"{v_s} ± {se:.2f}" if se is not None else v_s

    lines.append("### 3.1. Bảng $\\theta_{\\text{chung}}$ của 12 model")
    lines.append("")
    lines.append("| Model | 2PL cũ (`irt_params.json`) | GRM 4 bậc (`irt_grm_params_4bac.json`) | GRM 3 bậc mới | $\\Delta$ (3 bậc − 2PL) | $\\Delta$ (3 bậc − 4 bậc) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for m in models_sorted:
        c_ch = tc[m]["chung"]
        lines.append(
            f"| `{m}` | {_fmt_val_se(c_ch['old'], c_ch['old_se'])} | "
            f"{c_ch['grm4']:.2f} | {_fmt_val_se(c_ch['new'], c_ch['new_se'], bold=True)} | "
            f"`{c_ch['diff_vs_2pl']:+.2f}` | `{c_ch['diff_vs_grm4']:+.2f}` |"
        )
    lines.append("")

    lines.append("### 3.2. Bảng $\\theta$ nhóm **Sáng tạo** của họ Gemini 4 và Claude 5.5")
    lines.append("")
    lines.append("| Model | 2PL cũ (`irt_params.json`) | GRM 4 bậc (`irt_grm_params_4bac.json`) | GRM 3 bậc mới | $\\Delta$ (3 bậc − 2PL) | $\\Delta$ (3 bậc − 4 bậc) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for m in SANGTAO_FOCUS_MODELS:
        cg = tc[m]["groups"]["Sáng tạo"]
        lines.append(
            f"| `{m}` | {_fmt_val_se(cg['old'], cg['old_se'])} | "
            f"{cg['grm4']:.2f} | {_fmt_val_se(cg['new'], cg['new_se'], bold=True)} | "
            f"`{cg['diff_vs_2pl']:+.2f}` | `{cg['diff_vs_grm4']:+.2f}` |"
        )
    lines.append("")

    lines.append("### 3.3. $\\theta$ 6 nhóm hành vi của toàn bộ 12 model (GRM 3 bậc mới vs 2PL cũ)")
    lines.append("")
    lines.append("| Model | Bản fit | Biến đổi | Hành động | Kiến thức | Suy luận | Sáng tạo | Đọc |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for m in models_sorted:
        cg = tc[m]["groups"]
        row_new = [_fmt_val_se(cg[g]["new"], cg[g]["new_se"], bold=True) for g in GROUPS]
        row_old = [_fmt_val_se(cg[g]["old"], cg[g]["old_se"], bold=False) for g in GROUPS]
        lines.append(f"| `{m}` | **GRM 3 bậc** | " + " | ".join(row_new) + " |")
        lines.append(f"| `{m}` | *2PL cũ* | " + " | ".join(row_old) + " |")
    lines.append("")

    # Mục 4: Ngưỡng d[t, 1] theo từng cách chấm
    lines.append("## 4. Ngưỡng $d[t, 1]$ theo từng cách chấm (`eval.grading`)")
    lines.append("")
    lines.append("| Cách chấm (`grading`) | Chế độ | Số câu train | Bậc 0 (ô thật) | Bậc 1 (ô thật) | Bậc 2 (ô thật) | $d[t, 1]$ (`bậc ≥ 1`) | $d[t, 2]$ (`bậc ≥ 2`) | $d[t, 1]$ bản 4 bậc cũ |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    bg_tr = ds["bucket_by_grading_train"]
    ic_tr = ds["item_count_by_grading_train"]
    d_map = grm_params["d"]
    g4_d = comp["grm4_d"]
    for g in list(POLY_GRADINGS) + list(BINARY_GRADINGS):
        cnts = bg_tr[g]
        dd = d_map[g]
        n_it = ic_tr[g]
        if dd["reduced_to_2pl"]:
            lines.append(
                f"| `{g}` | Rút về 2PL (`bậc = 2`) | {n_it} | {cnts['0']} | {cnts['1']} | {cnts['2']} | "
                f"— (`0.0000`) | `0.0000` | — (`0.0000`) |"
            )
        else:
            d1_v = float(dd["1"])
            d1_old4 = float(g4_d[g]["1"])
            if g in d_se_map and d_se_map[g] is not None:
                d1_s = f"**`{d1_v:+.4f} ± {d_se_map[g]['1']:.4f}`**"
            else:
                d1_s = f"**`{d1_v:+.4f}`**"
            lines.append(
                f"| `{g}` | GRM 3 bậc | {n_it} | {cnts['0']} | {cnts['1']} | {cnts['2']} | "
                f"{d1_s} | `0.0000` | `{d1_old4:+.4f}` |"
            )
    lines.append("")

    # Mục 5: Kiểm tra 4 câu json_schema từng bị tụt b ở bản 4 bậc + Top 20 câu biến động
    lines.append("## 5. Kiểm tra $b_i$ các câu `json_schema` và Top 20 câu biến động so với 2PL cũ")
    lines.append("")
    lines.append("### 5.1. Độ khó $b_i$ của `biendoi_0197`, `biendoi_0188`, `biendoi_0172`, `biendoi_0291`")
    lines.append("")
    lines.append("| `item_id` | `grading` | Ô thật `[b0,b1,b2]` | `pass` cũ | $b$ 2PL cũ | $b$ GRM 4 bậc | $b$ GRM 3 bậc mới | $\\Delta b$ (3 bậc − 2PL) |")
    lines.append("|---|---|---|---:|---:|---:|---:|---:|")
    for r in comp["biendoi_focus"]:
        b_str = f"[{r['buckets'][0]},{r['buckets'][1]},{r['buckets'][2]}]"
        lines.append(
            f"| `{r['id']}` | `{r['grading']}` | {r['n_real']} `{b_str}` | {r['pass_old']}/{r['n_real']} | "
            f"`{r['b_old']:+.3f}` | `{r['b_grm4']:+.3f}` | **`{r['b_new']:+.3f}`** | `{r['db']:+.3f}` |"
        )
    lines.append("")

    idsum = comp["item_diff_summary"]
    lines.append(
        f"- Trung bình trên 3.560 câu train: $a$ đổi từ `{idsum['a_old_mean']:.4f}` (2PL) sang `{idsum['a_new_mean']:.4f}` "
        f"($\\text{{SD}}(\\Delta a) = {idsum['sd_da']:.4f}$); "
        f"$b$ đổi từ `{idsum['b_old_mean']:+.4f}` (2PL) sang `{idsum['b_new_mean']:+.4f}` "
        f"($\\text{{SD}}(\\Delta b) = {idsum['sd_db']:.4f}$)."
    )
    lines.append("")

    lines.append("### 5.2. Top 20 câu biến động mạnh nhất (chuẩn hóa theo $\\max(|\\Delta a|/\\text{SD}_{\\Delta a}, |\\Delta b|/\\text{SD}_{\\Delta b})$)")
    lines.append("")
    lines.append("| # | `item_id` | Nhóm | `grading` | Ô thật `[b0,b1,b2]` | `pass` cũ | $a_{\\text{2PL}} \\to a_{\\text{3bậc}}$ ($\\Delta a$) | $b_{\\text{2PL}} \\to b_{\\text{3bậc}}$ ($\\Delta b$) | Nguyên nhân |")
    lines.append("|---:|---|---|---|---|---:|---:|---:|---|")
    for rank, r in enumerate(comp["top20_combined_z"], 1):
        b_str = f"[{r['buckets'][0]},{r['buckets'][1]},{r['buckets'][2]}]"
        lines.append(
            f"| {rank} | `{r['id']}` | {r['group']} | `{r['grading']}` | {r['n_real']} `{b_str}` | {r['pass_old']}/{r['n_real']} | "
            f"`{r['a_old']:.3f} → {r['a_new']:.3f}` (`{r['da']:+.3f}`) | "
            f"`{r['b_old']:+.3f} → {r['b_new']:+.3f}` (`{r['db']:+.3f}`) | {r['reason']} |"
        )
    lines.append("")

    lines.append("### 5.3. Top 20 câu có $|\\Delta b_i|$ lớn nhất so với 2PL cũ")
    lines.append("")
    lines.append("| # | `item_id` | Nhóm | `grading` | Ô thật `[b0,b1,b2]` | `pass` cũ | $b_{\\text{2PL}} \\to b_{\\text{3bậc}}$ ($\\Delta b$) | $a_{\\text{2PL}} \\to a_{\\text{3bậc}}$ ($\\Delta a$) | Nguyên nhân |")
    lines.append("|---:|---|---|---|---|---:|---:|---:|---|")
    for rank, r in enumerate(comp["top20_abs_db"], 1):
        b_str = f"[{r['buckets'][0]},{r['buckets'][1]},{r['buckets'][2]}]"
        lines.append(
            f"| {rank} | `{r['id']}` | {r['group']} | `{r['grading']}` | {r['n_real']} `{b_str}` | {r['pass_old']}/{r['n_real']} | "
            f"`{r['b_old']:+.3f} → {r['b_new']:+.3f}` (`{r['db']:+.3f}`) | "
            f"`{r['a_old']:.3f} → {r['a_new']:.3f}` (`{r['da']:+.3f}`) | {r['reason']} |"
        )
    lines.append("")

    lines.append("### 5.4. Top 20 câu có $|\\Delta a_i|$ lớn nhất so với 2PL cũ")
    lines.append("")
    lines.append("| # | `item_id` | Nhóm | `grading` | Ô thật `[b0,b1,b2]` | `pass` cũ | $a_{\\text{2PL}} \\to a_{\\text{3bậc}}$ ($\\Delta a$) | $b_{\\text{2PL}} \\to b_{\\text{3bậc}}$ ($\\Delta b$) | Nguyên nhân |")
    lines.append("|---:|---|---|---|---|---:|---:|---:|---|")
    for rank, r in enumerate(comp["top20_abs_da"], 1):
        b_str = f"[{r['buckets'][0]},{r['buckets'][1]},{r['buckets'][2]}]"
        lines.append(
            f"| {rank} | `{r['id']}` | {r['group']} | `{r['grading']}` | {r['n_real']} `{b_str}` | {r['pass_old']}/{r['n_real']} | "
            f"`{r['a_old']:.3f} → {r['a_new']:.3f}` (`{r['da']:+.3f}`) | "
            f"`{r['b_old']:+.3f} → {r['b_new']:+.3f}` (`{r['db']:+.3f}`) | {r['reason']} |"
        )
    lines.append("")

    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--boot", type=int, default=0, help="Số lần bootstrap SE theo câu (mặc định 0)")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)

    t_start = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Đọc đúng a_mode đã chọn trong data/router/v1/irt_fit_analysis.json
    v1_ana_path = V1_ROUTER_DIR / "irt_fit_analysis.json"
    v1_ana = json.loads(v1_ana_path.read_text(encoding="utf-8"))
    best_mode = str(v1_ana["meta"]["best_mode"])
    assert best_mode in ("item", "subtype", "fixed"), f"a_mode lạ từ v1: {best_mode}"

    print("=== BƯỚC 1: Chuẩn bị ô điểm train (3 bậc 0–2) từ data/gateway/v1/cell_scores.jsonl ===", flush=True)
    ds = load_v2_train_data()
    n_real = len(ds["real_grm_cells_train"])
    n_imp = len(ds["imputed_grm_cells_train"])
    n_tot = len(ds["all_fit_grm_cells_train"])
    hc = ds["easy_b2_hypothesis_check"]
    print(f"  Tổng câu v1: {ds['n_total_requests']} (train={ds['n_train_items']}, test={ds['n_test_items']} không chạm)", flush=True)
    print(f"  Ô cell_scores: tổng={ds['n_total_score_rows']} | train={n_real} | test bỏ qua={ds['n_test_score_rows_skipped']}", flush=True)
    print(f"  Khớp (bucket == 2) vs pass cũ trên train: {ds['n_pass_match_b2_train']} / {n_real}", flush=True)
    print(f"  Câu dễ bậc 2 trên train (cả 5 model yếu đều bậc 2): {len(ds['easy_b2_train_ids'])} / {ds['n_train_items']} "
          f"(2PL cũ theo pass: {len(ds['easy_pass_old_train_ids'])})", flush=True)
    print(f"  Kiểm chứng câu dễ bậc 2 trên ô thật của 7 model mạnh: "
          f"{hc['bucket_counts']['2']}/{hc['n_real_strong7_on_easy_b2_train']} bậc 2 ({hc['bucket2_rate']*100:.2f}%)", flush=True)
    print(f"  Ô fit 12 model trên train: {n_tot} = {n_real} ô thật + {n_imp} ô điền "
          f"(để trống {ds['missing_train_after_impute_count']} ô trên {ds['n_train_items']*12})", flush=True)

    print(f"\n=== BƯỚC 2: Fit chính GRM 3 bậc 12 model trên toàn bộ câu train (a_mode={best_mode!r} từ v1) ===", flush=True)
    t0 = time.time()
    fit = fit_grm(
        ds["all_fit_grm_cells_train"],
        a_mode=best_mode,
        item_subtype=ds["item_subtype_train"] if best_mode == "subtype" else None,
    )
    fit_elapsed = time.time() - t0
    assert fit.groups == GROUPS, f"Thứ tự nhóm khác chuẩn: {fit.groups}"
    assert fit.models == FIT_MODELS, f"Thứ tự model khác chuẩn: {fit.models}"
    print(f"  Fit chính xong trong {fit_elapsed:.2f}s | objective={fit.extra['objective']:.2f} | "
          f"n_a={fit.extra['n_a_params']} | n_d={fit.extra['n_d_params']}", flush=True)
    for g in POLY_GRADINGS:
        dd = fit.d_dict()[g]
        print(f"    d[{g:12s}]: d1={dd['1']:+.4f}, d2=0.0000", flush=True)

    boot_se_theta = None
    boot_se_d = None
    if args.boot > 0:
        print(f"\n=== BƯỚC 3: Bootstrap SE B={args.boot} theo câu trên train (seed={args.seed}) ===", flush=True)
        tb = time.time()
        draws = run_bootstrap_grm(
            ds["all_fit_grm_cells_train"],
            a_mode=best_mode,
            item_subtype=ds["item_subtype_train"],
            B=args.boot,
            seed=args.seed,
        )
        bs = summarize_bootstrap_grm(fit, draws)
        boot_se_theta = bs["bootstrap_se"]
        boot_se_d = bs["d_bootstrap_se"]
        print(f"  Bootstrap xong trong {time.time()-tb:.1f}s", flush=True)
    else:
        print("\n=== BƯỚC 3: Bootstrap B=0 (bootstrap_se = null) ===", flush=True)

    elapsed_total = round(time.time() - t_start, 2)
    params = fit.to_json()
    params["dataset"] = "data/gateway/v1"
    params["score_source_file"] = "data/gateway/v1/cell_scores.jsonl"
    params["splits_used"] = ["train"]
    params["n_items"] = len(fit.items)
    params["n_cells"] = n_tot
    params["n_real_cells"] = n_real
    params["n_imputed_cells"] = n_imp
    params["n_missing_cells"] = ds["missing_train_after_impute_count"]
    params["seed"] = args.seed
    params["a_mode_source"] = f"Inherited best_mode={best_mode!r} from data/router/v1/irt_fit_analysis.json"
    params["bootstrap_se"] = boot_se_theta
    params["d_bootstrap_se"] = boot_se_d
    params["run_params"] = {
        "seed": args.seed,
        "n_boot": args.boot,
        "a_mode": best_mode,
        "a_mode_source": "data/router/v1/irt_fit_analysis.json",
        "fix_a": fit.fix_a,
        "torch_threads": int(torch.get_num_threads()),
        "n_buckets": 3,
        "bucket_mapping": (
            "from cell_scores.jsonl['bucket']: "
            "llm_judge/ifeval 0-4->0, 5-6->1, 7-10->2; "
            "code_tests/json_schema/tool_call <5->0, 5..<10->1, 10->2; "
            "mcq/exact_match/sql_exec 0->0, 10->2"
        ),
        "imputation_rule": "strong_missing->2 iff all_5_weak_real==2 on train",
        "d_fixed_anchor": "d[t,2] = 0.0; d[t,1] < 0; no d[t,3]; mcq/exact_match/sql_exec reduced to 2PL (pass at bucket==2)",
        "objective": fit.extra["objective"],
        "fit_elapsed_s": round(fit_elapsed, 2),
        "elapsed_s": elapsed_total,
    }

    params_path = OUT_DIR / "irt_grm_params.json"
    params_path.write_text(json.dumps(params, ensure_ascii=False, indent=1), encoding="utf-8")

    comp = compare_with_v1_and_4bac(params, ds)
    write_markdown_report(ds=ds, grm_params=params, comp=comp)

    print(f"\nĐã lưu:\n  - {params_path}\n  - {REPORT_PATH}\n(Tổng thời gian: {time.time()-t_start:.2f}s)", flush=True)


if __name__ == "__main__":
    main()

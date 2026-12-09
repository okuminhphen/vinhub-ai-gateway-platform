"""Kiểm tra đơn vị phần lõi không cần encoder: quy tắc chọn, sổ model, đặc trưng, IRT fit model mới."""
from __future__ import annotations

import json
import math

import numpy as np
import pytest

from irt_router import paths
from irt_router.core.calibration import apply_calibrator
from irt_router.core.irt import PRIOR, Fit, fit_irt, fit_new_model, prob_correct
from irt_router.core.selection import fallback_chain, select_cheapest_above_tau
from irt_router.features.request import C4_COLS, V1_31_COLS, extract_all_features_from_parsed, parse_request_parts
from irt_router.registry.models import RegistryError, build_state, read_registry, upsert_model, validate_registry

ORDER = ["re", "vua", "dat"]


def test_select_cheapest_above_tau():
    P = {"re": 0.6, "vua": 0.9, "dat": 0.99}
    assert select_cheapest_above_tau(ORDER, P, 0.5) == ("re", False)
    assert select_cheapest_above_tau(ORDER, P, 0.85) == ("vua", False)
    assert select_cheapest_above_tau(ORDER, P, 0.995) == ("dat", True)  # không ai đạt → P cao nhất
    assert fallback_chain(ORDER, P, 0.85, "vua") == ["dat", "re"]


def test_select_tie_prefers_cheaper():
    P = {"re": 0.7, "vua": 0.7, "dat": 0.7}
    assert select_cheapest_above_tau(ORDER, P, 0.9) == ("re", True)


def test_calibrator_isotonic_monotone():
    cal = {"method": "isotonic", "x_thresholds": [0.0, 0.5, 1.0], "y_thresholds": [0.1, 0.5, 0.9]}
    out = apply_calibrator(np.array([0.0, 0.25, 0.5, 1.0]), cal)
    assert np.all(np.diff(out) >= 0)
    assert abs(out[1] - 0.3) < 1e-9


def test_registry_real_file_valid_and_ordered():
    reg = read_registry(paths.REGISTRY_PATH)
    st = build_state(reg, reg["groups"])
    assert len(st["order_cheap"]) == 12
    costs = [st["cost"][m] for m in st["order_cheap"]]
    assert costs == sorted(costs)
    assert st["order_cheap"][0] == "chat-claude-haiku-5-5"
    assert st["order_cheap"][-1] == "chat-gpt-6.2-astra"


def test_registry_theta_matches_predictor_config():
    reg = read_registry(paths.REGISTRY_PATH)
    cfg = json.loads((paths.PREDICTOR_DIR / "config.json").read_text(encoding="utf-8"))
    for m in reg["models"]:
        for g, v in cfg["theta"][m["name"]].items():
            assert m["theta"][g] == v  # trùng từng bit


def test_registry_rejects_bad_entries():
    reg = read_registry(paths.REGISTRY_PATH)
    bad = upsert_model(reg, {"name": "x", "theta": {"chung": float("nan")}, "cost_per_request_usd": -1,
                             "enabled": True, "source": "added"})
    with pytest.raises(RegistryError):
        validate_registry(bad, reg["groups"])
    dup = upsert_model(reg, dict(reg["models"][0], name="khac", api_model=reg["models"][0]["api_model"]))
    with pytest.raises(RegistryError, match="trùng"):
        validate_registry(dup, reg["groups"])


def test_features_columns_and_c4():
    req = {"messages": [{"role": "user", "content": "Tính 2 + 2 bằng bao nhiêu? Trả lời ngắn."}],
           "metadata": {"domain": "y_te", "use_case": "calculation"}}
    parsed = parse_request_parts(req)
    f = extract_all_features_from_parsed(parsed, n_tokens_full=20, n_tokens_q=15)
    for c in V1_31_COLS + C4_COLS:
        assert c in f
    assert f["c4_dom_y_te"] == 1.0 and f["c4_uc_calculation"] == 1.0
    assert f["lang_vi_detect"] == 1.0
    assert f["n_question_marks"] == 1


def test_parse_request_simple_and_openai_equivalent():
    a = parse_request_parts({"question": "Xin chào", "tools": None})
    b = parse_request_parts({"messages": [{"role": "user", "content": "Xin chào"}]})
    assert a["full_question"] == b["full_question"] == "Xin chào"
    c = parse_request_parts({"messages": [{"role": "system", "content": "Bạn là trợ lý."},
                                          {"role": "user", "content": "A"}, {"role": "assistant", "content": "B"},
                                          {"role": "user", "content": "C"}]})
    assert c["last_user"] == "C" and "assistant: B" in c["prior_text"] and c["system_text"] == "Bạn là trợ lý."


def test_prob_correct():
    assert abs(prob_correct(1.0, 0.0, 0.0) - 0.5) < 1e-12
    assert prob_correct(2.0, 3.0, 0.0) > 0.99


def _simulate(seed=0, n_items=240, n_models=4):
    rng = np.random.default_rng(seed)
    groups = ["G1", "G2", "G3"]
    theta_true = rng.normal(0, 1, (n_models, len(groups)))
    cells = []
    items = {}
    for i in range(n_items):
        g = groups[i % 3]
        a, b = float(np.exp(rng.normal(0, 0.3))), float(rng.normal(0, 1.5))
        items[f"i{i}"] = (g, a, b)
        for m in range(n_models):
            p = 1 / (1 + math.exp(-a * (theta_true[m, groups.index(g)] - b)))
            cells.append((f"i{i}", g, f"m{m}", int(rng.random() < p), 1))
    return groups, theta_true, items, cells


def test_fit_irt_recovers_ordering():
    groups, theta_true, items, cells = _simulate()
    fit = fit_irt(cells)
    est = fit.theta_mg()
    # thứ hạng model theo θ_chung ước lượng khớp thứ hạng thật (trung bình các nhóm)
    assert list(np.argsort(fit.theta)) == list(np.argsort(theta_true.mean(1)))
    assert np.corrcoef(est.ravel(), theta_true.ravel())[0, 1] > 0.8


def test_fit_new_model_fixed_ab():
    groups, theta_true, items, cells = _simulate(seed=1)
    fit = fit_irt([c for c in cells if c[2] != "m3"])
    new_cells = [c for c in cells if c[2] == "m3"]
    res = fit_new_model(fit, new_cells, prior=PRIOR)
    assert res["n_items"] == len(new_cells)
    assert set(res["theta"]) == set(groups)
    for g in groups:
        assert res["theta_sd"][g] > 0
    # θ ước lượng cùng chiều với θ thật của m3 so với trung bình các model khác
    others = fit.theta_mg().mean(0)
    for k, g in enumerate(groups):
        assert np.sign(res["theta"][g] - others[k]) == np.sign(theta_true[3, k] - theta_true[:3, k].mean()) or \
            abs(theta_true[3, k] - theta_true[:3, k].mean()) < 0.5


def test_fit_from_params_real_file():
    params = json.loads((paths.PREDICTOR_DIR / "irt_params.json").read_text(encoding="utf-8"))
    fit = Fit.from_params(params)
    assert len(fit.items) == 3561 and len(fit.groups) == 6 and len(fit.models) == 12
    assert np.all(fit.a > 0)

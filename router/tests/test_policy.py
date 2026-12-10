"""Kiểm tra chính sách định tuyến với P giả, không cần encoder."""
from __future__ import annotations

import pytest

from irt_router import paths
from irt_router.policy.engine import PolicyEngine, load_policies
from irt_router.registry.models import build_state, read_registry


@pytest.fixture(scope="module")
def engine():
    reg = read_registry(paths.REGISTRY_PATH)
    st = build_state(reg, reg["groups"])
    out_tok = {m: st["by_name"][m].get("mean_out_tokens_by_group") or st["by_name"][m].get("median_out_tokens_by_group") or {}
               for m in st["order_cheap"]}
    return PolicyEngine(load_policies(), st, out_tok)


def _P(order, high_from: int):
    return {m: (0.99 if k >= high_from else 0.3) for k, m in enumerate(order)}


def test_default_mode_and_tau(engine):
    P = _P(engine.order_cheap, 3)
    pg = {"Biến đổi": 0.9, "Hành động": 0.02, "Kiến thức": 0.02, "Suy luận": 0.02, "Sáng tạo": 0.02, "Đọc": 0.02}
    d = engine.decide({"question": "xin chào", "metadata": {"selection_rule": "threshold"}}, P, pg)
    assert d["mode"] == "can_bang" and d["tau"] == 0.815
    assert d["model"] == engine.order_cheap[3]
    assert d["fallback_chain"][0] == engine.order_cheap[4]


def test_lambda_rule_default(engine):
    """Mặc định v3: max P − λ × giá / giá tham chiếu."""
    assert engine.policies["selection_rule"] == "lambda"
    P = _P(engine.order_cheap, 3)
    pg = {"Biến đổi": 0.9, "Hành động": 0.02, "Kiến thức": 0.02, "Suy luận": 0.02, "Sáng tạo": 0.02, "Đọc": 0.02}
    d = engine.decide({"question": "xin chào"}, P, pg)
    lam = engine.policies["modes"]["can_bang"]["lambda"]
    ref = engine.policies["lambda_cost_ref_usd"]
    score = {m: P[m] - lam * d["est_cost_usd"][m] / ref for m in engine.order_cheap}
    assert P[d["model"]] == 0.99
    assert abs(score[d["model"]] - max(score.values())) < 1e-4
    # sàn chất lượng ở dam_bao_cao: không model nào đạt P ≥ 0,98 → dự phòng P cao nhất
    P2 = {m: 0.5 + 0.01 * k for k, m in enumerate(engine.order_cheap)}
    d2 = engine.decide({"question": "a", "metadata": {"mode": "dam_bao_cao"}}, P2, pg)
    assert d2["model"] == engine.order_cheap[-1] and d2["fallback"] is True


def test_tau_override_and_mode(engine):
    P = _P(engine.order_cheap, 3)
    pg = {g: 1 / 6 for g in ("Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc")}
    d = engine.decide({"question": "a", "metadata": {"tau": 0.2}}, P, pg)
    assert d["model"] == engine.order_cheap[0]
    d2 = engine.decide({"question": "a", "metadata": {"mode": "dam_bao_cao"}}, P, pg)
    assert d2["mode"] == "dam_bao_cao" and d2["tau"] == 0.975
    with pytest.raises(ValueError):
        engine.decide({"question": "a", "metadata": {"mode": "khong_co"}}, P, pg)


def test_hitl_dam_bao_cao(engine):
    pg = {g: 1 / 6 for g in ("Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc")}
    P = {m: 0.5 for m in engine.order_cheap}
    d = engine.decide({"question": "a", "metadata": {"mode": "dam_bao_cao"}}, P, pg)
    assert d["mode"] == "dam_bao_cao" and d["hitl_required"] is True and d["fallback"] is True


def test_direct_model_bypass(engine):
    d = engine.decide({"model": "gpt-5.6-luna", "question": "a"}, None, None)
    assert d["direct_bypass"] and d["model"] == "gpt-5.6-luna"


def test_allowed_providers_filter(engine):
    pg = {g: 1 / 6 for g in ("Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc")}
    P = {m: 0.99 for m in engine.order_cheap}
    d = engine.decide({"question": "a", "metadata": {"allowed_providers": ["openai"]}}, P, pg)
    assert engine.registry["vendor"][d["model"]] == "openai"
    assert all("provider_not_allowed" in r[0] for m, r in d["rejected_models"].items())


def test_max_cost_budget(engine):
    pg = {g: 1 / 6 for g in ("Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc")}
    P = {m: 0.3 for m in engine.order_cheap}
    P[engine.order_cheap[-1]] = 0.99
    d = engine.decide({"question": "a", "metadata": {"max_cost_usd": 0.0002}}, P, pg)
    assert d["model"] != engine.order_cheap[-1]
    assert any("exceeds_max_cost_usd" in r[0] for r in d["rejected_models"].values())


def test_pii_detected(engine):
    pg = {g: 1 / 6 for g in ("Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc")}
    P = {m: 0.99 for m in engine.order_cheap}
    d = engine.decide({"question": "email tôi là a.b@gmail.com, gọi 0912345678"}, P, pg)
    assert d["signals"]["has_pii"] and "EMAIL" in d["signals"]["pii_types"]

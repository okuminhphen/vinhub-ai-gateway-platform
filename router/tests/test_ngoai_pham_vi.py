"""Câu ngoài phạm vi (không giống câu train nào) đi model cố định; request trong phạm vi không đổi."""
from __future__ import annotations

import copy

import numpy as np
import pytest

from irt_router import paths
from irt_router.features.request import bo_lich_su, parse_request_parts
from irt_router.policy.engine import PolicyEngine, load_policies
from irt_router.predictor.runtime import do_giong_train
from irt_router.registry.models import build_state, read_registry

DS = "deepseek-v4-flash"
PG = {"Đọc": 0.9, "Biến đổi": 0.1}


def _engine(co_khoi: bool = True) -> PolicyEngine:
    reg = read_registry(paths.REGISTRY_PATH)
    pol = copy.deepcopy(load_policies(paths.CONFIGS / "policies.yaml"))
    if not co_khoi:
        pol.pop("ngoai_pham_vi", None)
    return PolicyEngine(pol, build_state(reg, reg["groups"]))


@pytest.fixture(scope="module")
def eng():
    return _engine()


def _req(**meta):
    return {"question": "1 + 1 bằng mấy?", "metadata": meta}


def _P(eng):
    return {m: (0.80 if m == DS else 0.99) for m in eng.order_cheap}


@pytest.mark.parametrize("mode", ["tiet_kiem", "can_bang"])
def test_ngoai_pham_vi_di_model_co_dinh(eng, mode):
    d = eng.decide(_req(mode=mode), _P(eng), PG, do_giong=0.80)
    assert d["model"] == DS and d["ngoai_pham_vi"] is True and "ngoài phạm vi" in d["reason"]
    assert DS not in d["fallback_chain"] and d["fallback_chain"]


@pytest.mark.parametrize("do_giong", [0.85, 0.93, None])
def test_trong_pham_vi_khong_doi(eng, do_giong):
    d, cu = eng.decide(_req(), _P(eng), PG, do_giong=do_giong), _engine(False).decide(_req(), _P(eng), PG)
    assert d == cu and d["ngoai_pham_vi"] is False and d["model"] != DS


@pytest.mark.parametrize("meta", [{"mode": "sieu_tiet_kiem"}, {"mode": "dam_bao"}, {"mode": "dam_bao_cao"},
                                  {"tau": 0.9}, {"selection_rule": "threshold"}, {"candidates": ["gpt-5.6-luna"]}])
def test_khong_ap_dung(eng, meta):
    """Chế độ khác, client tự đặt ngưỡng, hoặc model cố định bị lọc cứng → chọn như cũ."""
    d, cu = eng.decide(_req(**meta), _P(eng), PG, do_giong=0.5), _engine(False).decide(_req(**meta), _P(eng), PG)
    assert d["model"] == cu["model"] and d["reason"] == cu["reason"]


def test_model_co_dinh_bat_buoc_co_trong_so():
    reg = read_registry(paths.REGISTRY_PATH)
    pol = copy.deepcopy(load_policies(paths.CONFIGS / "policies.yaml"))
    assert pol["ngoai_pham_vi"]["model"] in {m["name"] for m in reg["models"]}
    assert set(pol["ngoai_pham_vi"]["modes"]) <= set(pol["modes"])


def test_do_giong_train():
    T = np.eye(3)
    assert do_giong_train(np.array([2.0, 0, 0]), T, 1) == pytest.approx(1.0)
    assert do_giong_train(np.array([1.0, 1.0, 0]), T, 2) == pytest.approx(2 ** -0.5)


@pytest.mark.parametrize("cau,ngoai", [("1 + 1 = ?", True), ("Xin chào", True), ("Extract the invoice number and total.", False)])
def test_bo_qua_tieng_anh(eng, cau, ngoai):
    """Train không có request thuần tiếng Anh: độ giống thấp là do ngôn ngữ → chọn như cũ. Câu không có chữ vẫn xét."""
    assert eng.decide({"question": cau}, _P(eng), PG, do_giong=0.80)["ngoai_pham_vi"] is ngoai


def test_bo_doan_bo_lich_su_hoi_thoai():
    """Bộ đoán chỉ học request một lượt: cùng câu hỏi thì có lịch sử hay không cũng phải cho cùng đầu vào."""
    dau, cuoi = {"role": "system", "content": "Trợ lý"}, {"role": "user", "content": "1 + 1 = mấy"}
    cu = [{"role": "user", "content": "xin chào"}, {"role": "assistant", "content": "Chào bạn. " * 500}]
    mot = parse_request_parts({"messages": [dau, cuoi]})
    nhieu = parse_request_parts({"messages": [dau, *cu, cuoi]})
    assert bo_lich_su(mot) is mot
    assert bo_lich_su(nhieu)["full_question"] == mot["full_question"]
    ket_qua_tool = [{"role": "assistant", "content": None, "tool_calls": []}, {"role": "tool", "content": "42"}]
    assert bo_lich_su(parse_request_parts({"messages": [dau, *cu, cuoi, *ket_qua_tool]}))["full_question"] == mot["full_question"]

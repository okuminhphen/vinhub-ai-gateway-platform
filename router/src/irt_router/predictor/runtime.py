"""Suy luận thời gian thực của bộ đoán đã train (gói `artifacts/predictor/<phiên bản>/`).

Gói gồm:
    config.json          embedding (e5-small, B1, 512), kiến trúc (LightGBM trên PCA-64), nhóm, θ gốc 12 model
    feature_scaler.json  danh sách cột đặc trưng (31 gốc + C4)
    lgbm_bundle.pkl      PCA + 3 LightGBM (nhóm, b, log a)
    calibrator.json      isotonic P_raw → P

Đường đi mỗi request:
    request → parse → text B1 → e5 → vector 384 ─┐
                   └→ 52 đặc trưng số ───────────┴→ [PCA-64 | đặc trưng] → p(nhóm), b, log a
    P_raw[m] = Σ_g p(g)·σ(a·(θ[m,g] − b))  →  isotonic  →  P[m]

θ và danh sách model lấy từ SỔ MODEL (registry), không phải config.json, nên thêm model mới không cần
train lại bộ đoán. Với 12 model gốc, θ trong sổ trùng từng bit với config.json (kiểm parity).
"""
from __future__ import annotations

import json
import math
import os
import pickle
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import scipy.special

from .. import paths
from ..core.calibration import apply_calibrator
from ..embedding.encoder import SentenceEncoder
from ..features.request import extract_all_features_from_parsed, parse_request_parts, transform_feature_matrix
from ..features.text import format_request_text
from ..policy.context import canonical, profiles
from ..policy.semantic import enrich, normalize
from ..registry.models import RegistryError, build_state, read_registry


class PredictorRuntime:
    def __init__(self, predictor_dir: Path | None = None, registry_path: Path | None = None,
                 backend: str = "torch") -> None:
        t0 = time.perf_counter()
        self.dir = Path(predictor_dir or paths.PREDICTOR_DIR)
        self.cfg = json.loads((self.dir / "config.json").read_text(encoding="utf-8"))
        self.context_heads = None
        self.semantic = None
        experiments = {"v5-trial":"v5_context", "v6-trial":"v6_semantic"}
        if self.cfg.get("version") in experiments:
            if self.cfg.get("exp_name") != experiments[self.cfg["version"]]:
                raise ValueError("Unknown context predictor")
            with (self.dir / "context.pkl").open("rb") as fp:
                self.context_heads = pickle.load(fp)
            if self.cfg["version"] == "v6-trial":
                with (self.dir / "semantic.pkl").open("rb") as fp:
                    self.semantic = pickle.load(fp)
        self.scaler = json.loads((self.dir / "feature_scaler.json").read_text(encoding="utf-8"))
        self.calibrator = json.loads((self.dir / "calibrator.json").read_text(encoding="utf-8"))
        emb = self.cfg["embedding"]
        if emb.get("b_mode", "B1") != "B1":
            raise ValueError(f"runtime chỉ hỗ trợ chế độ B1, gói dùng {emb.get('b_mode')}")
        self.encoder = SentenceEncoder(emb["hf_model"], max_length=int(emb["max_length"]), prefix=emb["prefix"],
                                       pooling=emb["pooling"], revision=emb.get("revision"), backend=backend)
        self.prefix = emb["prefix"]
        arch = self.cfg["architecture"]
        if arch["head_type"] != "lightgbm_pca64":
            raise ValueError(f"runtime chỉ hỗ trợ head lightgbm_pca64, gói dùng {arch['head_type']}")
        with (self.dir / "lgbm_bundle.pkl").open("rb") as fp:
            self.bundle = pickle.load(fp)
        self.groups: list[str] = list(self.cfg["groups"])
        # "sigma_b" (v3) hoặc "isotonic" (v1/v2). Đặt IRT_ROUTER_UNCERTAINTY=isotonic để chạy v3 với bảng isotonic.
        self.uncertainty = os.environ.get("IRT_ROUTER_UNCERTAINTY") or self.cfg.get("uncertainty", "isotonic")
        self.sigma_cfg = self.cfg.get("sigma_b", {})
        if self.uncertainty == "sigma_b" and "reg_b_q10" not in self.bundle:
            raise ValueError("uncertainty=sigma_b nhưng gói không có reg_b_q10 / reg_b_q90")
        self.base_cols: list[str] = list(self.scaler["base_feature_cols"])
        self._lock = threading.Lock()
        self.registry_path = Path(registry_path or paths.REGISTRY_PATH)
        self.reload_registry()
        self.load_time_s = time.perf_counter() - t0

    # ------------------------------------------------------------ sổ model
    def reload_registry(self, registry_path: Path | None = None) -> dict[str, Any]:
        """Đọc lại sổ model và thay θ + thứ tự trong một lần gán (không có trạng thái nửa cũ nửa mới)."""
        p = Path(registry_path or self.registry_path)
        registry = read_registry(p)
        if self.cfg.get("version") in ("v4-trial", "v5-trial", "v6-trial") and (
            registry.get("predictor_exp") != self.cfg["exp_name"]
            or any(m["theta"] != self.cfg["theta"].get(m["name"]) for m in registry["models"])
        ):
            raise RegistryError("Trial requires its matching model registry")
        st = build_state(registry, self.groups, tie_order=list(self.cfg.get("order_cheap_to_expensive", [])))
        theta = np.array(st["theta_rows"], dtype=np.float64).reshape(len(st["order_cheap"]), len(self.groups))
        with self._lock:
            self.registry_path = p
            self.state = st
            self.order_cheap: list[str] = list(st["order_cheap"])
            self.theta_mat = theta
        return st

    @property
    def registry_version(self) -> str:
        return self.state["registry_version"]

    # ------------------------------------------------------------ suy luận
    def item_params(self, req: dict[str, Any]) -> dict[str, Any]:
        """Đoán nhóm, b, a cho một request (không phụ thuộc model)."""
        return self._batch_item_params([req])[0]

    def _batch_item_params(self, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not requests:
            return []
        prepare = normalize if self.semantic else canonical
        parsed = [parse_request_parts(prepare(req) if self.context_heads else req) for req in requests]
        sequences = []
        feature_rows = []
        for item in parsed:
            text = format_request_text(item["full_question"], item["tools"], item["choices"], prefix=self.prefix)
            sequences.append(self.encoder.sequence_b1(text))
            features = extract_all_features_from_parsed(
                item, self.encoder.count_tokens(text), self.encoder.count_tokens(item["full_question"]),
            )
            feature_rows.append([float(features[col]) for col in self.base_cols])
        embeddings = self.encoder.encode_sequences(sequences, limit_padding=True)
        context = profiles(self.context_heads, embeddings, requests, parsed) if self.context_heads else None
        if self.semantic:
            enrich(self.semantic, embeddings, parsed, context)
        features = transform_feature_matrix(feature_rows, self.base_cols)
        x = np.hstack([self.bundle["pca"].transform(embeddings), features]).astype(np.float32)
        groups = self.bundle["clf_g"].predict_proba(x).astype(np.float64)
        difficulties = self.bundle["reg_b"].predict(x)
        log_discriminations = np.clip(self.bundle["reg_a"].predict(x), -2.5, 2.5)
        sigma = np.zeros(len(requests))
        if self.uncertainty == "sigma_b" and "reg_b_q10" in self.bundle:
            q10 = self.bundle["reg_b_q10"].predict(x)
            q90 = self.bundle["reg_b_q90"].predict(x)
            sigma = np.abs(q90 - q10) / float(self.sigma_cfg["z_span"]) * float(self.sigma_cfg["scale"])
        return [
            {**({"profile": context[i]} if context else {}),
             "p_group": groups[i], "b": float(difficulties[i]), "log_a": float(log_a),
             "a": math.exp(float(log_a)), "sigma_b": float(sigma[i]), "parsed": parsed[i]}
            for i, log_a in enumerate(log_discriminations)
        ]

    def p_from_params(self, pg: np.ndarray, a: float, b: float, sigma_b: float = 0.0
                      ) -> tuple[np.ndarray, np.ndarray, list[str]]:
        """P cuối và P thô. Gói v3 (uncertainty = sigma_b): P = Σ_g p(g)·σ(a(θ−b)/√(1+π a² σ_b²/8)), không dùng
        bảng isotonic. Gói v1/v2: P = isotonic(Σ_g p(g)·σ(a(θ−b)))."""
        with self._lock:
            theta, order = self.theta_mat, list(self.order_cheap)
        z = a * (theta - b)
        p_raw = scipy.special.expit(z) @ pg
        if self.uncertainty == "sigma_b":
            return scipy.special.expit(z / math.sqrt(1.0 + math.pi * (a * sigma_b) ** 2 / 8.0)) @ pg, p_raw, order
        return apply_calibrator(p_raw, self.calibrator), p_raw, order

    def predict(self, req: dict[str, Any]) -> dict[str, Any]:
        return self._prediction(self.item_params(req))

    def predict_batch(self, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return one prediction per input in input order, using one encoder batch."""
        return [self._prediction(params) for params in self._batch_item_params(requests)]

    def _prediction(self, ip: dict[str, Any]) -> dict[str, Any]:
        p_cal, p_raw, order = self.p_from_params(ip["p_group"], ip["a"], ip["b"], ip["sigma_b"])
        return {
            **({"profile": ip["profile"]} if "profile" in ip else {}),
            "P": {order[i]: float(p_cal[i]) for i in range(len(order))},
            "P_raw": {order[i]: float(p_raw[i]) for i in range(len(order))},
            "p_group": {self.groups[g]: float(ip["p_group"][g]) for g in range(len(self.groups))},
            "predicted_group": self.groups[int(np.argmax(ip["p_group"]))],
            "b": ip["b"], "a": ip["a"], "log_a": ip["log_a"], "sigma_b": ip["sigma_b"],
            "order_cheap": order,
        }

    def predict_for_theta(self, req: dict[str, Any], theta_by_group: dict[str, float]) -> float:
        """P đã hiệu chỉnh cho một model bất kỳ chỉ từ θ của nó (dùng khi xem thử model mới chưa đăng ký)."""
        ip = self.item_params(req)
        th = np.array([float(theta_by_group[g]) for g in self.groups])
        return float(self._p_theta(ip, th))

    def _p_theta(self, ip: dict[str, Any], th: np.ndarray) -> float:
        z = ip["a"] * (th - ip["b"])
        if self.uncertainty == "sigma_b":
            return float(scipy.special.expit(z / math.sqrt(1.0 + math.pi * (ip["a"] * ip["sigma_b"]) ** 2 / 8.0)) @ ip["p_group"])
        return float(apply_calibrator(np.array([float(scipy.special.expit(z) @ ip["p_group"])]), self.calibrator)[0])

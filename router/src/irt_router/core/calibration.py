"""Hiệu chỉnh xác suất thô P_raw về xác suất đã hiệu chỉnh (isotonic, Platt, temperature)."""
from __future__ import annotations

from typing import Any

import numpy as np
import scipy.special


def apply_calibrator(p_raw: np.ndarray, cal: dict[str, Any]) -> np.ndarray:
    m = cal.get("method", "none")
    p = np.clip(np.asarray(p_raw, dtype=np.float64), 1e-6, 1.0 - 1e-6)
    if m == "isotonic":
        return np.interp(p, np.asarray(cal["x_thresholds"], dtype=np.float64),
                         np.asarray(cal["y_thresholds"], dtype=np.float64))
    if m == "platt":
        z = scipy.special.logit(p)
        return scipy.special.expit(float(cal["coef"]) * z + float(cal["intercept"]))
    if m == "temperature":
        return scipy.special.expit(scipy.special.logit(p) / float(cal["T"]))
    return p

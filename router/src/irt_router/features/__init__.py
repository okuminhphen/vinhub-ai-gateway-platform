"""Phân tích request và trích đặc trưng số. Thuần Python, không cần torch."""
from .request import (
    C1_COLS,
    C2_COLS,
    C3_COLS,
    C4_COLS,
    KNOWN_DOMAINS,
    KNOWN_USE_CASES,
    V1_31_COLS,
    V1_LOG1P_COLS,
    extract_all_features_from_parsed,
    parse_request_parts,
    transform_feature_matrix,
)
from .text import detect_vi, extract_features_single, format_request_text

__all__ = [
    "C1_COLS", "C2_COLS", "C3_COLS", "C4_COLS", "KNOWN_DOMAINS", "KNOWN_USE_CASES", "V1_31_COLS", "V1_LOG1P_COLS",
    "extract_all_features_from_parsed", "parse_request_parts", "transform_feature_matrix",
    "detect_vi", "extract_features_single", "format_request_text",
]

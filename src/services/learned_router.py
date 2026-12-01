"""Classifier hai tuyến dự đoán xác suất model rẻ đủ để trả lời."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from openai import AsyncOpenAI

from src.services.embedding_classifier import DEFAULT_EMBEDDING_MODEL, _dot, _unit, embed_texts
from src.services.prompt_classifier import ClassifierOutputError, LLMClassification
from src.services.prompt_routing import classify_prompt, contains_pii, redact_pii

MODEL_SCHEMA = "p135-router-v2-1"
_NUMBERS = re.compile(r"\d+(?:[.,]\d+)?")


def rule_task_type(prompt: str) -> str:
    text = prompt.casefold()
    if "trích xuất" in text:
        return "extraction"
    if re.search(r"\b(?:tính|chuyển đổi|quy đổi)\b", text):
        return "conversion"
    if classify_prompt(prompt).reason in ("multi_criteria", "multi_step"):
        return "reasoning"
    return "general"


def features(prompt: str) -> tuple[float, ...]:
    text = prompt.casefold()
    rules = classify_prompt(prompt)
    task_type = rule_task_type(prompt)
    return (
        math.log1p(len(text)), math.log1p(len(text.split())), text.count("?"),
        float("json" in text), math.log1p(len(_NUMBERS.findall(text))),
        float("chính sách" in text), float(bool(re.search(r"\btính\b", text))),
        float("so sánh" in text),
        float(task_type == "conversion"), float(task_type == "extraction"), float(task_type == "reasoning"),
        float(rules.difficulty == "hard"),
    )


def _sigmoid(value: float) -> float:
    return 1 / (1 + math.exp(-max(-700, min(700, value))))


@dataclass(frozen=True)
class Logistic:
    weights: tuple[float, ...]
    bias: float
    means: tuple[float, ...]
    scales: tuple[float, ...]

    def probability(self, values: tuple[float, ...]) -> float:
        standardized = tuple((v - m) / s for v, m, s in zip(values, self.means, self.scales, strict=True))
        return _sigmoid(_dot(self.weights, standardized) + self.bias)

    @classmethod
    def fit(cls, samples: list[tuple[tuple[float, ...], int]], *, steps: int = 300) -> Logistic:
        columns = list(zip(*(vector for vector, _ in samples), strict=True))
        n = len(samples)
        means = tuple(math.fsum(column) / n for column in columns)
        scales = tuple(
            math.sqrt(math.fsum((v - mean) ** 2 for v in column) / n) or 1.
            for column, mean in zip(columns, means, strict=True)
        )
        values = [
            (tuple((v - m) / s for v, m, s in zip(vector, means, scales, strict=True)), label)
            for vector, label in samples
        ]
        weights, bias = [0.] * len(columns), 0.
        for _ in range(steps):
            gradient, intercept = [0.] * len(columns), 0.
            for vector, label in values:
                error = _sigmoid(_dot(weights, vector) + bias) - label
                intercept += error
                for i, value in enumerate(vector):
                    gradient[i] += error * value
            weights = [w - .2 * (g / n + .01 * w) for w, g in zip(weights, gradient, strict=True)]
            bias -= .2 * intercept / n
        return cls(tuple(weights), bias, means, scales)


@dataclass(frozen=True)
class CosineKNN:
    vectors: tuple[tuple[float, ...], ...]
    labels: tuple[int, ...]
    k: int

    def __post_init__(self) -> None:
        if self.k <= 0 or not self.vectors or len(self.vectors) != len(self.labels):
            raise ValueError("KNN cần k dương và vector có nhãn")
        if any(label not in (0, 1) for label in self.labels):
            raise ValueError("Nhãn KNN phải là 0 hoặc 1")
        vectors = tuple(_unit(vector) for vector in self.vectors)
        if len({len(vector) for vector in vectors}) != 1:
            raise ValueError("Các vector KNN phải cùng chiều")
        object.__setattr__(self, "vectors", vectors)

    def probability(self, vector: tuple[float, ...]) -> float:
        vector = _unit(vector)
        if len(vector) != len(self.vectors[0]):
            raise ClassifierOutputError("embedding width does not match model")
        neighbors = sorted(
            ((max(0., _dot(vector, v)), label) for v, label in zip(self.vectors, self.labels, strict=True)),
            key=lambda item: item[0], reverse=True,
        )[:self.k]
        total = math.fsum(weight for weight, _ in neighbors)
        return math.fsum(weight * label for weight, label in neighbors) / total if total else 0.


class LearnedRouterClassifier:
    """Adapter PromptClassifier. F01 kiểm egress, timeout và fallback khi gọi lớp này."""

    def __init__(
        self, estimator: Logistic | CosineKNN, threshold: float, *, client: AsyncOpenAI | None = None,
        embedding_dimensions: int | None = None,
    ) -> None:
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("Ngưỡng Router v2 phải thuộc [0, 1]")
        if isinstance(estimator, CosineKNN):
            if client is None:
                raise ValueError("Router kNN cần client OpenAI")
            if embedding_dimensions is not None and embedding_dimensions != len(estimator.vectors[0]):
                raise ValueError("Số chiều embedding lệch model")
        else:
            width = len(features(""))
            if (any(len(values) != width for values in (estimator.weights, estimator.means, estimator.scales))
                    or any(not math.isfinite(v) for v in (*estimator.weights, *estimator.means, *estimator.scales, estimator.bias))
                    or any(v <= 0 for v in estimator.scales)):
                raise ValueError("Hệ số logistic không hợp lệ")
        self.estimator = estimator
        self.threshold = threshold
        self.client = client
        self.embedding_dimensions = embedding_dimensions
        self.model = DEFAULT_EMBEDDING_MODEL if isinstance(estimator, CosineKNN) else "router-v2-logistic"

    @classmethod
    def from_file(
        cls, path: Path, *, client: AsyncOpenAI | None = None, expected_sha256: str | None = None,
    ) -> LearnedRouterClassifier:
        raw = path.read_bytes()
        if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise ValueError("SHA-256 của Router v2 không khớp")
        data = json.loads(raw)
        if data["schema"] != MODEL_SCHEMA:
            raise ValueError("Phiên bản artifact Router v2 không hỗ trợ")
        params = data["parameters"]
        if data["kind"] == "logistic":
            estimator = Logistic(tuple(params["weights"]), params["bias"], tuple(params["means"]), tuple(params["scales"]))
        elif data["kind"] == "knn":
            if data["embedding_model"] != DEFAULT_EMBEDDING_MODEL:
                raise ValueError("Embedding model lệch artifact")
            estimator = CosineKNN(tuple(map(tuple, params["vectors"])), tuple(params["labels"]), params["k"])
        else:
            raise ValueError("Loại model Router v2 không hỗ trợ")
        return cls(estimator, data["threshold"], client=client, embedding_dimensions=data.get("embedding_dimensions"))

    async def classify(self, prompt: str) -> LLMClassification:
        safe = redact_pii(prompt)
        if contains_pii(safe):
            raise ClassifierOutputError("prompt redaction could not be verified")
        usage = None
        if isinstance(self.estimator, CosineKNN):
            vectors, usage = await embed_texts(self.client, self.model, [safe], dimensions=self.embedding_dimensions)
            probability = self.estimator.probability(vectors[0])
        else:
            probability = self.estimator.probability(features(safe))
        task_type = rule_task_type(safe)
        return LLMClassification(task_type, "easy" if probability >= self.threshold else "hard", 1., usage)

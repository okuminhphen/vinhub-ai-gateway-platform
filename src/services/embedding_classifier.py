"""Embedding classifier cho F01: gắn nhãn prompt bằng k câu mẫu giống nhất.

Vì sao tồn tại: so với Small LLM classifier, cách này chỉ cần một lượt gọi
Embeddings cho mỗi request, không sinh token đầu ra nên rẻ và nhanh hơn. Đổi
lại, nhãn chỉ tốt bằng bộ câu mẫu có nhãn. Lớp này dùng cùng giao diện
`PromptClassifier`, nên `PromptRouter` giữ nguyên ngưỡng tin cậy, tuyến an
toàn, che PII và kiểm tra egress như với LLM classifier.

Câu mẫu được embed một lần khi dựng chỉ mục. Mọi lỗi provider hoặc vector sai
kích thước được ném ra để router dùng phương án dự phòng của policy.
"""

from __future__ import annotations

import math
import operator
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from openai import AsyncOpenAI

from src.models.observability import TokenUsage
from src.models.routing import DIFFICULTIES, Difficulty
from src.services.prompt_classifier import TASK_TYPES, ClassifierOutputError, LLMClassification

DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
# Khi hòa phiếu, chọn nhãn khó hơn: gửi nhầm lên model mạnh chỉ tốn thêm phí,
# gửi nhầm xuống model rẻ có thể làm hỏng câu trả lời.
_TIE_ORDER = {difficulty: rank for rank, difficulty in enumerate(DIFFICULTIES)}


@dataclass(frozen=True)
class Exemplar:
    """Câu mẫu có nhãn. Văn bản phải là bản đã che PII."""

    text: str
    difficulty: Difficulty
    task_type: str = "general"

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Câu mẫu không được rỗng")
        if self.difficulty not in DIFFICULTIES:
            raise ValueError(f"difficulty phải là một trong {DIFFICULTIES}")


@dataclass(frozen=True)
class EmbeddingIndex:
    """Vector đơn vị của câu mẫu, cùng model và kích thước khi embed."""

    model: str
    dimensions: int | None
    exemplars: tuple[Exemplar, ...]
    vectors: tuple[tuple[float, ...], ...]
    usage: TokenUsage | None = None

    def __post_init__(self) -> None:
        if not self.exemplars or len(self.exemplars) != len(self.vectors):
            raise ValueError("Chỉ mục cần ít nhất một câu mẫu và đúng một vector cho mỗi câu")
        if len({len(vector) for vector in self.vectors}) != 1:
            raise ValueError("Mọi vector trong chỉ mục phải cùng kích thước")

    @property
    def width(self) -> int:
        return len(self.vectors[0])


def _unit(values: Sequence[float]) -> tuple[float, ...]:
    if not values or not all(isinstance(value, int | float) and math.isfinite(value) for value in values):
        raise ClassifierOutputError("embedding is empty or not finite")
    norm = math.sqrt(math.fsum(value * value for value in values))
    if norm == 0:
        raise ClassifierOutputError("embedding has zero length")
    return tuple(value / norm for value in values)


def _dot(left: Sequence[float], right: Sequence[float]) -> float:
    # math.sumprod (Python 3.12+) chạy trong C, nhanh hơn khoảng 10 lần vòng lặp Python.
    if hasattr(math, "sumprod"):
        return math.sumprod(left, right)
    return sum(map(operator.mul, left, right))


def _usage(raw) -> TokenUsage | None:
    if raw is None:
        return None
    tokens = raw.prompt_tokens
    return TokenUsage(prompt_tokens=tokens, completion_tokens=0, total_tokens=tokens)


async def embed_texts(
    client: AsyncOpenAI,
    model: str,
    texts: Sequence[str],
    *,
    dimensions: int | None = None,
    batch_size: int = 256,
) -> tuple[list[tuple[float, ...]], TokenUsage | None]:
    """Embed theo lô, trả vector đơn vị theo đúng thứ tự đầu vào và tổng usage."""
    if batch_size <= 0:
        raise ValueError("batch_size phải dương")
    options = {"dimensions": dimensions} if dimensions else {}
    vectors: list[tuple[float, ...]] = []
    tokens, measured = 0, False
    for start in range(0, len(texts), batch_size):
        batch = list(texts[start:start + batch_size])
        result = await client.embeddings.create(model=model, input=batch, **options)
        rows = sorted(result.data, key=lambda row: row.index)
        if [row.index for row in rows] != list(range(len(batch))):
            raise ClassifierOutputError("embedding response does not match the input batch")
        vectors.extend(_unit(row.embedding) for row in rows)
        usage = _usage(result.usage)
        if usage is not None:
            tokens += usage.prompt_tokens
            measured = True
    total = TokenUsage(prompt_tokens=tokens, completion_tokens=0, total_tokens=tokens) if measured else None
    return vectors, total


async def build_index(
    client: AsyncOpenAI,
    exemplars: Sequence[Exemplar],
    *,
    model: str = DEFAULT_EMBEDDING_MODEL,
    dimensions: int | None = None,
) -> EmbeddingIndex:
    vectors, usage = await embed_texts(client, model, [item.text for item in exemplars], dimensions=dimensions)
    return EmbeddingIndex(model, dimensions, tuple(exemplars), tuple(vectors), usage)


@dataclass(frozen=True)
class Neighbor:
    exemplar: Exemplar
    similarity: float


def vote(neighbors: Sequence[Neighbor], *, min_similarity: float) -> tuple[Difficulty, str, float]:
    """Bỏ phiếu có trọng số theo độ giống.

    confidence là tỷ trọng phiếu của nhãn thắng. Khi câu mẫu gần nhất vẫn kém
    giống hơn `min_similarity`, confidence bằng 0 để router đi tuyến an toàn.
    """
    if not neighbors:
        raise ClassifierOutputError("no neighbours to vote")
    weights: dict[str, float] = defaultdict(float)
    tasks: dict[str, float] = defaultdict(float)
    for neighbor in neighbors:
        weight = max(neighbor.similarity, 0.0)
        weights[neighbor.exemplar.difficulty] += weight
        task = neighbor.exemplar.task_type if neighbor.exemplar.task_type in TASK_TYPES else "general"
        tasks[task] += weight
    total = math.fsum(weights.values())
    difficulty = max(weights, key=lambda label: (weights[label], _TIE_ORDER[label]))
    task_type = max(sorted(tasks), key=lambda label: tasks[label])
    best = max(neighbor.similarity for neighbor in neighbors)
    confidence = 0.0 if total == 0 or best < min_similarity else weights[difficulty] / total
    return difficulty, task_type, min(1.0, confidence)


class EmbeddingPromptClassifier:
    """Classifier k láng giềng gần nhất trên chỉ mục câu mẫu đã embed.

    Client phải được tạo với max_retries=0 và timeout hữu hạn; router tự giới
    hạn thời gian chờ theo deadline của request.
    """

    def __init__(self, client: AsyncOpenAI, index: EmbeddingIndex, *, k: int = 7, min_similarity: float = 0.3):
        if k <= 0:
            raise ValueError("k phải dương")
        if not -1 <= min_similarity <= 1:
            raise ValueError("min_similarity phải nằm trong -1..1")
        self.client = client
        self.index = index
        self.model = index.model
        self.k = min(k, len(index.exemplars))
        self.min_similarity = min_similarity

    def neighbors(self, vector: Sequence[float]) -> list[Neighbor]:
        if len(vector) != self.index.width:
            raise ClassifierOutputError("embedding width does not match the exemplar index")
        # Tìm kiếm chạy trong event loop: tích vô hướng phải nhanh để không chặn
        # các request khác khi tải đồng thời.
        scored = [
            Neighbor(exemplar, _dot(vector, candidate))
            for exemplar, candidate in zip(self.index.exemplars, self.index.vectors, strict=True)
        ]
        scored.sort(key=lambda neighbor: neighbor.similarity, reverse=True)
        return scored[: self.k]

    async def classify(self, prompt: str) -> LLMClassification:
        vectors, usage = await embed_texts(self.client, self.model, [prompt], dimensions=self.index.dimensions)
        if len(vectors) != 1:
            raise ClassifierOutputError("expected one embedding")
        difficulty, task_type, confidence = vote(self.neighbors(vectors[0]), min_similarity=self.min_similarity)
        return LLMClassification(task_type, difficulty, confidence, usage)

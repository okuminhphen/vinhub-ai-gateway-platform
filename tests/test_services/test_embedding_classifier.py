"""Test embedding classifier F01: bỏ phiếu k láng giềng, lỗi provider và cách router dùng nhãn."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.services.embedding_classifier import (
    EmbeddingIndex,
    EmbeddingPromptClassifier,
    Exemplar,
    Neighbor,
    build_index,
    embed_texts,
    vote,
)
from src.services.prompt_classifier import ClassifierOutputError

APP = "app-routing"
EASY = Exemplar("đổi 2 giờ ra phút", "easy", "conversion")
HARD = Exemplar("so sánh hai phương án và đánh giá rủi ro", "hard", "reasoning")
MEDIUM = Exemplar("trích mã đơn rồi tóm tắt", "medium", "extraction")


def _response(*vectors, tokens=7):
    data = [SimpleNamespace(index=i, embedding=list(v)) for i, v in enumerate(vectors)]
    return SimpleNamespace(data=data, usage=SimpleNamespace(prompt_tokens=tokens, total_tokens=tokens))


def _client(*responses):
    create = AsyncMock(side_effect=list(responses))
    return SimpleNamespace(embeddings=SimpleNamespace(create=create))


def _index(*pairs):
    exemplars = tuple(exemplar for exemplar, _ in pairs)
    vectors = tuple(vector for _, vector in pairs)
    return EmbeddingIndex("embed-small", None, exemplars, vectors)


def test_vote_weights_by_similarity_and_reports_share():
    neighbors = [Neighbor(HARD, 0.9), Neighbor(EASY, 0.6), Neighbor(HARD, 0.5)]
    difficulty, task_type, confidence = vote(neighbors, min_similarity=0.3)
    assert (difficulty, task_type) == ("hard", "reasoning")
    assert confidence == pytest.approx(1.4 / 2.0)


def test_vote_tie_prefers_harder_label():
    difficulty, _, confidence = vote([Neighbor(EASY, 0.5), Neighbor(HARD, 0.5)], min_similarity=0.3)
    assert difficulty == "hard" and confidence == pytest.approx(0.5)


def test_vote_is_unconfident_when_nearest_exemplar_is_dissimilar():
    _, _, confidence = vote([Neighbor(EASY, 0.2), Neighbor(EASY, 0.1)], min_similarity=0.3)
    assert confidence == 0.0


def test_unknown_task_type_maps_to_general():
    _, task_type, _ = vote([Neighbor(Exemplar("x", "easy", "faq"), 0.9)], min_similarity=0.3)
    assert task_type == "general"


async def test_classifier_returns_label_from_nearest_exemplars_with_usage():
    index = _index((EASY, (1.0, 0.0)), (HARD, (0.0, 1.0)), (MEDIUM, (0.6, 0.8)))
    client = _client(_response((0.1, 0.99), tokens=11))
    classifier = EmbeddingPromptClassifier(client, index, k=2)
    result = await classifier.classify("đánh giá rủi ro của hai phương án")
    assert (result.difficulty, result.task_type) == ("hard", "reasoning")
    assert 0.5 < result.confidence <= 1
    assert result.usage.total_tokens == 11 and result.usage.completion_tokens == 0
    kwargs = client.embeddings.create.await_args.kwargs
    assert kwargs == {"model": "embed-small", "input": ["đánh giá rủi ro của hai phương án"]}


async def test_build_index_batches_requests_and_normalises_vectors():
    client = _client(_response((3.0, 4.0), (0.0, 2.0), tokens=5))
    index = await build_index(client, [EASY, HARD], model="embed-small", dimensions=2)
    assert index.vectors == ((0.6, 0.8), (0.0, 1.0))
    assert index.usage.prompt_tokens == 5
    assert client.embeddings.create.await_args.kwargs["dimensions"] == 2


@pytest.mark.parametrize(
    "response",
    [
        _response((1.0, 0.0, 0.0)),
        _response((0.0, 0.0)),
        _response((float("nan"), 1.0)),
        SimpleNamespace(data=[], usage=None),
    ],
    ids=["wrong-width", "zero", "nan", "missing"],
)
async def test_invalid_embedding_raises_output_error(response):
    classifier = EmbeddingPromptClassifier(_client(response), _index((EASY, (1.0, 0.0))))
    with pytest.raises(ClassifierOutputError):
        await classifier.classify("đổi 3 giờ ra phút")


async def test_embed_texts_rejects_out_of_order_batch():
    response = SimpleNamespace(data=[SimpleNamespace(index=1, embedding=[1.0])], usage=None)
    with pytest.raises(ClassifierOutputError):
        await embed_texts(_client(response), "embed-small", ["a"])


async def test_router_uses_confident_embedding_label(routing_env):
    index = _index((EASY, (1.0, 0.0)), (HARD, (0.0, 1.0)))
    classifier = EmbeddingPromptClassifier(_client(_response((0.0, 1.0))), index, k=1)
    router = routing_env.make_router(classifier=classifier)
    # Rubric would label this prompt easy (A1); the embedding label sends it to the hard route.
    result = await router.route_prompt(routing_env.engineer, APP, "Chuyển 2 giờ thành phút")
    trace = router.traces.get(result.request_id)
    assert routing_env.log.order == ["A2"]
    assert (trace.difficulty, trace.difficulty_source, trace.classifier_model) == ("hard", "llm", "embed-small")
    assert trace.classifier_usage.total_tokens == 7


async def test_router_takes_safe_route_when_embedding_is_unconfident(routing_env):
    index = _index((EASY, (1.0, 0.0)))
    classifier = EmbeddingPromptClassifier(_client(_response((0.0, 1.0))), index, min_similarity=0.5)
    router = routing_env.make_router(classifier=classifier)
    result = await router.route_prompt(routing_env.engineer, APP, "Chuyển 2 giờ thành phút")
    trace = router.traces.get(result.request_id)
    assert (trace.difficulty, trace.difficulty_source, trace.confidence) == ("hard", "llm_low_confidence", 0.0)
    assert routing_env.log.order == ["A2"]


async def test_router_falls_back_when_embedding_provider_fails(routing_env):
    client = SimpleNamespace(embeddings=SimpleNamespace(create=AsyncMock(side_effect=RuntimeError("429"))))
    router = routing_env.make_router(classifier=EmbeddingPromptClassifier(client, _index((HARD, (0.0, 1.0)))))
    result = await router.route_prompt(routing_env.engineer, APP, "Chuyển 2 giờ thành phút")
    trace = router.traces.get(result.request_id)
    assert trace.classifier_status == "error"
    assert trace.difficulty_source == "rubric" and routing_env.log.order == ["A1"]


async def test_router_sends_redacted_prompt_to_embeddings(routing_env):
    client = _client(_response((1.0, 0.0)))
    router = routing_env.make_router(classifier=EmbeddingPromptClassifier(client, _index((EASY, (1.0, 0.0)))))
    await router.route_prompt(routing_env.engineer, APP, "Chuyển 2 giờ thành phút rồi gửi cho mai@example.test")
    sent = client.embeddings.create.await_args.kwargs["input"]
    assert sent == ["Chuyển 2 giờ thành phút rồi gửi cho [EMAIL]"]

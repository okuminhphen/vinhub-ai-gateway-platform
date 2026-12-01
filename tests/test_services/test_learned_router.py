from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from openai import APITimeoutError

from src.services.learned_router import CosineKNN, LearnedRouterClassifier, Logistic
from src.services.prompt_classifier import ClassifierOutputError


def test_knn_probability_weights_cosine():
    knn = CosineKNN(((1., 0.), (3., 4.), (-1., 0.)), (1, 0, 0), 3)
    assert knn.probability((2., 0.)) == pytest.approx(1 / 1.6)
    assert knn.probability((-1., 0.)) == 0


def test_logistic_distinguishes_two_classes():
    model = Logistic.fit([((-2.,), 0), ((-1.,), 0), ((1.,), 1), ((2.,), 1)])
    assert model.probability((-2.,)) < .1
    assert model.probability((2.,)) > .9


@pytest.mark.parametrize(("tau", "difficulty"), [(.60, "easy"), (.70, "hard")])
async def test_learned_classifier_redacts_and_returns_usage(tau, difficulty):
    create = AsyncMock(return_value=SimpleNamespace(
        data=[SimpleNamespace(index=0, embedding=[1, 0])], usage=SimpleNamespace(prompt_tokens=18),
    ))
    client = SimpleNamespace(embeddings=SimpleNamespace(create=create))
    router = LearnedRouterClassifier(CosineKNN(((1., 0.), (3., 4.)), (1, 0), 2), tau, client=client)
    result = await router.classify("Trích xuất tài khoản foo@example.test")
    assert (result.task_type, result.difficulty, result.confidence) == ("extraction", difficulty, 1.)
    assert result.usage.prompt_tokens == 18
    assert create.call_args.kwargs["input"] == ["Trích xuất tài khoản [EMAIL]"]


async def test_embedding_failures_are_available_for_f01_fallback():
    request = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
    create = AsyncMock(side_effect=APITimeoutError(request=request))
    client = SimpleNamespace(embeddings=SimpleNamespace(create=create))
    router = LearnedRouterClassifier(CosineKNN(((1., 0.),), (1,), 1), .6, client=client)
    with pytest.raises(APITimeoutError):
        await router.classify("Tổng hợp số liệu")
    create.side_effect = None
    create.return_value = SimpleNamespace(data=[SimpleNamespace(index=0, embedding=[1, 0, 0])], usage=None)
    with pytest.raises(ClassifierOutputError, match="width"):
        await router.classify("Tổng hợp số liệu")

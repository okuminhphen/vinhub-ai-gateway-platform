import pytest
from arithmetic import train, training_pairs

from irt_router import paths
from irt_router.policy.arithmetic import decide, eligible
from irt_router.policy.engine import PolicyEngine, load_policies
from irt_router.registry.models import build_state, read_registry


def request(text, **kwargs):
    return dict(model="auto", messages=[{"role": "user", "content": text}], **kwargs)


@pytest.fixture(scope="module")
def classifier():
    return train()


@pytest.fixture(scope="module")
def engine():
    registry = read_registry(paths.REGISTRY_PATH)
    state = build_state(registry, registry["groups"])
    tokens = {
        k: v.get("mean_out_tokens_by_group") or v["median_out_tokens_by_group"] for k, v in state["by_name"].items()
    }
    return PolicyEngine(load_policies(), state, tokens)


def test_training_pairs():
    rows = list(training_pairs())
    assert len(rows) == 3000 and sum(y for _, y in rows) == 1500
    assert len(set(rows)) == len(rows)


@pytest.mark.parametrize("text", ["2+ 2 = mấy", "2+2", "2 + 2 = ?", "3×8 bằng bao nhiêu?", "what is 1-2?"])
def test_recognize(classifier, text):
    assert eligible(request(text), classifier)


@pytest.mark.parametrize(
    "text",
    [
        "1/0",
        "2+2 mg thuốc",
        "2+2 mod 3",
        "2+2 = 5?",
        "2+2 trong hệ cơ số 3",
        "Chứng minh 2+2=4",
        "2+2 = mấy, giải thích",
        "1111*2222",
        "2+2*3",
        "hello",
    ],
)
def test_abstain(classifier, text):
    assert not eligible(request(text), classifier)


def test_context(classifier):
    req = request("2+2")
    for extra in (
        {"tools": [{}]},
        {"response_format": {"type": "json_object"}},
        {"model": "fixed"},
        {"messages": [{"role": "system", "content": "Explain"}, *req["messages"]]},
    ):
        assert not eligible({**req, **extra}, classifier)


def test_selection(engine, classifier):
    sol, luna = "chat-gpt-6.2-sol", "gpt-5.6-luna"
    pred = {"P": {k: 0.99 if k == sol else 0.94 for k in engine.order_cheap}, "p_group": {"Suy luận": 1.0}}
    meta = {"candidates": [sol, luna], "max_latency_ms": 10000}
    req = request("2+ 2 = mấy", metadata=meta)
    assert engine.decide(req, **pred)["model"] == sol
    d = decide(engine, req, pred, classifier)
    assert d["model"] == luna and d["fallback_chain"] == [sol]
    for controls in (
        {"mode": "dam_bao"},
        {"selection_rule": "lambda"},
        {"tau": 0.98},
        {"candidates": [sol]},
        {"max_cost_usd": 0.0000001},
        {"max_latency_ms": 1},
    ):
        override = request("2+2", metadata={**meta, **controls})
        assert decide(engine, override, pred, classifier) == engine.decide(override, **pred)
    for headers in (
        {"x-router-tau": "0.98"},
        {"x-router-selection-rule": "lambda"},
        {"x-router-max-latency-ms": "1"},
        {"x-router-mode": "dam_bao"},
    ):
        assert decide(engine, req, pred, classifier, headers) == engine.decide(req, **pred, headers=headers)
    assert decide(engine, req, pred, None) == engine.decide(req, **pred)

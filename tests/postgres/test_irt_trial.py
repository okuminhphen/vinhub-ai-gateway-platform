"""Opt-in F01 replay through FastAPI, PostgreSQL and a local HTTP IRT, with synthetic completions."""

import json
import os
import random
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.config import get_settings
from src.db import migrate, open_postgres
from src.main import app
from src.services.postgres_applications import PostgresApplicationStore
from tests.postgres.test_active_policy_gateway import ADMIN, ENGINEER, login, save_policy, send, trace_for

pytestmark = pytest.mark.skipif(
    not any(os.getenv(f"P135_IRT_V{version}_URL") for version in (3, 4, 5, 6)),
    reason="Requires a local trial service",
)


@pytest.fixture
def trial(request, postgres_settings, monkeypatch):
    version, scope = request.param
    url = os.getenv(f"P135_IRT_{version.upper()}_URL")
    if not url:
        pytest.skip("Requires the requested local IRT service")
    assert url.startswith("http://127.0.0.1:")
    db = postgres_settings.database_url
    migrate(db)
    store = PostgresApplicationStore(db)
    store.add_user(ADMIN, "synthetic-test-pass", "platform_admin")
    engineer = store.add_user(ENGINEER, "synthetic-test-pass", "ai_engineer")
    application = store.create_app(engineer, "IRT trial", None)
    _, key = store.create_key(application, "Synthetic trial")
    monkeypatch.setenv("ROUTER_URL", url)
    monkeypatch.setenv("ROUTER_MODE", "")
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", application.id)
    monkeypatch.setenv("GATEWAY_RATE_LIMIT_PER_MINUTE", "0")
    for vendor in ("OPENAI", "GEMINI", "ANTHROPIC", "DEEPSEEK", "DASHSCOPE"):
        monkeypatch.setenv(f"{vendor}_API_KEY", "synthetic-fixture")
    get_settings.cache_clear()
    calls = []
    state = SimpleNamespace(timeout=False, calls=calls, version=version, scope=scope)

    async def complete(*, model, **kwargs):
        calls.append(model)
        if state.timeout:
            from litellm import Timeout

            state.timeout = False
            raise Timeout(message="fixture timeout", model=model, llm_provider="openai")
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="fixture reply"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=12, completion_tokens=2, total_tokens=14),
        )

    monkeypatch.setattr("litellm.acompletion", complete)
    with open_postgres(db) as conn:
        # The isolated schema seeds unverified vendors. All completions here are synthetic.
        conn.execute("UPDATE providers SET verified_at = now() WHERE id LIKE 'irt_%'")
        conn.execute("UPDATE models SET verified_at = now() WHERE provider_id LIKE 'irt_%'")
        ids = [
            r["id"]
            for r in conn.execute("SELECT id, provider_id FROM models WHERE enabled ORDER BY id")
            if r["provider_id"].startswith("irt_") and (scope != "openai" or r["provider_id"] == "irt_openai")
        ]
    assert len(ids) == (3 if scope == "openai" else 12)
    with TestClient(app) as client:
        admin = login(client, ADMIN)
        state.client, state.dashboard = client, login(client, ENGINEER)
        state.gateway = {"Authorization": f"Bearer {key}"}
        draft = save_policy(
            client,
            admin,
            {
                "name": "Local IRT trial",
                "application_id": application.id,
                "smart_routing": {"allowed_model_ids": ids, "strategy": "balanced"},
                "constraints": {
                    "max_cost_per_request_usd": "0.1",
                    "max_latency_ms": 25000 if scope == "10s" else 60000,
                },
            },
        )
        response = client.post(
            f"/api/v1/admin/routing-policies/{draft['id']}/activate",
            headers=admin,
            json={"version": draft["version"], "confirm": True, "reason": "Check local IRT routing only"},
        )
        assert response.status_code == 200, response.text
        yield state


def submit(trial, text):
    response = send(trial, text)
    assert response.status_code == 200, response.text
    meta = response.json()["gateway_metadata"]
    assert meta["routing_reason"] == f"IRT router {trial.version}", meta
    trace = trace_for(trial, response)
    decision = trace["routing_decision"]
    assert decision["strategy"] == f"irt_router_{trial.version}:can_bang", decision
    assert decision["decision"]["source"] == "irt_router"
    assert decision["decision"]["candidate_count"] == (3 if trial.scope == "openai" else 12)
    assert decision["selected_model"] == meta["selected_model"]
    return decision, meta


@pytest.mark.parametrize(
    "trial",
    [("v4", "10s"), ("v4", "openai"), ("v3", "10s"), ("v5", "10s"), ("v5", "openai"), ("v6", "10s"), ("v6", "openai")],
    indirect=True,
)
def test_trial_gateway(trial):
    decision, meta = submit(trial, "2+ 2 = mấy")
    expected = (
        "gpt-6-2-sol" if trial.version == "v3" else "gpt-5-6-luna" if trial.scope == "openai" else "claude-haiku-5-5"
    )
    assert meta["actual_model"] == meta["selected_model"]
    assert meta["actual_model"].endswith(expected), meta
    assert len(trial.calls) == 1
    if trial.version in ("v4", "v5", "v6"):
        assert any("simple_arithmetic:" in r for r in decision["decision_reasons"])
        if trial.version in ("v5", "v6"):
            a, _ = submit(trial, "API là gì?")
            b, _ = submit(trial, "API là gì")
            assert a["selected_model"] == b["selected_model"]
            assert any("domain=ky_thuat task=knowledge_qa complexity=easy" in r for r in a["decision_reasons"])
            live, _ = submit(trial, "Giá vàng hôm nay là bao nhiêu?")
            assert any("capability=external_data" in r for r in live["decision_reasons"])
        hard, _ = submit(trial, "Chứng minh 2+2=4 từ các tiên đề Peano")
        assert not any("simple_arithmetic:" in r for r in hard["decision_reasons"])
        if trial.version == "v6":
            assert any("semantic_score=" in r for r in hard["decision_reasons"])
        trial.timeout = True
        chain, fallback = submit(trial, "2+ 2 = mấy")
        assert fallback["selected_model"] != fallback["actual_model"]
        assert fallback["actual_model"] == chain["fallback_models"][0]
        assert len(trial.calls) == (7 if trial.version in ("v5", "v6") else 4)


@pytest.mark.parametrize(
    "trial", [("v3", "default"), ("v4", "default"), ("v5", "default"), ("v6", "default")], indirect=True
)
def test_trial_replay(trial):
    rng = random.Random(135)
    counts = Counter()
    for op in "+-*":
        for suffix in ("", " = ?", " = mấy", " bằng bao nhiêu?"):
            for _ in range(10):
                _, meta = submit(trial, f"{rng.randint(1, 9)}{op}{rng.randint(1, 9)}{suffix}")
                assert meta["selected_model"] == meta["actual_model"]
                counts[meta["actual_model"]] += 1
    print(trial.version, counts)
    assert len(trial.calls) == 120
    if trial.version in ("v4", "v5", "v6"):
        assert counts["irt_openai-gpt-6-2-sol"] < 6


@pytest.mark.parametrize(
    "trial", [("v3", "default"), ("v4", "default"), ("v5", "default"), ("v6", "default")], indirect=True
)
def test_domain_replay(trial):
    path = Path(__file__).resolve().parents[2] / "router/training/v5/probes.json"
    choices = {}
    for text in json.loads(path.read_text(encoding="utf-8")):
        decision, meta = submit(trial, text)
        assert meta["selected_model"] == meta["actual_model"]
        choices[text] = meta["actual_model"]
        if trial.version in ("v5", "v6"):
            assert any("complexity=" in s and "risk=" in s for s in decision["decision_reasons"])
    print(trial.version, Counter(choices.values()))
    assert len(choices) == len(trial.calls) == 40
    if trial.version in ("v5", "v6"):
        for term in ("API", "SQL", "GDP", "BMI", "Hợp đồng"):
            assert choices[f"{term} là gì?"] == choices[f"{term} là gì"]

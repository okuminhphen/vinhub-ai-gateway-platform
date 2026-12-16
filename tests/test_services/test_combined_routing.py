import json
from contextlib import nullcontext
from hashlib import sha256
from types import SimpleNamespace

import httpx
import openai
import pytest

from eval import run_routing_eval
from eval.routing_suite import (
    CombinedScorer,
    RoutingSuite,
    cheapest_fixed,
    compare_live,
    review_queue,
    scoped_candidate,
    score_reference,
)
from src.core.config import Settings
from src.evaluation import live_execution as evaluation_live
from src.gateway import active_gateway
from src.gateway.adapters import litellm_provider
from src.gateway.prompt_classifier import load_classifier_prompt
from src.models.evaluation import EvaluationCase
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion
from src.policy.adapters import postgres_store as postgres_policy_store


@pytest.fixture
def qwen_eval_args(tmp_path):
    return [
        "--mode", "live", "--kind", "benchmark", "--pilot-domain", "cskh", "--pilot-dataset", "combined",
        "--dataset-id", "pilot_cskh", "--dataset-version", "dev_combined_v1", "--rubric-version", "combined_rules_v1",
        "--baseline-model-id", "gemini-3.6-flash", "--policy-id", "policy_example", "--policy-version", "policy_v1",
        "--app-id", "app_example", "--pilot-limit", "1", "--output-dir", str(tmp_path), "--router-mode", "llm",
    ]


def test_qwen_eval_requires_groq_key_before_database_access(qwen_eval_args, monkeypatch, capsys):
    monkeypatch.setenv("LIVE_DEMO_ENABLED", "false")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setattr("src.core.config.get_settings", lambda: Settings(_env_file=None, database_url="sqlite://"))
    assert run_routing_eval.main([*qwen_eval_args, "--classifier-provider", "groq"]) == 2
    assert "GROQ_API_KEY" in capsys.readouterr().err


def test_qwen_eval_rejects_groq_with_rules_only(qwen_eval_args, capsys):
    with pytest.raises(SystemExit, match="2"):
        run_routing_eval.main([*qwen_eval_args[:-1], "rules", "--classifier-provider", "groq"])
    assert "--router-mode llm" in capsys.readouterr().err


@pytest.mark.parametrize(("status_code", "prompt_version"), [(200, "v1"), (429, "v1"), (200, "v2"), (200, "v3")])
def test_combined_live_eval_uses_groq_classifier_and_records_its_cost(
    qwen_eval_args, monkeypatch, tmp_path, status_code, prompt_version,
):
    monkeypatch.setenv("LIVE_DEMO_ENABLED", "false")
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "app_example")
    monkeypatch.setenv("GROQ_API_KEY", "groq-fixture-key")
    monkeypatch.setenv("OPENAI_ORG_ID", "private-openai-org")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "private-openai-project")
    monkeypatch.setattr(
        "src.core.config.get_settings",
        lambda: Settings(_env_file=None, database_url="postgresql://fixture", openai_api_key="", gemini_api_key="fixture"),
    )
    monkeypatch.setattr("src.core.db.migrate", lambda _url: None)
    monkeypatch.setattr(
        "src.applications.adapters.postgres_store.PostgresApplicationStore.get_app",
        lambda _store, _app: SimpleNamespace(name="CSKH (Eval)", status="active"),
    )
    monkeypatch.setattr("src.observability.adapters.postgres_store.load_postgres_prices", lambda _url: ())
    monkeypatch.setattr(
        "src.observability.adapters.postgres_store.PostgresQualityStore.current_binding",
        lambda _store, _model: ("revision_v1", None),
    )
    models = [
        SimpleNamespace(id="model_cheap", model_name="gemini-3.5-flash-lite"),
        SimpleNamespace(id="model_strong", model_name="gemini-3.6-flash"),
    ]
    snapshot = SimpleNamespace(
        scope="application", application_id="app_example", config_hash="fixture",
        constraints=SimpleNamespace(max_latency_ms=20000), models=models, uncertain_difficulty="hard",
        on_exhausted="error", fallback_on=("timeout", "rate_limited"),
        rules=[SimpleNamespace(task_type="default", difficulty=difficulty, primary_model=mid, fallback_models=())
               for difficulty, mid in (("easy", "model_cheap"), ("medium", "model_cheap"), ("hard", "model_strong"))],
    )
    monkeypatch.setattr(
        postgres_policy_store, "read_candidate_snapshot", lambda *_: SimpleNamespace(version="policy_v1", snapshot=snapshot),
    )
    monkeypatch.setattr(postgres_policy_store, "policy_transaction", lambda _url: nullcontext(object()))
    monkeypatch.setattr("src.policy.catalog.CatalogService.for_store", lambda _store: object())
    monkeypatch.setattr("src.policy.service.PolicyService", lambda *_: SimpleNamespace(
        check_snapshot=lambda _snapshot: SimpleNamespace(valid=True),
    ))
    provider = SimpleNamespace(
        id="gemini", base_url=litellm_provider.GEMINI_ENDPOINT,
        secret_ref="GEMINI_API_KEY", status="active",
    )
    monkeypatch.setattr(active_gateway, "_catalog_bindings", lambda *_: [
        (provider, SimpleNamespace(id=model.id, enabled=True, capabilities={})) for model in models
    ])

    async def generate(_adapter, _model, _payload):
        return ProviderCompletion("fixture", usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30))

    monkeypatch.setattr(litellm_provider.LiteLLMProvider, "invoke", generate)
    sent = []

    def respond(request):
        sent.append(request)
        if status_code == 429:
            return httpx.Response(429, json={"error": {"message": "fixture rate limit"}})
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"task_type":"extraction","difficulty":"easy","confidence":0.95}'}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        })

    original_client = openai.AsyncOpenAI
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **kwargs: original_client(
        **kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
    ))
    executed_policies = []
    original_executor = evaluation_live.IsolatedGatewayExecutor

    def capture_executor(policy, *args, **kwargs):
        executed_policies.append(policy)
        return original_executor(policy, *args, **kwargs)

    monkeypatch.setattr(evaluation_live, "IsolatedGatewayExecutor", capture_executor)
    options = [*qwen_eval_args, "--classifier-provider", "groq"]
    if prompt_version != "v1":
        options.extend(["--classifier-prompt-version", prompt_version])
    assert run_routing_eval.main(options) == 0
    # Hồi quy chạy đúng loại lỗi được fallback của policy ứng viên (F01-07).
    policy, = executed_policies
    assert policy.fallback_on == frozenset({"timeout", "rate_limited"})
    request, = sent
    assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer groq-fixture-key"
    assert "OpenAI-Organization" not in request.headers and "OpenAI-Project" not in request.headers
    body = json.loads(request.content)
    assert body["model"] == "qwen/qwen3.8-27b"
    assert body["reasoning_effort"] == "none"
    assert body["response_format"]["json_schema"]["strict"] is True
    prompt = load_classifier_prompt(prompt_version)
    assert body["messages"][0]["content"] == prompt
    report = json.loads(next(tmp_path.glob("*/report.json")).read_text(encoding="utf-8"))
    config = json.loads(report["candidate"]["effective_config"])
    classifier_id = config["classifier_model_id"]
    assert config["classifier_provider"] == "groq"
    assert config["classifier_prompt_version"] == prompt_version
    assert config["classifier_prompt_sha256"] == sha256(prompt.encode()).hexdigest()
    assert any(price["model_id"] == classifier_id and price["input_usd_per_million"] == "0.80"
               and price["output_usd_per_million"] == "4.00" for price in report["price_snapshot"])
    rows = json.loads(next(tmp_path.glob("*/cases.json")).read_text(encoding="utf-8"))
    fixed = next(row for row in rows if row["strategy"] == "fixed_model")
    routed = next(row for row in rows if row["strategy"] == "intelligent_router")
    assert fixed["auxiliary_calls"] == []
    call, = routed["auxiliary_calls"]
    assert call["model_id"] == classifier_id
    if status_code == 200:
        assert call["status"] == "success"
        assert call["usage"]["total_tokens"] == 120
        assert call["estimated_cost_usd"] == "0.00016"
        assert routed["actual_model"] == "model_cheap"
    else:
        assert call["status"] == "error"
        assert call["usage"] is None
        assert routed["actual_model"] == "model_strong"


def test_combined_suite_preserves_domains_splits_and_deduplicates_edges():
    suite = RoutingSuite()
    assert len(suite.answers) == 150
    assert len(suite.classifier) == 131
    assert len(suite.edges) == 24
    assert suite.duplicates == 24
    for domain in ("it-helpdesk", "cskh"):
        dev = suite.payload(domain, "dev", "app_example")
        held = suite.payload(domain, "test", "app_example")
        assert (len(dev["cases"]), len(held["cases"])) == (131, 39)
        assert {row["lineage_group"] for row in dev["cases"]}.isdisjoint(
            row["lineage_group"] for row in held["cases"]
        )
        assert [json.loads(row["reference"]).get("grading") for row in dev["cases"][:3]] == [None, "reference", "rubric"]


def test_reference_scoring_respects_numbers_units_and_contradictions():
    assert score_reference("  PHẦN CỨNG. ", "phần cứng")
    assert score_reference("12.5%", "12,5 %")
    assert score_reference("450 000 đồng", "450.000đ")
    assert not score_reference("450.000 USB", "450.000đ")
    assert not score_reference("Không phải phần cứng", "phần cứng")


def test_review_is_bound_to_response_and_rubric():
    case = EvaluationCase.model_validate(RoutingSuite().payload("cskh", "dev", "app_example", 3)["cases"][-1])
    contract = json.loads(case.reference)
    response = "Một câu trả lời mẫu"
    queue = review_queue((case,), [{"case_id": case.case_id, "response": response, "quality": {"value": None}}])
    assert CombinedScorer(tuple(queue)).verdict(case.case_id, contract, response) is None
    queue[0]["criteria_passed"] = [True] * len(contract["criteria"])
    scorer = CombinedScorer(tuple(queue))
    assert scorer.verdict(case.case_id, contract, response) is True
    assert scorer.verdict(case.case_id, contract, "Phản hồi đã đổi") is None
    queue[0]["criteria_passed"][0] = False
    assert CombinedScorer(tuple(queue)).verdict(case.case_id, contract, response) is False


def test_draft_snapshot_isolated_to_exact_application():
    matching = SimpleNamespace(snapshot=SimpleNamespace(scope="application", application_id="it"))
    assert scoped_candidate(matching, "it") is matching
    assert scoped_candidate(matching, "cskh") is None
    assert scoped_candidate(None, "it") is None
    assert scoped_candidate(SimpleNamespace(snapshot=SimpleNamespace(scope="global", application_id=None)), "it") is None


def test_live_comparison_keeps_four_arms_and_uses_only_supported_cost_labels(tmp_path):
    for index, (role, strategy) in enumerate((("fixed-cheap", "rules"), ("fixed-strong", "llm")), 1):
        directory = tmp_path / role
        directory.mkdir()
        classifier = "classifier_test" if strategy == "llm" else None
        prices = [{"model_id": "cheap", "id": 1}]
        if classifier:
            prices.append({"model_id": classifier, "id": 2})
        report = {"run_id": role, "scope": ["app"], "dataset_hash": "same", "execution_settings": {}, "policy_id": "p",
                  "policy_version": "v1", "execution_mode": "live", "rubric_version": "combined_rules_v1",
                  "baseline": {"effective_config": json.dumps({"pilot_role": role})}, "price_snapshot": prices,
                  "candidate": {"effective_config": json.dumps({"f03_config_hash": "same", "router_mode": strategy,
                                                                 "classifier_model_id": classifier,
                                                                 "classifier_provider": "groq" if classifier else None})},
                  "results": [{"strategy": "fixed_model"}, {"strategy": "intelligent_router"}]}
        row = {"strategy": "fixed_model", "run_id": role, "case_id": "case", "repetition": 1, "input_hash": "same",
               "outcome": "success", "quality": {"value": 1}, "cost": {"value": str(index)}, "actual_model": role}
        (directory / "report.json").write_text(json.dumps(report), encoding="utf-8")
        (directory / "cases.json").write_text(json.dumps([row]), encoding="utf-8")
    report, labels = compare_live(tmp_path / "fixed-cheap", tmp_path / "fixed-strong")
    assert {row["strategy"] for row in report["results"]} == {"fixed-cheap", "fixed-strong", "rules-only", "llm-router"}
    llm = next(row for row in report["results"] if row["strategy"] == "llm-router")
    assert (llm["classifier_provider"], llm["classifier_model_id"]) == ("groq", "classifier_test")
    assert labels[0]["label_cheapest_correct_model"] == "fixed-cheap"
    assert cheapest_fixed(row, {**row, "cost": {"value": None}}) is None
    with pytest.raises(ValueError, match="all four arms"):
        compare_live(tmp_path / "fixed-cheap", tmp_path / "fixed-cheap")

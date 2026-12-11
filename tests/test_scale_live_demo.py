"""Paid demo request bounds and reporting without a live request."""

from contextlib import nullcontext
from decimal import Decimal

import httpx
import pytest

from eval import run_e2e_live_demo as demo
from eval.scale_bench_report import render_live_section


def test_demo_confirmation_required_before_opening_clients(monkeypatch):
    monkeypatch.setattr(demo.httpx, "Client", lambda **_: pytest.fail("network client opened"))
    with pytest.raises(SystemExit) as failure:
        demo.main([])
    assert failure.value.code == 2


@pytest.mark.parametrize(("gateway_status", "router_status", "message"), [
    (404, 200, "Gateway /ready trả HTTP 404"),
    (200, 503, "Router IRT /health trả HTTP 503"),
])
def test_preflight_http_failures_do_not_send_chat(gateway_status, router_status, message, monkeypatch, capsys):
    client = httpx.Client

    def respond(request):
        assert request.method == "GET"
        if request.url.path == "/ready":
            return httpx.Response(gateway_status)
        if request.url.path == "/health":
            return httpx.Response(router_status, json={"status": "ok", "order_cheap_to_expensive": ["alias"]})
        assert request.url.path == "/models"
        return httpx.Response(200, json={"models": [{"name": "alias", "api_model": "fixture"}]})

    monkeypatch.delenv("P135_GATEWAY_KEY", raising=False)
    monkeypatch.setenv("P135_DEMO_DATABASE_URL", "postgresql://localhost/p135_irt")
    monkeypatch.setattr(demo, "read_irt_catalog", lambda *_: {"irt_fixture": ("irt_openai", "fixture")})
    monkeypatch.setattr(demo.httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    assert demo.main(["--preflight-only", "--env-file", "nonexistent.env"]) == 2
    assert message in capsys.readouterr().err


def test_preflight_matches_api_names_and_sends_key_only_to_gateway(monkeypatch):
    catalog = {"irt_fixture": ("irt_openai", "fixture")}
    monkeypatch.setattr(demo, "read_irt_catalog", lambda *_: catalog)

    def verify(dsn, key, matched):
        assert key == "fixture-key" and matched == catalog
        return "app", set(matched)

    monkeypatch.setattr(demo, "verify_demo_application", verify)

    def respond(request):
        assert request.method == "GET"
        match request.url.path:
            case "/ready":
                assert "authorization" not in request.headers
                return httpx.Response(200)
            case "/health":
                assert "authorization" not in request.headers
                return httpx.Response(200, json={"status": "ok", "order_cheap_to_expensive": ["alias"]})
            case "/models":
                assert "authorization" not in request.headers
                return httpx.Response(200, json={"models": [{"name": "alias", "api_model": "fixture"}]})
            case "/v1/models":
                assert request.headers["authorization"] == "Bearer fixture-key"
                return httpx.Response(200, json={"data": [{"id": "irt_fixture"}]})
        pytest.fail(f"Unexpected path {request.url.path}")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert demo.preflight(client, "postgresql://localhost/p135_irt", "fixture-key",
                              "http://127.0.0.1:8010", "http://127.0.0.1:8090") == "app"


def test_demo_defaults_to_512_completion_tokens(tmp_path, monkeypatch):
    (tmp_path / "report.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("P135_GATEWAY_KEY", "fixture-key")
    monkeypatch.setenv("P135_DEMO_DATABASE_URL", "postgresql://localhost/p135")
    monkeypatch.setattr(demo, "preflight", lambda *_: "app")
    monkeypatch.setattr(demo.psycopg, "connect", lambda *_, **__: nullcontext())
    monkeypatch.setattr(demo.httpx, "Client", lambda **_: nullcontext())

    def run(*_, max_tokens, cap, **__):
        assert max_tokens == 512
        assert cap == Decimal("0.30")
        return 0

    monkeypatch.setattr(demo, "run_demo", run)
    assert demo.main(["--confirm-spend", "--output-dir", str(tmp_path)]) == 0


def test_budget_reserves_every_model_and_refuses_to_send_when_insufficient(tmp_path, monkeypatch):
    class NeverSend:
        def post(self, *args, **kwargs):
            pytest.fail("request sent above budget")

    monkeypatch.setattr(demo, "read_prices", lambda *args: [(Decimal("100"), Decimal("100"))] * 3)
    monkeypatch.setattr(demo, "write_report", lambda *args: None)
    report = {}
    assert demo.run_demo(
        NeverSend(), None, "app", report, tmp_path, count=10, max_tokens=512, cap=Decimal("0.20"),
    ) == 1
    assert report["live_demo"]["rows"] == []
    assert report["live_demo"]["status"] == "budget_limit"


def test_reports_selected_model_and_actual_fallback_separately():
    response = httpx.Response(200, headers={"x-request-id": "req_demo"}, json={
        "choices": [{"message": {"content": "x" * 120}}],
    })
    trace = {
        "routing_decision": {"strategy": "irt_router_v3:can_bang", "routing_latency_ms": 50},
        "selected_model_id": "chosen", "actual_model_id": "fallback", "model_ms": 130,
        "model_attempts": 2, "first_attempt_error": "OUTPUT_TOKEN_LIMIT",
        "cost_usd": Decimal("0.006"), "unknown_cost": False, "prompt_tokens": 30, "completion_tokens": 44,
    }
    row = demo.record_response(response, trace)
    assert (row["request_id"], row["selected_model"], row["actual_model"]) == ("req_demo", "chosen", "fallback")
    assert (row["mode"], row["router_ms"], row["model_ms"], row["cost_usd"]) == ("can_bang", 50, 130, "0.006")
    assert row["preview"] == "x" * 80
    assert demo.record_response(response, trace | {"unknown_cost": True})["cost_usd"] is None
    assert (row["model_attempts"], row["first_attempt_error"]) == (2, "OUTPUT_TOKEN_LIMIT")
    rendered = "\n".join(render_live_section({"live_demo": {"rows": [row], "total_usd": "0.006", "max_usd": "0.30"}}))
    assert "| 130 | 2 | OUTPUT_TOKEN_LIMIT | 30/44 |" in rendered


def test_missing_trace_halts_without_retry(tmp_path, monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(502, headers={"x-request-id": "req_failed"})

    monkeypatch.setattr(demo, "read_prices", lambda *args: [(Decimal("1"), Decimal("2"))])
    monkeypatch.setattr(demo, "read_trace", lambda *args: None)
    monkeypatch.setattr(demo, "write_report", lambda *args: None)
    report = {}
    with httpx.Client(base_url="http://127.0.0.1:8000", transport=httpx.MockTransport(respond)) as client:
        assert demo.run_demo(client, None, "app", report, tmp_path, count=10, max_tokens=128, cap=Decimal("0.30")) == 1
    assert len(calls) == 1
    assert report["live_demo"]["rows"][0]["request_id"] == "req_failed"
    assert report["live_demo"]["status"] == "not_irt"
    assert report["live_demo"]["rows"][0].get("cost_usd") is None


def test_demo_preflight_rejects_non_irt_policy(monkeypatch):
    from types import SimpleNamespace

    store = SimpleNamespace(
        resolve_key=lambda _: SimpleNamespace(application_id="app"),
        get_app=lambda _: SimpleNamespace(id="app", status="active", allow_external_egress=True),
    )
    monkeypatch.setattr(demo, "PostgresApplicationStore", lambda _: store)
    monkeypatch.setattr(demo, "read_active_snapshot", lambda *_: None)
    catalog = {"irt_fixture": ("irt_openai", "fixture")}
    with pytest.raises(demo.DemoError, match="Routing Policy"):
        demo.verify_demo_application("postgresql://localhost/p135", "fixture-key", catalog)
    objective = SimpleNamespace(allowed_model_ids=("legacy",), allowed_provider_ids=())
    policy = SimpleNamespace(snapshot=SimpleNamespace(smart_routing=objective))
    monkeypatch.setattr(demo, "read_active_snapshot", lambda *_: policy)
    with pytest.raises(demo.DemoError, match="Routing Policy"):
        demo.verify_demo_application("postgresql://localhost/p135", "fixture-key", catalog)
    objective.allowed_model_ids = ("irt_fixture",)
    assert demo.verify_demo_application("postgresql://localhost/p135", "fixture-key", catalog) == ("app", {"irt_fixture"})


def test_actual_cost_above_cap_is_recorded_and_stops(tmp_path, monkeypatch):
    import json

    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, headers={"x-request-id": "req_expensive"})

    monkeypatch.setattr(demo, "read_prices", lambda *_: [(Decimal("1"), Decimal("1"))])
    monkeypatch.setattr(demo, "read_trace", lambda *_: {
        "routing_decision": {"strategy": "irt_router_v3:can_bang:tau=0.5", "routing_latency_ms": 12},
        "selected_model_id": "chosen", "actual_model_id": "chosen", "model_ms": 130,
        "model_attempts": 1, "first_attempt_error": None,
        "cost_usd": Decimal("0.31"), "unknown_cost": False, "prompt_tokens": 30, "completion_tokens": 44,
    })
    report = {}
    monkeypatch.setattr(
        demo, "write_report", lambda doc, output: (output / "report.json").write_text(json.dumps(doc)),
    )
    with httpx.Client(base_url="http://127.0.0.1:8000", transport=httpx.MockTransport(respond)) as client:
        assert demo.run_demo(client, None, "app", report, tmp_path, count=10, max_tokens=128, cap=Decimal("0.30")) == 1
    assert len(calls) == 1
    saved = json.loads((tmp_path / "report.json").read_text())["live_demo"]
    assert (saved["total_usd"], saved["status"]) == ("0.31", "budget_exceeded")
    assert saved["rows"][0]["mode"] == "can_bang"


@pytest.mark.parametrize(("strategy", "sent", "status"), [
    ("jev:balanced", 1, "not_irt"),
    ("irt_router:router_unavailable", 1, "not_irt"),
    ("irt_router_v3:router_unavailable", 1, "not_irt"),
    ("irt_router_v3:can_bang", 10, "complete"),
])
def test_paid_demo_stops_on_first_non_irt_trace(strategy, sent, status, tmp_path, monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, headers={"x-request-id": f"req_{len(calls)}"})

    monkeypatch.setattr(demo, "read_prices", lambda *_: [(Decimal("1"), Decimal("1"))])
    monkeypatch.setattr(demo, "read_trace", lambda *_: {
        "routing_decision": {"strategy": strategy}, "selected_model_id": "chosen", "actual_model_id": "chosen",
        "model_ms": 12, "model_attempts": 1, "first_attempt_error": None, "cost_usd": Decimal("0.002"),
        "unknown_cost": False, "prompt_tokens": 20, "completion_tokens": 10,
    })
    monkeypatch.setattr(demo, "write_report", lambda *_: None)
    report = {}
    with httpx.Client(base_url="http://127.0.0.1:8010", transport=httpx.MockTransport(respond)) as client:
        result = demo.run_demo(client, None, "app", report, tmp_path, count=10, max_tokens=512, cap=Decimal("0.30"))
    assert result == (0 if status == "complete" else 1)
    assert len(calls) == len(report["live_demo"]["rows"]) == sent
    assert report["live_demo"]["status"] == status
    assert Decimal(report["live_demo"]["total_usd"]) == Decimal("0.002") * sent
    if status == "not_irt":
        assert report["live_demo"]["rows"][0]["status"] == "not_irt"

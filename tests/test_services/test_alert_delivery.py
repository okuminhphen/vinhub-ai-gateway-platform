import httpx

from src.observability.alert_delivery import Outcome, slack_delivery


def test_slack_rate_limit_keeps_provider_retry_window(monkeypatch):
    class Client:
        def __init__(self, **options):
            assert not options["follow_redirects"]

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def post(self, *_args, **_kwargs):
            return httpx.Response(429, headers={"Retry-After": "123"})

    monkeypatch.setattr(httpx, "Client", Client)
    assert slack_delivery("https://hooks.slack.com/services/fixture", "metadata") == Outcome(
        "retry_wait", "RATE_LIMITED", 123,
    )


def test_slack_rejects_unapproved_host_without_connecting(monkeypatch):
    def denied(**_):
        raise AssertionError("client should not connect")

    monkeypatch.setattr(httpx, "Client", denied)
    assert slack_delivery("https://hooks.slack.com.example.test/services/fixture", "metadata") == Outcome(
        "failed", "INVALID_DESTINATION",
    )


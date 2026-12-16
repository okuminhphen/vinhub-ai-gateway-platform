from types import SimpleNamespace

from eval.provider_rate_limit import quota_exhausted, rate_limit_details
from eval.run_clean_benchmark import GENERATORS, OpenAIChatProvider, _live_provider


def test_rate_limit_records_only_code_type_and_retry_after():
    error = RuntimeError("Provider returned confidential text")
    error.status_code = 429
    error.body = {"error": {"code": "insufficient_quota", "type": "insufficient_quota", "message": "private"}}
    error.response = SimpleNamespace(headers={"Retry-After": "50"})
    details = rate_limit_details(error)
    assert details == {"code": "insufficient_quota", "type": "insufficient_quota", "retry_after_seconds": 50}
    assert quota_exhausted(details)


def test_luna_and_gpt54_share_chat_adapter(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    from src.core.config import get_settings

    get_settings.cache_clear()
    try:
        assert isinstance(_live_provider(GENERATORS["gpt6_luna"]), OpenAIChatProvider)
        assert isinstance(_live_provider(GENERATORS["gpt54"]), OpenAIChatProvider)
    finally:
        get_settings.cache_clear()

import logging

import pytest
from pydantic import ValidationError

from src.core.config import Settings, log_gateway_public_base_url_status


def test_agent_max_iterations_default_matches_env_example():
    assert Settings(_env_file=None).agent_max_iterations == 8


def test_env_example_value_is_accepted(monkeypatch):
    monkeypatch.setenv("AGENT_MAX_ITERATIONS", "8")
    assert Settings(_env_file=None).agent_max_iterations == 8


def test_local_infrastructure_urls_are_loaded_from_dotenv(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    database_url = "postgresql://p135:fixture@127.0.0.1:15432/p135"
    redis_url = "redis://127.0.0.1:16379/0"
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"DATABASE_URL={database_url}\nREDIS_URL={redis_url}\n", encoding="utf-8")

    settings = Settings(_env_file=dotenv)

    assert settings.database_url == database_url
    assert settings.redis_url == redis_url


# ---- F02-05: GATEWAY_PUBLIC_BASE_URL ----


def test_gateway_public_base_url_defaults_to_empty(monkeypatch):
    monkeypatch.delenv("GATEWAY_PUBLIC_BASE_URL", raising=False)
    assert Settings(_env_file=None).gateway_public_base_url == ""


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://gw.example.test/", "https://gw.example.test"),
        ("  https://gw.example.test:8443  ", "https://gw.example.test:8443"),
        ("http://localhost:8000", "http://localhost:8000"),
    ],
)
def test_gateway_public_base_url_is_normalized(raw, expected):
    assert Settings(_env_file=None, gateway_public_base_url=raw).gateway_public_base_url == expected


@pytest.mark.parametrize(
    "raw",
    [
        "gw.example.test",
        "ftp://gw.example.test",
        "https://",
        "https://gw.example.test/api",
        "https://gw.example.test?x=1",
        "https://gw.example.test#frag",
        "not a url",
    ],
)
def test_gateway_public_base_url_rejects_malformed_values(raw):
    with pytest.raises(ValidationError, match="GATEWAY_PUBLIC_BASE_URL"):
        Settings(_env_file=None, gateway_public_base_url=raw)


def test_gateway_public_base_url_production_requires_https():
    with pytest.raises(ValidationError, match="GATEWAY_PUBLIC_BASE_URL"):
        Settings(_env_file=None, app_env="production", gateway_public_base_url="http://gw.example.test")


def test_gateway_public_base_url_production_accepts_https():
    settings = Settings(_env_file=None, app_env="production", gateway_public_base_url="https://gw.example.test")
    assert settings.gateway_public_base_url == "https://gw.example.test"


def test_gateway_public_base_url_loaded_from_env(monkeypatch):
    monkeypatch.setenv("GATEWAY_PUBLIC_BASE_URL", "https://gw.example.test/")
    assert Settings(_env_file=None).gateway_public_base_url == "https://gw.example.test"


def test_production_without_public_base_url_logs_warning(caplog):
    settings = Settings(_env_file=None, app_env="production", gateway_public_base_url="")
    with caplog.at_level(logging.WARNING, logger="src.core.config"):
        log_gateway_public_base_url_status(settings)
    assert "GATEWAY_PUBLIC_BASE_URL" in caplog.text


@pytest.mark.parametrize(("env", "url"), [("development", ""), ("production", "https://gw.example.test")])
def test_public_base_url_warning_only_for_production_without_value(caplog, env, url):
    settings = Settings(_env_file=None, app_env=env, gateway_public_base_url=url)
    with caplog.at_level(logging.WARNING, logger="src.core.config"):
        log_gateway_public_base_url_status(settings)
    assert "GATEWAY_PUBLIC_BASE_URL" not in caplog.text

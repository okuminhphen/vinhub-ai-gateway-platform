from src.config import Settings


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

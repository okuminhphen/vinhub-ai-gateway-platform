import logging
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

_PUBLIC_BASE_URL_ENV = "GATEWAY_PUBLIC_BASE_URL"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_name: str = "VinHub"
    app_env: Literal["development", "production", "test"] = "development"
    app_port: int = Field(default=8000, ge=1, le=65535)
    app_host: str = "127.0.0.1"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    cors_origins: str = "http://localhost:3000"
    # F02-05: origin công khai của Gateway (vd https://gateway.example.com) cho mẫu tích hợp.
    # Để trống thì mẫu suy ra URL từ request, đủ cho môi trường local.
    gateway_public_base_url: str = ""

    # LLM — cascade router: mỗi task type một model (bài học cost-management:
    # không đốt model mạnh cho việc classify). Judge PHẢI khác model generator
    # để tránh self-preference bias (bài học team 002 — eval judge riêng).
    openai_api_key: str = Field(default="", repr=False)
    gemini_api_key: str = Field(default="", repr=False)
    groq_api_key: str = Field(default="", repr=False)
    # Hãng của các model router IRT v3 chọn được (gọi thẳng API từng hãng, mỗi hãng một key).
    anthropic_api_key: str = Field(default="", repr=False)
    deepseek_api_key: str = Field(default="", repr=False)
    dashscope_api_key: str = Field(default="", repr=False)
    # Router IRT v3 (dịch vụ HTTP riêng, thư mục router/): bộ chọn model cho request model="auto".
    router_url: str = "http://127.0.0.1:8090"
    # Chế độ router khi policy không nói rõ (rỗng: suy từ chiến lược policy, mặc định can_bang).
    router_mode: str = ""
    router_timeout_ms: int = Field(default=2000, ge=100, le=30000)
    # Model dùng khi router lỗi: model id trong catalog hoặc tên API (models.model_name).
    router_default_model: str = ""
    # Đọc lại sổ model của router (GET /health, /models) sau chừng này giây: model mới tự xuất hiện.
    router_catalog_ttl_s: float = Field(default=60.0, ge=0, le=3600)
    # Jev (cũ, không còn dùng để định tuyến; giữ để đọc cấu hình cũ).
    typesafe_api_key: str = Field(default="", repr=False)
    openrouter_api_key: str = Field(default="", repr=False)
    jev_provider: Literal["typesafe", "openrouter"] = "typesafe"
    jev_base_url: str = "https://api.typesafe.ai/v1/systemone"
    jev_model: str = "jev-1.14.0"
    jev_timeout_ms: int = Field(default=5000, ge=500, le=30000)
    jev_max_retries: int = Field(default=1, ge=0, le=3)
    jev_max_choices: int = Field(default=12, ge=2, le=255)
    provider_credential_encryption_key: str = Field(default="", repr=False)
    model_name: str = "gpt-4o"  # legacy alias cho model_generate
    model_classify: str = "gpt-4o-mini"  # cheap: classify / route / quyết định tool
    model_generate: str = "gpt-4o"  # strong: sinh câu trả lời cuối
    model_judge: str = "gpt-4o-mini"  # judge: khác model_generate mặc định
    llm_temperature: float = Field(default=0.7, ge=0.0, le=2.0)

    # Agent loop — escape hatch chống loop vô hạn (bài học team 011:
    # luôn phải có một đường tới END dù LLM cứ đòi gọi tool mãi)
    agent_max_iterations: int = Field(default=8, ge=1, le=50)

    # Infrastructure URLs can contain credentials.
    database_url: str = Field(default="sqlite:///./data/app.db", repr=False)
    trace_async_enabled: bool = False
    trace_spool_path: str = "/app/data/trace_spool.jsonl"
    trace_flush_interval_s: float = Field(default=5, gt=0)
    trace_flush_batch_size: int = Field(default=500, gt=0)
    policy_cache_ttl_s: int = Field(default=0, ge=0)
    policy_stale_max_s: int = Field(default=60, ge=0)
    observability_metrics_cache_ttl_s: int = Field(default=15, ge=0)
    redis_url: str | None = Field(default=None, repr=False)

    # Pool PostgreSQL của tiến trình API. 0 để tắt: mỗi truy vấn mở một kết nối riêng.
    # Khi chạy nhiều bản backend: số bản × DATABASE_POOL_MAX_SIZE phải nhỏ hơn max_connections của PostgreSQL.
    database_pool_max_size: int = Field(default=0, ge=0, le=200)
    database_pool_min_size: int = Field(default=1, ge=0, le=200)
    # Thời gian tối đa một request chờ mượn kết nối trước khi nhận 503.
    database_pool_timeout_seconds: float = Field(default=5.0, gt=0, le=60)

    # F02 auth - access token cho Dashboard (dat AUTH_SECRET that trong .env)
    auth_secret: str = Field(default="dev-insecure-secret-change-me", repr=False)
    auth_token_ttl_minutes: int = Field(default=60, ge=1, le=1440)
    # Token nội bộ giữa Gateway, FastAPI và router (src/services/internal_auth.py). Production bắt buộc cả hai.
    # Khóa riêng của tiến trình này, dạng kid:base64url.
    internal_auth_signing_key: str = Field(default="", repr=False)
    # Khóa công khai của các bên được gọi /internal/, cách nhau bằng dấu phẩy.
    internal_auth_public_keys: str = ""
    # Tai khoan test nhanh qua .env (dung song song voi user trong store/DB o ca local va production)
    auth_admin_email: str | None = None
    auth_admin_password: str | None = Field(default=None, repr=False)
    auth_engineer_email: str | None = None
    auth_engineer_password: str | None = Field(default=None, repr=False)
    # Chống dò mật khẩu ở POST /auth/login. Số lượt mỗi phút theo IP và theo email; 0 để tắt.
    auth_login_per_ip_per_minute: int = Field(default=20, ge=0)
    auth_login_per_email_per_minute: int = Field(default=10, ge=0)
    # Khoá tạm một email sau N lần sai liên tiếp trong M phút; N = 0 để tắt.
    auth_lockout_failures: int = Field(default=5, ge=0)
    auth_lockout_minutes: int = Field(default=15, ge=1, le=1440)
    # Chỉ bật khi backend đứng sau reverse proxy tin cậy ghi đè X-Forwarded-For.
    auth_trust_forwarded_for: bool = False

    # Gateway API: số request chat completion tối đa mỗi phút cho một ứng dụng; 0 để tắt.
    gateway_rate_limit_per_minute: int = Field(default=60, ge=0)
    # F02: quyền egress mặc định khi tạo ứng dụng mới (mặc định False theo nguyên tắc fail-closed).
    f02_default_external_egress: bool = False
    # F03: báo khi cấu hình runtime khác bằng chứng hồi quy của policy active. Không chặn request.
    f03_runtime_drift_mode: Literal["warn", "off"] = "warn"

    # Live experiments are disabled until the application is explicitly opted in.
    f05_routing_experiment_live_apps: str = ""

    # Vector Store
    chroma_persist_dir: str = "./data/chroma"

    @field_validator("gateway_public_base_url", mode="before")
    @classmethod
    def _normalize_gateway_public_base_url(cls, value: object) -> object:
        if value is None:
            return ""
        if not isinstance(value, str):
            return value
        value = value.strip().rstrip("/")
        if not value:
            return ""
        try:
            parts = urlsplit(value)
            parts.port  # noqa: B018 - cổng sai định dạng ném ValueError
        except ValueError:
            parts = None
        if (
            parts is None
            or parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.path
            or parts.query
            or parts.fragment
            or "?" in value
            or "#" in value
            or parts.username is not None
        ):
            raise ValueError(
                f"{_PUBLIC_BASE_URL_ENV} phải là origin http(s) có host, không có path, query hay fragment "
                "(ví dụ https://gateway.example.com)"
            )
        return value

    @model_validator(mode="after")
    def _production_gateway_public_base_url_is_https(self) -> "Settings":
        url = self.gateway_public_base_url
        if self.app_env == "production" and url and urlsplit(url).scheme != "https":
            raise ValueError(f"{_PUBLIC_BASE_URL_ENV} phải dùng https khi APP_ENV=production")
        return self


def log_gateway_public_base_url_status(settings: Settings) -> None:
    """Cảnh báo lúc khởi động khi production chưa đặt URL công khai cho mẫu tích hợp (F02-05)."""
    if settings.app_env == "production" and not settings.gateway_public_base_url:
        logger.warning(
            "%s chưa đặt: mẫu tích hợp F02-05 sẽ suy ra URL Gateway từ request "
            "(có thể là IP hoặc http phía sau reverse proxy)",
            _PUBLIC_BASE_URL_ENV,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()

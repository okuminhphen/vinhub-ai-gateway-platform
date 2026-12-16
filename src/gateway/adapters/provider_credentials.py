"""Resolve F03 credentials from a verified provider binding.

`PROVIDER_CREDENTIAL_ENCRYPTION_KEY` nhận một hoặc nhiều Fernet key, cách nhau bằng dấu phẩy.
Key đầu tiên mã hoá dữ liệu mới; mọi key trong danh sách đều giải mã được (MultiFernet). Xoay khoá:
thêm key mới vào đầu danh sách, chạy `python -m src.manage_credentials re-encrypt`, rồi bỏ key cũ.
"""

import re
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from src.core.config import Settings, get_settings
from src.core.db import is_postgres, open_postgres
from src.models.policy import Provider
from src.policy.store import PolicyError


def managed_reference(ref: str) -> bool:
    return re.fullmatch(r"credential_[0-9a-f]{32}", ref) is not None


def credential_cipher(settings: Settings) -> MultiFernet | None:
    """None khi chưa cấu hình hoặc có key không hợp lệ: không mã hoá bằng cấu hình sai."""
    keys = [key.strip() for key in settings.provider_credential_encryption_key.split(",") if key.strip()]
    if not keys:
        return None
    try:
        return MultiFernet([Fernet(key.encode("ascii")) for key in keys])
    except (ValueError, UnicodeError):
        return None


_cipher = credential_cipher


def new_credential() -> tuple[str, MultiFernet]:
    settings = get_settings()
    cipher = _cipher(settings)
    if not is_postgres(settings.database_url) or cipher is None:
        raise PolicyError(503, "PROVIDER_CREDENTIAL_STORAGE_UNAVAILABLE",
                          "Backend chưa cấu hình kho API key cho provider.", {"field": "api_key"})
    return f"credential_{uuid4().hex}", cipher


def seal_key(provider: Provider, key: str, cipher: Fernet | MultiFernet) -> bytes:
    return cipher.encrypt((provider.id + ":" + provider.secret_ref + ":" + key).encode("utf-8"))


def resolve_provider_key(provider: Provider, settings: Settings) -> str:
    if not managed_reference(provider.secret_ref):
        return {"OPENAI_API_KEY": settings.openai_api_key, "GEMINI_API_KEY": settings.gemini_api_key,
                "GROQ_API_KEY": settings.groq_api_key, "ANTHROPIC_API_KEY": settings.anthropic_api_key,
                "DEEPSEEK_API_KEY": settings.deepseek_api_key,
                "DASHSCOPE_API_KEY": settings.dashscope_api_key}.get(provider.secret_ref, "").strip()
    cipher = _cipher(settings)
    if cipher is None or not is_postgres(settings.database_url):
        return ""
    with open_postgres(settings.database_url) as conn:
        row = conn.execute(
            "SELECT ciphertext FROM provider_credentials WHERE ref=%s AND provider_id=%s",
            (provider.secret_ref, provider.id),
        ).fetchone()
    if row is None:
        return ""
    try:
        plaintext = cipher.decrypt(row["ciphertext"]).decode("utf-8")
    except (InvalidToken, UnicodeError):
        return ""
    marker = provider.id + ":" + provider.secret_ref + ":"
    return plaintext.removeprefix(marker) if plaintext.startswith(marker) else ""

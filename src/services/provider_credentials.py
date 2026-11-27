"""Resolve F03 credentials from a verified provider binding."""

import re
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken

from src.config import Settings, get_settings
from src.db import is_postgres, open_postgres
from src.models.policy import Provider
from src.services.policy_store import PolicyError


def managed_reference(ref: str) -> bool:
    return re.fullmatch(r"credential_[0-9a-f]{32}", ref) is not None


def _cipher(settings: Settings) -> Fernet | None:
    try:
        return Fernet(settings.provider_credential_encryption_key.strip().encode("ascii"))
    except ValueError:
        return None


def new_credential() -> tuple[str, Fernet]:
    settings = get_settings()
    cipher = _cipher(settings)
    if not is_postgres(settings.database_url) or cipher is None:
        raise PolicyError(503, "PROVIDER_CREDENTIAL_STORAGE_UNAVAILABLE",
                          "Backend chưa cấu hình kho API key cho provider.", {"field": "api_key"})
    return f"credential_{uuid4().hex}", cipher


def seal_key(provider: Provider, key: str, cipher: Fernet) -> bytes:
    return cipher.encrypt((provider.id + ":" + provider.secret_ref + ":" + key).encode("utf-8"))


def resolve_provider_key(provider: Provider, settings: Settings) -> str:
    if not managed_reference(provider.secret_ref):
        return {"OPENAI_API_KEY": settings.openai_api_key, "GEMINI_API_KEY": settings.gemini_api_key,
                "GROQ_API_KEY": settings.groq_api_key}.get(provider.secret_ref, "").strip()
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

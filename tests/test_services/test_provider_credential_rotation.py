"""F03 — xoay PROVIDER_CREDENTIAL_ENCRYPTION_KEY bằng MultiFernet."""

from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet, InvalidToken

from src.gateway.adapters.provider_credentials import credential_cipher


def _settings(value: str):
    return SimpleNamespace(provider_credential_encryption_key=value)


def test_new_first_key_encrypts_and_every_listed_key_decrypts():
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    sealed_with_old = credential_cipher(_settings(old)).encrypt(b"synthetic-provider-key")

    rotating = credential_cipher(_settings(f" {new} , {old} "))
    assert rotating.decrypt(sealed_with_old) == b"synthetic-provider-key"
    rotated = rotating.rotate(sealed_with_old)
    assert Fernet(new.encode()).decrypt(rotated) == b"synthetic-provider-key"
    with pytest.raises(InvalidToken):
        Fernet(old.encode()).decrypt(rotated)
    assert credential_cipher(_settings(new)).decrypt(rotated) == b"synthetic-provider-key"


@pytest.mark.parametrize("value", ["", " , ", "not-a-fernet-key", f"{Fernet.generate_key().decode()},broken"])
def test_missing_or_invalid_keys_disable_the_credential_store(value):
    assert credential_cipher(_settings(value)) is None

"""Re-encrypt every stored provider credential with the first key of PROVIDER_CREDENTIAL_ENCRYPTION_KEY.

Rotation:
    1. Generate a key:  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    2. Put it FIRST:    PROVIDER_CREDENTIAL_ENCRYPTION_KEY=<new>,<old>   and restart the backend
    3. Re-encrypt:      python -m src.manage_credentials re-encrypt
    4. Drop the old key from the list and restart again.

`check` reports how many rows the configured keys can decrypt, without changing anything.
Plaintext keys are never printed.
"""

from argparse import ArgumentParser, RawDescriptionHelpFormatter

from cryptography.fernet import InvalidToken, MultiFernet
from psycopg import Error

from src.core.config import get_settings
from src.core.db import is_postgres, migrate, open_postgres
from src.gateway.adapters.provider_credentials import credential_cipher


def reencrypt(url: str, cipher: MultiFernet, *, write: bool) -> tuple[int, int]:
    """Trả (số dòng đọc được, số dòng không giải mã được). Chỉ ghi khi write=True, trong một giao dịch."""
    ok = failed = 0
    with open_postgres(url) as conn:
        rows = conn.execute("SELECT ref, ciphertext FROM provider_credentials ORDER BY ref FOR UPDATE").fetchall()
        for row in rows:
            try:
                rotated = cipher.rotate(bytes(row["ciphertext"]))
            except InvalidToken:
                failed += 1
                continue
            ok += 1
            if write:
                conn.execute("UPDATE provider_credentials SET ciphertext = %s WHERE ref = %s", (rotated, row["ref"]))
        if failed and write:
            # Không ghi nửa chừng: giữ nguyên mọi dòng để người vận hành thêm key cũ còn thiếu rồi chạy lại.
            conn.rollback()
    return ok, failed


def main(argv: list[str] | None = None) -> None:
    parser = ArgumentParser(description=__doc__, formatter_class=RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("check", "re-encrypt"))
    args = parser.parse_args(argv)
    settings = get_settings()
    if not is_postgres(settings.database_url):
        parser.error("Set DATABASE_URL to a PostgreSQL connection URL")
    cipher = credential_cipher(settings)
    if cipher is None:
        parser.error("PROVIDER_CREDENTIAL_ENCRYPTION_KEY is missing or contains an invalid Fernet key")
    try:
        migrate(settings.database_url)
        ok, failed = reencrypt(settings.database_url, cipher, write=args.command == "re-encrypt")
    except Error:
        parser.error("Could not read provider credentials from PostgreSQL")
    if failed:
        parser.exit(1, f"{failed} credential(s) cannot be decrypted with the configured keys; nothing was changed\n")
    verb = "re-encrypted with the first key" if args.command == "re-encrypt" else "readable"
    print(f"{ok} provider credential(s) {verb}")


if __name__ == "__main__":
    main()

"""Provision an F02 account without passing plaintext passwords in command arguments."""

from argparse import ArgumentParser
from getpass import getpass

from psycopg import Error
from psycopg.errors import UniqueViolation

from src.config import get_settings
from src.db import is_postgres, migrate
from src.services.postgres_applications import PostgresApplicationStore


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", choices=("platform_admin", "ai_engineer"), required=True)
    args = parser.parse_args()
    url = get_settings().database_url
    if not is_postgres(url):
        parser.error("Set DATABASE_URL to a PostgreSQL connection URL")
    if not args.email.strip():
        parser.error("Email must not be blank")
    password = getpass("Password: ")
    if len(password) < 12 or password != getpass("Repeat password: "):
        parser.error("Passwords must match and contain at least 12 characters")

    try:
        migrate(url)
        PostgresApplicationStore(url).add_user(args.email, password, args.role)
    except UniqueViolation:
        parser.error("An account already exists for this email")
    except Error:
        parser.error("Could not provision the account in PostgreSQL")
    print("F02 account created")


if __name__ == "__main__":
    main()

"""Manage F02 accounts in PostgreSQL. Passwords are read from the terminal, never from arguments.

    python -m src.manage_user create --email admin@example.org --role platform_admin
    python -m src.manage_user change-password --email admin@example.org
    python -m src.manage_user disable --email user@example.org          # block login, revoke sessions
    python -m src.manage_user enable --email user@example.org
    python -m src.manage_user revoke-sessions --email user@example.org  # sign out every device

`--email ... --role ...` without a command still means `create`.
"""

import sys
from argparse import ArgumentParser, RawDescriptionHelpFormatter
from getpass import getpass

from psycopg import Error
from psycopg.errors import UniqueViolation

from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.applications.audit import audit_event
from src.core.config import get_settings
from src.core.db import is_postgres, migrate

COMMANDS = ("create", "change-password", "disable", "enable", "revoke-sessions")


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(description=__doc__, formatter_class=RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="Create an account")
    create.add_argument("--email", required=True)
    create.add_argument("--role", choices=("platform_admin", "ai_engineer"), required=True)
    for name, text in (
        ("change-password", "Set a new password and revoke every session"),
        ("disable", "Block login and revoke every session"),
        ("enable", "Allow login again"),
        ("revoke-sessions", "Revoke every access token of the account"),
    ):
        commands.add_parser(name, help=text).add_argument("--email", required=True)
    return parser


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in COMMANDS and argv[0] not in {"-h", "--help"}:
        argv.insert(0, "create")
    parser = build_parser()
    args = parser.parse_args(argv)
    url = get_settings().database_url
    if not is_postgres(url):
        parser.error("Set DATABASE_URL to a PostgreSQL connection URL")
    if not args.email.strip():
        parser.error("Email must not be blank")

    if args.command in {"create", "change-password"}:
        password = getpass("Password: ")
        if len(password) < 12 or password != getpass("Repeat password: "):
            parser.error("Passwords must match and contain at least 12 characters")

    try:
        migrate(url)
        store = PostgresApplicationStore(url)
        if args.command == "create":
            store.add_user(args.email, password, args.role)
            print("F02 account created")
            return
        user = store.find_user_by_email(args.email)
        if user is None:
            parser.error("No account exists for this email")
        if args.command == "change-password":
            event = audit_event(None, "user.change_password", "user", user.id)
            if not store.change_password(user.id, password, event):
                parser.error("No account exists for this email")
            print("F02 password changed and sessions revoked")
        elif args.command == "revoke-sessions":
            store.revoke_sessions(user.id)
            store.record_audit(audit_event(None, "user.revoke_sessions", "user", user.id))
            print("F02 sessions revoked")
        else:
            status = "disabled" if args.command == "disable" else "active"
            store.set_user_status(user.id, status)
            store.record_audit(audit_event(None, f"user.{'disable' if status == 'disabled' else 'enable'}", "user", user.id))
            print(f"F02 account {'disabled' if status == 'disabled' else 'enabled'}; existing sessions revoked")
    except UniqueViolation:
        parser.error("An account already exists for this email")
    except Error:
        parser.error("Could not update the account in PostgreSQL")


if __name__ == "__main__":
    main()

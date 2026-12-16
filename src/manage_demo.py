"""Seed the app-scoped development catalog after F02 account/app provisioning."""

from argparse import ArgumentParser

from psycopg import Error

from src.core.config import get_settings
from src.core.db import is_postgres, migrate
from src.gateway.live_demo import LiveDemoSettings
from src.policy.local_catalog import seed_demo_catalog


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--admin-email", required=True)
    parser.add_argument("--with-gemini", action="store_true", help="Seed the optional Gemini fallback")
    args = parser.parse_args()
    settings, config = get_settings(), LiveDemoSettings()
    if settings.app_env != "development" or not is_postgres(settings.database_url):
        parser.error("Use development mode with PostgreSQL")
    if not config.app_id or config.price_in <= 0 or config.price_out <= 0:
        parser.error("Configure LIVE_DEMO_APP_ID and both confirmed model prices")
    try:
        migrate(settings.database_url)
        version = seed_demo_catalog(
            settings.database_url, config, args.admin_email,
            include_gemini=args.with_gemini or bool(settings.gemini_api_key.strip()),
        )
    except (Error, ValueError):
        parser.error("Could not seed the local catalog; check Admin, application and database configuration")
    print(f"Local demo catalog ready: {version}")


if __name__ == "__main__":
    main()

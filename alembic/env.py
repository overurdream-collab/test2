"""Migration environment. Database URL is supplied from local MCIAS settings."""
from logging.config import fileConfig
from alembic import context
from sqlalchemy import create_engine, pool
from mcias.config import Settings
import os

class _MigrationSettings(Settings):
    # Test-only jobs need not set a runtime URL. Keep .env precedence from Settings.
    database_url: str = ""


def migration_database_url():
    test_url = os.environ.get("MCIAS_TEST_DATABASE_URL")
    if not test_url:
        return Settings().database_url
    settings = _MigrationSettings()
    if settings.environment.strip().lower() == "production":
        raise ValueError("ALEMBIC_TEST_OVERRIDE_IN_PRODUCTION")
    if settings.database_url and settings.database_url != test_url:
        raise ValueError("ALEMBIC_AMBIGUOUS_DATABASE_TARGET")
    return test_url
from mcias.models import Base
config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name, disable_existing_loggers=False)
target_metadata = Base.metadata

def run_migrations_offline():
    context.configure(url=migration_database_url(), target_metadata=target_metadata, literal_binds=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()

def run_migrations_online():
    engine = create_engine(migration_database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

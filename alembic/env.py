from __future__ import annotations

from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

from trader.config import get_settings
from trader.persistence import models  # noqa: F401
from trader.persistence.db import Base, ensure_database_exists

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Alembic does not load .env by itself. Use the same Settings object as the app
# so DATABASE_URL from .env / the process environment is honored.
db_url = get_settings().database_url
# ConfigParser interpolates '%'; escape so URLs/passwords containing % still work.
config.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

if db_url.startswith("sqlite:///"):
    p = db_url.replace("sqlite:///", "", 1)
    if p and p != ":memory:":
        Path(p).parent.mkdir(parents=True, exist_ok=True)
else:
    ensure_database_exists(db_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

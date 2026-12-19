from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import Connection

from app import models
from app.core.config import Settings
from app.core.database import UTCDateTime, build_engine

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name, disable_existing_loggers=False)
metadata = models.Base.metadata


def render_item(kind, item, _context):
    if kind == "type" and isinstance(item, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def migrate(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=metadata,
        compare_type=True,
        render_item=render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url=Settings().sqlalchemy_url(),
        target_metadata=metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
elif (connection := config.attributes.get("connection")) is not None:
    migrate(connection)
else:
    engine = build_engine(Settings().sqlalchemy_url())
    try:
        with engine.connect() as connection:
            migrate(connection)
    finally:
        engine.dispose()

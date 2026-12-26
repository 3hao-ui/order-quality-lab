from alembic import context

from app.core.config import load_settings
from app.db.base import Base
from app.db.session import make_engine, resolve_database_url
import app.models  # noqa: F401 - register all mapped tables

config = context.config
target = (
    config.attributes.get("database_target")
    or config.attributes.get("database_path")
    or load_settings().database_url
)
url = resolve_database_url(target)
render_as_batch = url.get_backend_name() == "sqlite"

if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True,
                      render_as_batch=render_as_batch)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = make_engine(url)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata,
                              render_as_batch=render_as_batch)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()

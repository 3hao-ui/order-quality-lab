from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import URL

from app.core.config import PROJECT_ROOT


def migration_config(target: Path | str | URL) -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["database_target"] = target
    if isinstance(target, Path):
        config.attributes["database_path"] = target.resolve()
    return config


def upgrade(target: Path | str | URL) -> None:
    command.upgrade(migration_config(target), "head")

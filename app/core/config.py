"""Read explicit process environment variables; no hidden .env loading."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8765
    log_level: str = "INFO"
    database_path: Path | None = PROJECT_ROOT / "data" / "orderlab.sqlite3"
    database_url: URL = field(default_factory=lambda: URL.create(
        "sqlite+pysqlite", database=str((PROJECT_ROOT / "data" / "orderlab.sqlite3").resolve()),
    ))


def safe_database_label(url: URL) -> str:
    """Return a display string without exposing passwords."""
    if url.get_backend_name() == "sqlite":
        return str(Path(url.database)) if url.database else str(url)
    return url.render_as_string(hide_password=True)


def _sqlite_settings_from_path(raw_path: str) -> tuple[Path, URL]:
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    resolved = path.resolve()
    return resolved, URL.create("sqlite+pysqlite", database=str(resolved))


def load_settings() -> Settings:
    raw_port = os.getenv("ORDERLAB_PORT", "8765")
    try:
        port = int(raw_port)
    except ValueError:
        raise ValueError("ORDERLAB_PORT must be an integer from 1 to 65535") from None
    if not 1 <= port <= 65535:
        raise ValueError("ORDERLAB_PORT must be an integer from 1 to 65535")
    level = os.getenv("ORDERLAB_LOG_LEVEL", "INFO").upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ValueError("ORDERLAB_LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")

    raw_url = os.getenv("ORDERLAB_DATABASE_URL")
    if raw_url is not None:
        cleaned_url = raw_url.strip()
        if not cleaned_url:
            raise ValueError("ORDERLAB_DATABASE_URL must not be empty")
        try:
            parsed = make_url(cleaned_url)
        except ArgumentError:
            raise ValueError("ORDERLAB_DATABASE_URL is not a valid SQLAlchemy URL") from None
        if parsed.drivername == "mysql+pymysql":
            if not parsed.host or not parsed.database:
                raise ValueError("ORDERLAB_DATABASE_URL for mysql+pymysql must include host and database")
            return Settings(port=port, log_level=level, database_path=None, database_url=parsed)
        if parsed.drivername == "sqlite+pysqlite":
            if not parsed.database or parsed.database == ":memory:":
                raise ValueError("ORDERLAB_DATABASE_URL for sqlite+pysqlite must specify a file path")
            database_path, database_url = _sqlite_settings_from_path(parsed.database)
            return Settings(port=port, log_level=level, database_path=database_path, database_url=database_url)
        raise ValueError("ORDERLAB_DATABASE_URL supports only sqlite+pysqlite or mysql+pymysql")

    raw_path = os.getenv("ORDERLAB_DB_PATH", "data/orderlab.sqlite3").strip()
    if not raw_path:
        raise ValueError("ORDERLAB_DB_PATH must not be empty")
    database_path, database_url = _sqlite_settings_from_path(raw_path)
    return Settings(port=port, log_level=level, database_path=database_path, database_url=database_url)

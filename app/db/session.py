from pathlib import Path

from sqlalchemy import URL, create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import sessionmaker


def resolve_database_url(target: Path | str | URL) -> URL:
    """Normalize a Path, SQLite path string, or SQLAlchemy URL."""
    if isinstance(target, URL):
        return target
    if isinstance(target, Path):
        return URL.create("sqlite+pysqlite", database=str(target.resolve()))
    if "://" in target:
        return make_url(target)
    return URL.create("sqlite+pysqlite", database=str(Path(target).resolve()))


def make_engine(target: Path | str | URL) -> Engine:
    """Create a SQLite or MySQL engine. Each Session must stay scoped to one unit of work."""
    url = resolve_database_url(target)
    backend = url.get_backend_name()
    if backend == "sqlite":
        database_path = Path(url.database).resolve()
        database_path.parent.mkdir(parents=True, exist_ok=True)
        url = URL.create("sqlite+pysqlite", database=str(database_path))
        engine = create_engine(
            url,
            connect_args={"autocommit": False, "check_same_thread": False, "timeout": 1},
            hide_parameters=True,
        )

        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _record):
            # Python 3.12 explicit transactions; PRAGMA must run outside a transaction.
            previous = connection.autocommit
            connection.autocommit = True
            cursor = connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()
                connection.autocommit = previous

        return engine

    if backend == "mysql":
        engine = create_engine(
            url,
            hide_parameters=True,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
            connect_args={"charset": "utf8mb4", "connect_timeout": 5},
        )

        @event.listens_for(engine, "connect")
        def configure_mysql(connection, _record):
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SET SESSION sql_mode = "
                    "'STRICT_TRANS_TABLES,STRICT_ALL_TABLES,ERROR_FOR_DIVISION_BY_ZERO,"
                    "NO_ENGINE_SUBSTITUTION,ONLY_FULL_GROUP_BY'"
                )
                cursor.execute("SET SESSION time_zone = '+00:00'")
            finally:
                cursor.close()

        return engine

    raise ValueError(f"Unsupported database backend: {backend}")


def make_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False)

"""Explicit database commands: python -m app.db init|upgrade|seed|inspect."""
import argparse
import json
import sys

from alembic.util.exc import CommandError
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import load_settings, safe_database_label
from app.db.migrate import upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory
from app.models import Product, User


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "upgrade", "seed", "inspect"])
    args = parser.parse_args()
    try:
        settings = load_settings()
        path = settings.database_path
        target = settings.database_url
        if args.action in {"init", "upgrade"}:
            upgrade(target)
        if args.action in {"seed", "inspect"} and path is not None and not path.is_file():
            print("Database is missing. Run: python -m app.db init", file=sys.stderr)
            return 1
        engine = make_engine(target)
        try:
            factory = make_session_factory(engine)
            if args.action in {"init", "seed"}:
                with factory.begin() as session:
                    result = seed_demo(session)
            elif args.action == "inspect":
                with factory() as session:
                    result = {
                        "revision": session.scalar(text("SELECT version_num FROM alembic_version")),
                        "users": [dict(row) for row in session.execute(
                            select(User.id, User.username, User.role, User.active).order_by(User.id)).mappings()],
                        "products": [dict(row) for row in session.execute(
                            select(Product.id, Product.name, Product.price_cents, Product.stock, Product.active)
                            .order_by(Product.id)).mappings()],
                    }
            else:
                result = {"schema": "upgraded_to_head"}
            print(json.dumps({"database": safe_database_label(target), **result}, ensure_ascii=False, indent=2))
        finally:
            engine.dispose()
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except (CommandError, SQLAlchemyError, OSError):
        print("Database command failed. Check ORDERLAB_DB_PATH / ORDERLAB_DATABASE_URL, connection/file permissions "
              "and migration state. Initialize a new demo database with: python -m app.db init", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

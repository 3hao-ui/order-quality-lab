"""Run with the project Python: python -m app."""
import sys

from app.core.config import load_settings


def main() -> int:
    try:
        settings = load_settings()
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    import uvicorn

    print(f"Order Quality Lab: http://{settings.host}:{settings.port}/health", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        uvicorn.run("app.main:app", host=settings.host, port=settings.port,
                    log_level=settings.log_level.lower(), access_log=False)
    except SystemExit as exc:
        if exc.code:
            print(f"Startup failed. Check the error above and whether port {settings.port} is in use.",
                  file=sys.stderr)
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException

from app import __version__
from app.api.routes import router
from app.core.config import load_settings
from app.core.logging import configure_logging
from app.db.session import make_engine, make_session_factory
from app.db.errors import is_db_busy


WEB_DIR = Path(__file__).resolve().parent / "web"
STATIC_DIR = WEB_DIR / "static"


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str


def create_app() -> FastAPI:
    settings = load_settings()
    logger = configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        engine = make_engine(settings.database_url)
        application.state.database_path = settings.database_path
        application.state.database_url = settings.database_url
        application.state.session_factory = make_session_factory(engine)
        try:
            yield
        finally:
            engine.dispose()

    application = FastAPI(
        title="Order Quality Lab",
        version=__version__,
        description="Personal QA practice: login, catalog, quotes, atomic orders, cancellation, simulated payments, full refunds and read-only administrator reconciliation. No real money movement.",
        redoc_url=None,
        lifespan=lifespan,
    )

    @application.middleware("http")
    async def log_request(request: Request, call_next):
        # Server-generated ID: an arbitrary client header cannot alter log records.
        request_id = uuid4().hex
        request.state.request_id = request_id
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("request_failed", extra={"request_id": request_id})
            response = JSONResponse(
                status_code=500,
                content={"code": "INTERNAL_ERROR", "message": "Internal server error",
                         "request_id": request_id},
            )
        response.headers["X-Request-ID"] = request_id
        if request.url.path.startswith(("/api/v1/auth/", "/api/v1/orders", "/api/v1/admin/orders",
                                        "/api/v1/admin/reconciliation")):
            response.headers["Cache-Control"] = "no-store"
        logger.info("http_request", extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": round((perf_counter() - started) * 1000, 3),
            **({"order_id": request.state.order_id} if hasattr(request.state, "order_id") else {}),
        })
        return response

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            headers=exc.headers,
            content={"code": f"HTTP_{exc.status_code}", "message": str(exc.detail),
                     "request_id": request.state.request_id},
        )

    @application.exception_handler(OperationalError)
    async def database_error(request: Request, exc: OperationalError):
        # Authentication and post-conflict reads can also meet an exclusive
        # lock, before/after the creation service's bounded write retry loop.
        if is_db_busy(exc):
            return await http_error(request, HTTPException(
                status_code=503, detail="Database is busy; retry later",
                headers={"Retry-After": "1"},
            ))
        raise exc

    @application.get("/", include_in_schema=False)
    def demo_ui():
        """Serve the local QA workbench page without caching."""
        return FileResponse(
            WEB_DIR / "index.html",
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        """Liveness only; does not check database readiness."""
        return HealthResponse(status="ok", service="order-quality-lab", version=__version__)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Pydantic's default error payload may echo the input, including passwords.
        fields = [{"loc": list(error["loc"]), "type": error["type"], "message": error["msg"]}
                  for error in exc.errors()]
        return JSONResponse(status_code=422, content={
            "code": "VALIDATION_ERROR", "message": "Request validation failed",
            "request_id": request.state.request_id, "fields": fields,
        })

    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    application.include_router(router)
    return application


app = create_app()

"""FastAPI application entrypoint for Document Compressor."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app.api import api_v1_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.rate_limit import RateLimitMiddleware
from app.core.security_headers import SecurityHeadersMiddleware

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Application lifespan context for initialization and teardown."""
    setup_logging(debug=settings.DEBUG)
    yield


def create_application() -> FastAPI:
    """Instantiate and configure the FastAPI application."""
    is_prod = settings.ENVIRONMENT == "production"
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="Production-grade Image and PDF compression REST API with batch processing.",
        lifespan=lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )

    # CORS configuration (never combine wildcard origin with credentials)
    allow_origins = settings.CORS_ALLOWED_ORIGINS
    allow_credentials = settings.CORS_ALLOW_CREDENTIALS and "*" not in allow_origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Rate limiting and baseline security headers middleware
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

    # Register error handlers
    register_exception_handlers(app)

    # Mount API v1 router
    app.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)

    if not is_prod:

        @app.get("/", include_in_schema=False)
        async def root_redirect() -> RedirectResponse:
            """Redirect root requests directly to interactive API documentation."""
            return RedirectResponse(url="/docs")

    return app


app = create_application()

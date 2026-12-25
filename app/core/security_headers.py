"""Security headers middleware for hardened HTTP responses."""

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response
from starlette.types import ASGIApp


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach baseline security headers to every HTTP response."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        is_preview = "/original" in request.url.path or (
            "/download" in request.url.path and request.query_params.get("inline") == "true"
        )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN" if is_preview else "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        if "/download" in request.url.path or "/original" in request.url.path:
            response.headers.setdefault("Cache-Control", "no-store, private")
        return response

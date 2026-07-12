from collections.abc import Awaitable, Callable

from fastapi import Request, Response, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.config import get_settings


TENANT_OPTIONAL_PATH_PREFIXES = (
    "/docs",
    "/openapi.json",
    "/redoc",
    "/health",
)


def extract_tenant_slug(host: str, configured_base_domain: str) -> str | None:
    """Resolve `restaurant.domain.tn` to `restaurant`.

    Local development also supports `restaurant.localhost:3000` and direct API calls with
    the configured tenant header, handled in the middleware below.
    """

    hostname = host.split(":")[0].lower()
    base_domain = configured_base_domain.lower().strip(".")

    if hostname.endswith(".localhost"):
        return hostname.removesuffix(".localhost")

    suffix = f".{base_domain}"
    if hostname.endswith(suffix):
        candidate = hostname.removesuffix(suffix)
        return candidate if "." not in candidate and candidate else None

    return None


class TenantResolutionMiddleware(BaseHTTPMiddleware):
    """Extract tenant identity once and store it on the request state.

    Database lookup and Row Level Security activation happen later in a dependency, because
    FastAPI dependencies have safe access to request-scoped database sessions.
    """

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        settings = get_settings()

        if request.method == "OPTIONS" or request.url.path.startswith(TENANT_OPTIONAL_PATH_PREFIXES):
            return await call_next(request)

        tenant_slug = request.headers.get(settings.tenant_header)
        if not tenant_slug:
            tenant_slug = extract_tenant_slug(request.headers.get("host", ""), settings.base_domain)
        if not tenant_slug:
            tenant_slug = request.query_params.get("tenant_slug")

        if not tenant_slug:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "detail": (
                        "Tenant context is required. Send X-Tenant-Slug or use a tenant subdomain."
                    )
                },
            )

        request.state.tenant_slug = tenant_slug.strip().lower()
        return await call_next(request)

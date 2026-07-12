from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from fastapi import Request, Response, status
from sqlalchemy import select, text
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.db.models import PrepaidSubscription, Tenant
from app.db.session import AsyncSessionLocal
from app.middleware.tenant import TENANT_OPTIONAL_PATH_PREFIXES, extract_tenant_slug


PAYMENT_REQUIRED_DETAIL = "Abonnement expiré. Accès en lecture seule."
STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
PREPAID_EXEMPT_PATH_PREFIXES = TENANT_OPTIONAL_PATH_PREFIXES + (
    "/auth/",
)


class PrepaidSubscriptionMiddleware(BaseHTTPMiddleware):
    """Put expired prepaid tenants into read-only mode before route execution."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.method == "OPTIONS" or request.method not in STATE_CHANGING_METHODS:
            return await call_next(request)

        if request.url.path.startswith(PREPAID_EXEMPT_PATH_PREFIXES):
            return await call_next(request)

        settings = get_settings()
        tenant_slug = request.headers.get(settings.tenant_header)
        if not tenant_slug:
            tenant_slug = extract_tenant_slug(request.headers.get("host", ""), settings.base_domain)
        if not tenant_slug:
            tenant_slug = request.query_params.get("tenant_slug")

        if not tenant_slug:
            return await call_next(request)

        tenant_slug = tenant_slug.strip().lower()
        async with AsyncSessionLocal() as db:
            tenant = await db.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
            if tenant is None:
                return await call_next(request)

            await db.execute(
                text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
                {"tenant_id": str(tenant.id)},
            )
            await db.execute(text("SET LOCAL row_security = on"))

            subscription = await db.scalar(
                select(PrepaidSubscription).where(PrepaidSubscription.tenant_id == tenant.id)
            )
            now = datetime.now(UTC)
            is_locked = (
                subscription is None
                or not subscription.is_active
                or subscription.credits_remaining_days <= 0
                or (subscription.hard_lock_date is not None and subscription.hard_lock_date <= now)
            )

        if is_locked:
            return JSONResponse(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                content={"detail": PAYMENT_REQUIRED_DETAIL},
            )

        return await call_next(request)

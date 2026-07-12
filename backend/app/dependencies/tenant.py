from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import SubscriptionTier, Tenant
from app.db.session import get_db


@dataclass(frozen=True)
class TenantContext:
    id: UUID
    slug: str
    business_name: str
    subscription_tier: SubscriptionTier
    router_bssid: str | None
    public_ip_address: str | None
    wifi_ssid: str | None
    wifi_password: str | None
    menu_version: int


async def get_tenant_context(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TenantContext:
    slug = getattr(request.state, "tenant_slug", None)
    if not slug:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tenant context was not resolved.",
        )

    tenant = await db.scalar(select(Tenant).where(Tenant.slug == slug))
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")

    # Enables PostgreSQL RLS policies for the rest of this request transaction.
    await db.execute(
        text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
        {"tenant_id": str(tenant.id)},
    )
    await db.execute(text("SET LOCAL row_security = on"))

    return TenantContext(
        id=tenant.id,
        slug=tenant.slug,
        business_name=tenant.business_name,
        subscription_tier=SubscriptionTier(tenant.subscription_tier),
        router_bssid=tenant.router_bssid,
        public_ip_address=tenant.public_ip_address,
        wifi_ssid=tenant.wifi_ssid,
        wifi_password=tenant.wifi_password,
        menu_version=tenant.menu_version,
    )

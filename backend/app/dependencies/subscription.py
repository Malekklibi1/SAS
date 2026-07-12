from collections.abc import Callable

from fastapi import Depends, HTTPException, status

from app.db.models import SubscriptionTier
from app.dependencies.tenant import TenantContext, get_tenant_context

TIER_RANK: dict[SubscriptionTier, int] = {
    SubscriptionTier.LIGHT: 1,
    SubscriptionTier.PRO: 2,
    SubscriptionTier.FULL: 3,
}

FEATURE_MINIMUM_TIER: dict[str, SubscriptionTier] = {
    "qr_menu": SubscriptionTier.LIGHT,
    "table_creation": SubscriptionTier.LIGHT,
    "stock_management": SubscriptionTier.PRO,
    "worker_clock_in": SubscriptionTier.PRO,
    "financial_metrics": SubscriptionTier.FULL,
}


def require_feature(feature_name: str) -> Callable[[TenantContext], TenantContext]:
    """Build a dependency that gates a route by subscription tier."""

    async def dependency(tenant: TenantContext = Depends(get_tenant_context)) -> TenantContext:
        required_tier = FEATURE_MINIMUM_TIER[feature_name]
        if TIER_RANK[tenant.subscription_tier] < TIER_RANK[required_tier]:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=f"{feature_name} requires the {required_tier.value} tier.",
            )
        return tenant

    return dependency


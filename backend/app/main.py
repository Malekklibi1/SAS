from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.middleware.prepaid import PrepaidSubscriptionMiddleware
from app.middleware.tenant import TenantResolutionMiddleware
from app.routers import (
    attendance,
    alerts,
    auth,
    finance,
    insights,
    kitchen,
    menu_management,
    order_workflow,
    orders,
    printing,
    public_menu,
    shifts,
    stock,
    tables,
)

settings = get_settings()

app = FastAPI(
    title="Restaurant/Cafe Management SaaS API",
    version="0.1.0",
    description="Tenant-isolated FastAPI backend for Tunisia restaurant SaaS operations.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        settings.tenant_header,
        "x-client-fingerprint",
        "x-device-integrity",
        "x-device-signature",
        "x-location-provider",
        "x-mock-location",
        "x-gateway-public-ip",
        "x-printer-terminal-id",
    ],
)
app.add_middleware(TenantResolutionMiddleware)
app.add_middleware(PrepaidSubscriptionMiddleware)

app.include_router(auth.router)
app.include_router(public_menu.router)
app.include_router(alerts.router)
app.include_router(orders.router)
app.include_router(order_workflow.router)
app.include_router(shifts.router)
app.include_router(printing.router)
app.include_router(tables.router)
app.include_router(stock.router)
app.include_router(attendance.router)
app.include_router(finance.router)
app.include_router(insights.router)
app.include_router(kitchen.router)
app.include_router(menu_management.router)


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    return {"status": "ok"}

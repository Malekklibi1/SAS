from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, verify_secret
from app.db.models import TenantAdmin, Worker
from app.db.session import get_db
from app.dependencies.tenant import TenantContext, get_tenant_context
from app.schemas import AdminLoginRequest, TokenResponse, WorkerLoginRequest

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/admin/login", response_model=TokenResponse)
async def admin_login(
    payload: AdminLoginRequest,
    tenant: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    admin = await db.scalar(
        select(TenantAdmin).where(
            TenantAdmin.tenant_id == tenant.id,
            TenantAdmin.email == payload.email.lower(),
            TenantAdmin.is_active.is_(True),
        )
    )
    if admin is None or not verify_secret(payload.password, admin.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(
        subject=admin.id,
        tenant_id=tenant.id,
        actor_type="tenant_admin",
        role="admin",
    )
    return TokenResponse(access_token=token)


@router.post("/worker/login", response_model=TokenResponse)
async def worker_login(
    payload: WorkerLoginRequest,
    tenant: TenantContext = Depends(get_tenant_context),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    worker = await db.scalar(
        select(Worker).where(Worker.tenant_id == tenant.id, Worker.id == payload.worker_id)
    )
    if worker is None or not verify_secret(payload.pin_code, worker.pin_code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid worker ID or PIN.",
        )
    role = worker.assigned_role.value if hasattr(worker.assigned_role, "value") else str(worker.assigned_role)
    return TokenResponse(
        access_token=create_access_token(
            subject=worker.id,
            tenant_id=tenant.id,
            actor_type="worker",
            role=role,
        )
    )

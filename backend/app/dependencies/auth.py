from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.security import decode_access_token
from app.dependencies.tenant import TenantContext, get_tenant_context

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    id: UUID
    tenant_id: UUID
    actor_type: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.actor_type == "tenant_admin" or self.role == "admin"


async def require_staff_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    tenant: TenantContext = Depends(get_tenant_context),
) -> Principal:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token is required.",
        )

    claims = decode_access_token(credentials.credentials)
    try:
        principal = Principal(
            id=UUID(claims["sub"]),
            tenant_id=UUID(claims["tenant_id"]),
            actor_type=claims.get("actor_type", ""),
            role=claims.get("role", ""),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has invalid identity claims.",
        ) from exc

    if principal.tenant_id != tenant.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token tenant does not match request tenant.",
        )
    if principal.actor_type not in {"tenant_admin", "worker"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Staff token required.")
    return principal


async def require_server_principal(
    principal: Principal = Depends(require_staff_principal),
) -> Principal:
    if not principal.is_admin and principal.role != "waiter":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Server role required.")
    return principal


async def require_cashier_principal(
    principal: Principal = Depends(require_staff_principal),
) -> Principal:
    if not principal.is_admin and principal.role != "cashier":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cashier role required.")
    return principal


async def require_admin_principal(
    principal: Principal = Depends(require_staff_principal),
) -> Principal:
    if principal.actor_type != "tenant_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant admin token is required.",
        )

    return principal

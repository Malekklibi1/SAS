from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables.

    Environment variables are prefixed with `SAS_` to avoid collisions on shared hosts.
    """

    database_url: str = "postgresql+asyncpg://sas:sas@localhost:5432/sas"
    jwt_secret: str = Field(default="dev-only-change-me", min_length=16)
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "restaurant-saas.tn"
    access_token_minutes: int = 60
    tenant_header: str = "x-tenant-slug"
    base_domain: str = "domain.tn"
    gps_radius_meters: int = 30
    cors_origins: list[str] = ["http://localhost:3000"]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="SAS_",
        case_sensitive=False,
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


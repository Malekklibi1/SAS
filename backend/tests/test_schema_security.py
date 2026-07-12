from pathlib import Path
import re

import pytest

from app.db.models import Base
from app.routers.kitchen import _urgency

SCHEMA = (Path(__file__).parents[1] / "app" / "db" / "schema.sql").read_text(
    encoding="utf-8"
).lower()

TENANT_TABLES = (
    "tenant_admins",
    "cash_shifts",
    "prepaid_subscriptions",
    "restaurant_tables",
    "table_alerts",
    "parking_alerts",
    "menu_categories",
    "menu_items",
    "ai_growth_insights",
    "event_calendars",
    "workers",
    "attendance_logs",
    "public_order_sessions",
    "orders",
    "order_items",
    "stock_adjustments",
    "manager_overrides",
    "print_queue",
)


@pytest.mark.parametrize("table_name", TENANT_TABLES)
def test_tenant_tables_have_mandatory_tenant_id_and_forced_rls(table_name: str) -> None:
    create_pattern = rf"create table if not exists {table_name}\s*\((?:(?!\);).)*tenant_id uuid not null"
    assert re.search(create_pattern, SCHEMA, flags=re.DOTALL), table_name
    assert f"alter table {table_name} enable row level security;" in SCHEMA
    assert f"alter table {table_name} force row level security;" in SCHEMA

    policy_pattern = (
        rf"create policy {table_name}_isolation on {table_name}"
        rf"(?:(?!create policy).)*using \(tenant_id = nullif\(current_setting"
        rf"(?:(?!create policy).)*with check \(tenant_id = nullif\(current_setting"
    )
    assert re.search(policy_pattern, SCHEMA, flags=re.DOTALL), table_name


def test_all_sqlalchemy_tenant_models_expose_tenant_id() -> None:
    tenant_owned_models = {
        table_name: table
        for table_name, table in Base.metadata.tables.items()
        if table_name != "tenants"
    }
    assert set(tenant_owned_models) == set(TENANT_TABLES)
    assert all("tenant_id" in table.columns for table in tenant_owned_models.values())


def test_kitchen_urgency_matches_operational_thresholds() -> None:
    assert _urgency(12 * 60) == ("green", False)
    assert _urgency(12 * 60 + 1) == ("amber", False)
    assert _urgency(20 * 60) == ("amber", False)
    assert _urgency(20 * 60 + 1) == ("red", True)

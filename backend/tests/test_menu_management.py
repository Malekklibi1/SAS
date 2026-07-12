from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import ForeignKeyConstraint

from app.db.models import Base
from app.schemas import (
    MenuCategoryCreateRequest,
    MenuItemCreateRequest,
    MenuItemUpdateRequest,
)


SCHEMA = (Path(__file__).parents[1] / "app" / "db" / "schema.sql").read_text(
    encoding="utf-8"
).lower()


def test_menu_item_create_normalizes_content_and_preserves_tnd_precision() -> None:
    payload = MenuItemCreateRequest(
        category_id=uuid4(),
        name="  Capucin   noisette  ",
        description="  Double mousse  ",
        price=Decimal("4.750"),
        vat_rate=Decimal("0.0700"),
        stock_quantity=18,
        low_stock_threshold=4,
    )

    assert payload.name == "Capucin noisette"
    assert payload.description == "Double mousse"
    assert payload.price == Decimal("4.750")
    assert payload.vat_rate == Decimal("0.0700")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("price", Decimal("1.0001")),
        ("vat_rate", Decimal("1.0001")),
        ("stock_quantity", -1),
        ("low_stock_threshold", -1),
    ],
)
def test_menu_item_create_rejects_invalid_accounting_and_stock_values(
    field: str, value: object
) -> None:
    values: dict[str, object] = {
        "category_id": uuid4(),
        "name": "Capucin",
        "price": Decimal("4.750"),
        "vat_rate": Decimal("0.0700"),
        "stock_quantity": 10,
        "low_stock_threshold": 3,
    }
    values[field] = value

    with pytest.raises(ValidationError):
        MenuItemCreateRequest.model_validate(values)


def test_blank_category_and_empty_or_null_item_updates_are_rejected() -> None:
    with pytest.raises(ValidationError):
        MenuCategoryCreateRequest(name="   ")
    with pytest.raises(ValidationError):
        MenuItemUpdateRequest()
    with pytest.raises(ValidationError):
        MenuItemUpdateRequest(price=None)


def test_menu_item_category_fk_is_tenant_composite_and_restrictive() -> None:
    menu_items = Base.metadata.tables["menu_items"]
    constraints = [
        constraint
        for constraint in menu_items.constraints
        if isinstance(constraint, ForeignKeyConstraint)
        and constraint.name == "fk_menu_items_category_same_tenant"
    ]

    assert len(constraints) == 1
    constraint = constraints[0]
    assert list(constraint.column_keys) == ["tenant_id", "category_id"]
    assert [element.target_fullname for element in constraint.elements] == [
        "menu_categories.tenant_id",
        "menu_categories.id",
    ]
    assert constraint.ondelete == "RESTRICT"


def test_schema_has_soft_delete_and_realtime_menu_version_guards() -> None:
    assert "menu_version integer not null default 1" in SCHEMA
    assert "is_deleted boolean not null default false" in SCHEMA
    assert "vat_rate numeric(5,4) not null default 0.0700" in SCHEMA
    assert "low_stock_threshold integer not null default 5" in SCHEMA

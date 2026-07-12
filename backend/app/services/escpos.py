from app.schemas import PublicOrderResponse

ESC = b"\x1b"
GS = b"\x1d"


def _line(text: str = "") -> str:
    return f"{text}\n"


def _money(value: object) -> str:
    return f"{value} TND"


def _encode(text: str) -> bytes:
    return text.encode("cp1252", errors="replace")


def build_escpos_receipt(
    *,
    tenant_name: str,
    table_number: str,
    order: PublicOrderResponse,
) -> bytes:
    """Format an order as a raw ESC/POS stream for 58mm/80mm printers."""

    lines: list[str] = [
        _line(tenant_name.upper()),
        _line(f"Table: {table_number}"),
        _line(f"Commande: {order.id}"),
        _line("-" * 32),
    ]

    for item in order.items:
        if item.item_status == "canceled":
            continue
        name = item.name[:22]
        lines.append(_line(f"{item.quantity} x {name}"))
        lines.append(_line(f"  HT {item.unit_price_ht}  = {item.line_total_ht}"))

    lines.extend(
        [
            _line("-" * 32),
            _line(f"Base HT       {_money(order.total_ht)}"),
            _line(f"TVA 7%        {_money(order.total_tva)}"),
            _line(f"FODEC 1%      {_money(order.total_fodec)}"),
            _line(f"Timbre Fiscal {_money(order.tax_stamp_amount)}"),
            _line("=" * 32),
            _line(f"TOTAL TTC     {_money(order.total_ttc)}"),
            _line(),
            _line("Merci et a bientot"),
            _line(),
            _line(),
        ]
    )

    return b"".join(
        [
            ESC + b"@",
            ESC + b"a\x01",
            ESC + b"!\x18",
            _encode(lines[0]),
            ESC + b"!\x00",
            ESC + b"a\x00",
            _encode("".join(lines[1:])),
            GS + b"V\x00",
        ]
    )


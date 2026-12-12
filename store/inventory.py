"""Stock levels for a fictional outdoor-gear shop."""

STOCK = {
    "TENT-2P": {"name": "Two-person tent", "price": 249.00, "qty": 12},
    "POLE-KIT": {"name": "Tent pole repair kit", "price": 19.50, "qty": 40},
    "STOVE-1": {"name": "Camping stove", "price": 89.99, "qty": 0},
}


def in_stock(sku: str) -> bool:
    """Return True if at least one unit of ``sku`` is in stock.

    Unknown SKUs are treated as out of stock rather than raising.
    """
    return STOCK.get(sku, {}).get("qty", 0) > 0


def reserve(sku: str, qty: int) -> None:
    """Take ``qty`` units of ``sku`` out of stock.

    Raises ValueError if ``qty`` is not positive or more than is in stock,
    and KeyError if ``sku`` is unknown.
    """
    if qty <= 0:
        raise ValueError("qty must be positive")
    item = STOCK[sku]
    if item["qty"] < qty:
        raise ValueError(f"only {item['qty']} of {sku} left")
    item["qty"] -= qty

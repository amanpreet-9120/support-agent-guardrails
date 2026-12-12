"""Shipping rates for a fictional outdoor-gear shop."""

FREE_SHIPPING_THRESHOLD = 100.00
STANDARD_RATE = 7.95
EXPRESS_RATE = 19.95

STANDARD = "standard"
EXPRESS = "express"


def shipping_cost(subtotal: float, method: str = STANDARD) -> float:
    """Shipping cost in USD for an order subtotal and shipping method."""
    if method == EXPRESS:
        cost = EXPRESS_RATE
    elif method == STANDARD:
        cost = 0.00 if subtotal > FREE_SHIPPING_THRESHOLD else STANDARD_RATE
    else:
        raise ValueError(f"unknown shipping method: {method}")
    return round(cost, 2)

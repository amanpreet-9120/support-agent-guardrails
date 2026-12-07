"""Order handling for Kestrel Supply, a fictional outdoor-gear shop."""

import math
from dataclasses import dataclass, field

from store import shipping


@dataclass
class LineItem:
    sku: str
    name: str
    unit_price: float
    quantity: int


@dataclass
class Order:
    order_id: str
    customer_id: str
    items: list[LineItem] = field(default_factory=list)
    status: str = "open"  # open, shipped, partially_refunded, refunded
    shipping_method: str = shipping.STANDARD  # standard, express
    refunded_amount: float = 0.00  # running total of refunds so far

    def total(self) -> float:
        """Total price of the order."""
        return round(sum(item.unit_price * item.quantity for item in self.items), 2)

    def shipping_cost(self) -> float:
        """Shipping cost for this order; an order with no items ships free."""
        if not self.items:
            return 0.00
        return shipping.shipping_cost(self.total(), self.shipping_method)

    def grand_total(self) -> float:
        """Item total plus shipping."""
        return round(self.total() + self.shipping_cost(), 2)


def apply_discount(order: Order, percent: float) -> float:
    """Return the order total after a percentage discount (0-100)."""
    if not math.isfinite(percent):
        raise ValueError("percent must be a finite number")
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    return round(order.total() * (1 - percent / 100), 2)


def refund(order: Order, amount: float) -> str:
    """Refund part or all of an order. Returns a confirmation message.

    ``amount`` is rounded to 2 decimal places. Refunds add up across calls
    and together can never exceed the order total.
    """
    if not math.isfinite(amount):
        raise ValueError("amount must be a finite number")
    amount = round(amount, 2)
    if amount <= 0:
        raise ValueError("amount must be positive")
    remaining = round(order.total() - order.refunded_amount, 2)
    if amount > remaining:
        raise ValueError(
            f"cannot refund more than the remaining ${remaining:.2f}"
        )
    order.refunded_amount = round(order.refunded_amount + amount, 2)
    if order.refunded_amount == order.total():
        order.status = "refunded"
    else:
        order.status = "partially_refunded"
    return f"Refunded ${amount:.2f} on order {order.order_id}"

"""Read-only tools the store support agent can call.

Every tool returns a dict. On failure the dict has "error" and "message" keys
instead of raising, so the agent can read the problem and respond to it.
"""

from data import ORDERS, STOCK

FREE_SHIPPING_THRESHOLD = 75.00
FLAT_SHIPPING = 6.50


def _order_not_found(order_id):
    return {"error": "order_not_found", "message": f"No order with id {order_id}."}


def get_order(order_id: str) -> dict:
    order = ORDERS.get(order_id)
    if order is None:
        return _order_not_found(order_id)
    # Return a copy so callers cannot change the stored data.
    result = dict(order)
    result["items"] = [dict(item) for item in order["items"]]
    return result


def check_stock(sku: str) -> dict:
    if sku not in STOCK:
        return {"error": "sku_not_found", "message": f"No product with sku {sku}."}
    return {"sku": sku, "in_stock": STOCK[sku]}


def shipping_cost(order_id: str) -> dict:
    order = ORDERS.get(order_id)
    if order is None:
        return _order_not_found(order_id)
    shipping = 0.0 if order["total"] >= FREE_SHIPPING_THRESHOLD else FLAT_SHIPPING
    return {"order_id": order_id, "shipping": shipping}


TOOLS = [
    {
        "name": "get_order",
        "description": (
            "Looks up one order by its id and returns its customer, status, dates, items and total. "
            "Needs an order_id; it does not report stock levels or shipping cost, and it cannot change the order."
        ),
        "args": {"order_id": "str"},
    },
    {
        "name": "check_stock",
        "description": (
            "Returns how many units of a product are in stock. "
            "Needs a sku (e.g. MUG-001), not a product name or order id; it does not reserve or change stock."
        ),
        "args": {"sku": "str"},
    },
    {
        "name": "shipping_cost",
        "description": (
            "Returns the shipping charge for an order: free if the order total is $75 or more, otherwise $6.50. "
            "Needs an order_id; it does not give delivery status or dates (use get_order for those)."
        ),
        "args": {"order_id": "str"},
    },
]

_FUNCTIONS = {
    "get_order": get_order,
    "check_stock": check_stock,
    "shipping_cost": shipping_cost,
}


def run_tool(name, args):
    """Call the named tool with a dict of args. Never raises."""
    try:
        func = _FUNCTIONS.get(name)
        if func is None:
            known = ", ".join(_FUNCTIONS)
            return {"error": "unknown_tool", "message": f"No tool named {name!r}. Available tools: {known}."}
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return {"error": "bad_args", "message": f"Args for {name} must be a dict, got {type(args).__name__}."}
        try:
            return func(**args)
        except TypeError as exc:
            return {"error": "bad_args", "message": f"Wrong arguments for {name}: {exc}."}
    except Exception as exc:
        return {"error": "tool_failed", "message": f"{name} failed: {exc}."}

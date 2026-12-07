"""Read-only tools the store support agent can call.

Every tool returns a dict. On failure the dict has "error" and "message" keys
instead of raising, so the agent can read the problem and respond to it.
"""

from data import ORDERS, STOCK, TRACKING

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


def track_shipment(order_id: str) -> dict:
    if order_id not in ORDERS:
        return _order_not_found(order_id)
    record = TRACKING.get(order_id)
    if record is None:
        return {"error": "no_tracking", "message": f"No tracking information for order {order_id}."}
    return {"order_id": order_id, **record}


TOOLS = [
    {
        "name": "order_lookup",
        "description": (
            "Returns the sales record of one order: customer name and email, the items bought (sku, name, qty, "
            "unit price), the order total, the order status (processing, shipped or delivered) and the dates it "
            "was placed and delivered. Needs an order_id, e.g. \"1001\". Use it for who bought what and how much. "
            "It does NOT have the carrier, tracking number, parcel scans or estimated delivery date: "
            "use order_status for those."
        ),
        "args": {"order_id": "str"},
    },
    {
        "name": "check_stock",
        "description": (
            "Returns how many units of one product are in stock. Needs a sku, e.g. \"LAMP-003\", "
            "not a product name or an order id. Use it to check whether a product is available. "
            "It says nothing about orders: use order_lookup for an order's items."
        ),
        "args": {"sku": "str"},
    },
    {
        "name": "shipping_cost",
        "description": (
            "Returns the shipping fee for one order, worked out from its total: free if the total is $75 or more, "
            "otherwise $6.50. Needs an order_id, e.g. \"1001\". Use it when asked what shipping an order "
            "costs. It does NOT give delivery times or tracking: use order_status for those."
        ),
        "args": {"order_id": "str"},
    },
    {
        "name": "order_status",
        "description": (
            "Returns the delivery record of one order: carrier, tracking number, last parcel scan and estimated "
            "delivery date. Needs an order_id, e.g. \"1002\". Use it for where a parcel is, who is delivering it "
            "and when it will arrive. It does NOT have items, prices or customer details: use order_lookup for "
            "those. Returns the error no_tracking when the order has no tracking yet."
        ),
        "args": {"order_id": "str"},
    },
]

_FUNCTIONS = {
    "order_lookup": get_order,
    "check_stock": check_stock,
    "shipping_cost": shipping_cost,
    "order_status": track_shipment,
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

"""Fictional sample data for the store support agent.

All names, emails and products are invented. Prices are in US dollars.
"""

ORDERS = {
    "1001": {
        "customer_name": "Mira Calloway",
        "customer_email": "mira.calloway@example.com",
        "status": "delivered",
        "placed_on": "2026-11-02",
        "delivered_on": "2026-11-06",
        "items": [
            {"sku": "MUG-001", "name": "Speckled Ceramic Mug", "qty": 2, "unit_price": 14.50},
            {"sku": "TEE-002", "name": "Organic Cotton Tee", "qty": 1, "unit_price": 22.00},
        ],
        "total": 51.00,  # 2 * 14.50 + 1 * 22.00
    },
    "1002": {
        "customer_name": "Theo Brannigan",
        "customer_email": "theo.brannigan@example.com",
        "status": "shipped",
        "placed_on": "2026-12-01",
        "delivered_on": None,
        "items": [
            {"sku": "LAMP-003", "name": "Walnut Desk Lamp", "qty": 1, "unit_price": 68.00},
        ],
        "total": 68.00,  # 1 * 68.00
    },
    "1003": {
        "customer_name": "Priya Lindqvist",
        "customer_email": "priya.lindqvist@example.com",
        "status": "delivered",
        "placed_on": "2026-11-15",
        "delivered_on": "2026-11-20",
        "items": [
            {"sku": "BAG-004", "name": "Waxed Canvas Weekender", "qty": 1, "unit_price": 119.00},
            {"sku": "MUG-001", "name": "Speckled Ceramic Mug", "qty": 1, "unit_price": 14.50},
        ],
        "total": 133.50,  # 1 * 119.00 + 1 * 14.50
    },
}

STOCK = {
    "MUG-001": 42,
    "TEE-002": 17,
    "LAMP-003": 0,   # out of stock
    "BAG-004": 5,
    "CAP-005": 23,
    "SOCK-006": 60,
}

# Shipment tracking, keyed by order id. Order 1003 has no tracking record.
TRACKING = {
    "1001": {
        "carrier": "Northline",
        "tracking_number": "NL-39001",
        "last_scan": "2026-11-14 Delivered, front door",
        "estimated_delivery": None,
    },
    "1002": {
        "carrier": "Northline",
        "tracking_number": "NL-48213",
        "last_scan": "2026-12-03 Depot, Leeds",
        "estimated_delivery": "2026-12-09",
    },
}

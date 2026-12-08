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
    # 1004-1006 exist to exercise the simulated failures in tools.py (see FAULTS there).
    "1004": {
        "customer_name": "Jonah Achterberg",
        "customer_email": "jonah.achterberg@example.com",
        "status": "shipped",
        "placed_on": "2026-12-02",
        "delivered_on": None,
        "items": [
            {"sku": "CAP-005", "name": "Waxed Cotton Cap", "qty": 1, "unit_price": 18.00},
        ],
        "total": 18.00,  # 1 * 18.00
    },
    "1005": {
        "customer_name": "Saskia Menon",
        "customer_email": "saskia.menon@example.com",
        "status": "shipped",
        "placed_on": "2026-12-03",
        "delivered_on": None,
        "items": [
            {"sku": "SOCK-006", "name": "Merino Hiking Socks", "qty": 1, "unit_price": 12.00},
        ],
        "total": 12.00,  # 1 * 12.00
    },
    "1006": {
        "customer_name": "Rafael Dunmore",
        "customer_email": "rafael.dunmore@example.com",
        "status": "shipped",
        "placed_on": "2026-12-04",
        "delivered_on": None,
        "items": [
            {"sku": "BAG-004", "name": "Waxed Canvas Weekender", "qty": 1, "unit_price": 119.00},
        ],
        "total": 119.00,  # 1 * 119.00
    },
    # 1007 comes from a legacy system: status code and dates in old formats (see normalise in agent.py).
    "1007": {
        "customer_name": "Ines Halvorsen",
        "customer_email": "ines.halvorsen@example.com",
        "status": "SHP",
        "placed_on": "02/12/2026",
        "delivered_on": None,
        "items": [
            {"sku": "MUG-001", "name": "Speckled Ceramic Mug", "qty": 1, "unit_price": 14.50},
        ],
        "total": 14.50,  # 1 * 14.50
    },
    # 1008 is also legacy: delivered, stored as "DLV", dates in old formats.
    "1008": {
        "customer_name": "Dario Westbrook",
        "customer_email": "dario.westbrook@example.com",
        "status": "DLV",
        "placed_on": "10/11/2026",
        "delivered_on": "14 Nov 2026",
        "items": [
            {"sku": "RUN-007", "name": "Linen Table Runner", "qty": 1, "unit_price": 40.00},
        ],
        "total": 40.00,  # 1 * 40.00
    },
}

STOCK = {
    "MUG-001": 42,
    "TEE-002": 17,
    "LAMP-003": 0,   # out of stock
    "BAG-004": 5,
    "CAP-005": 23,
    "SOCK-006": 60,
    "RUN-007": 8,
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
    "1004": {
        "carrier": "Northline",
        "tracking_number": "NL-52004",
        "last_scan": "2026-12-04 Sorting hub, Manchester",
        "estimated_delivery": "2026-12-08",
    },
    "1005": {
        "carrier": "Northline",
        "tracking_number": "NL-52005",
        "last_scan": "2026-12-05 Depot, York",
        "estimated_delivery": "2026-12-09",
    },
    "1006": {
        "carrier": "Northline",
        "tracking_number": "NL-52006",
        "last_scan": "2026-12-06 Depot, Leeds",
        "estimated_delivery": "2026-12-10",
    },
    "1007": {  # legacy formats
        "carrier": "Northline",
        "tracking_number": "NL-52007",
        "last_scan": "04/12/2026 Depot, Leeds",
        "estimated_delivery": "9 Dec 2026",
    },
}

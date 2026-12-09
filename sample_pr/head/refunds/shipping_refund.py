"""Works out how much shipping to give back for a partial refund.

All amounts are integer cents.
"""


def shipping_share_cents(order, line_id, qty):
    shipping_cents = order.get("shipping_cents", 0)
    if shipping_cents == 0:
        return 0

    total_units = sum(line["qty"] for line in order["lines"])
    # Shipping is shared out by number of units.
    return round(shipping_cents * qty / total_units)

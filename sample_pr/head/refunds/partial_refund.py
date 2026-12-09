"""Prorates an order line (and its share of the order discount) for a partial refund.

All amounts are integer cents.
"""


def _find_line(order, line_id):
    for line in order["lines"]:
        if line["id"] == line_id:
            return line
    raise KeyError(f"line {line_id} not in order {order['id']}")


def prorate_line_cents(order, line_id, qty):
    line = _find_line(order, line_id)
    if qty > line["qty"]:
        raise ValueError(f"cannot refund {qty} of line {line_id}, only {line['qty']} bought")

    line_cents = line["unit_price_cents"] * qty
    subtotal_cents = sum(l["unit_price_cents"] * l["qty"] for l in order["lines"])

    # This line's share of the order-level discount.
    discount_cents = order.get("discount_cents", 0)
    discount_share = round(discount_cents * line_cents / subtotal_cents)

    return line_cents - discount_share

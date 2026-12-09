"""Refund service: works out how much to give back for an order."""

from refunds.refund_policy import MAX_AUTO_REFUND


def calculate_refund(order):
    """Full refunds only. Returns the amount in dollars."""
    total = sum(line["unit_price"] * line["qty"] for line in order["lines"])
    total += order.get("shipping", 0.0)
    total -= order.get("discount", 0.0)
    amount = round(total, 2)
    return {
        "order_id": order["id"],
        "amount": amount,
        "currency": order["currency"],
        "needs_approval": amount > MAX_AUTO_REFUND,
    }

"""Refund service: works out how much to give back for an order.

Since the partial-refunds change, every amount in this module is an
integer number of cents. Floats caused off-by-a-cent errors on partial
refunds, so we no longer use dollars here.
"""

from refunds.partial_refund import prorate_line_cents
from refunds.refund_policy import MAX_AUTO_REFUND_CENTS
from refunds.shipping_refund import shipping_share_cents


def calculate_refund(order, items_to_refund=None):
    """Work out the refund for some or all lines of an order.

    items_to_refund maps line id -> quantity to refund. None means the
    whole order. Returns a dict whose "amount" is in cents (int).
    """
    if items_to_refund is None:
        items_to_refund = {line["id"]: line["qty"] for line in order["lines"]}

    amount_cents = 0
    for line_id, qty in items_to_refund.items():
        amount_cents += prorate_line_cents(order, line_id, qty)
        amount_cents += shipping_share_cents(order, line_id, qty)

    is_partial = items_to_refund != {line["id"]: line["qty"] for line in order["lines"]}
    return {
        "order_id": order["id"],
        "amount": amount_cents,
        "currency": order["currency"],
        "partial": is_partial,
        "needs_approval": amount_cents > MAX_AUTO_REFUND_CENTS,
    }

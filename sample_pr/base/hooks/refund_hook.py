"""Handles the refund.requested event from the store."""

from refunds.refund_service import calculate_refund
from support.handoff import create_handoff
from notifications.refund_email import send_refund_email


def on_refund_requested(event):
    order = event["order"]
    refund = calculate_refund(order)
    if refund["needs_approval"]:
        return create_handoff(order, refund)
    send_refund_email(order, refund)
    return {"status": "refunded", "refund": refund}

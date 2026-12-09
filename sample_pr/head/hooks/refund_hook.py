"""Handles the refund.requested event from the store."""

from datetime import datetime, timedelta, timezone

from notifications.refund_email import send_refund_email
from refunds.refund_policy import PARTIAL_REFUND_REASONS, RETURN_WINDOW_DAYS
from refunds.refund_service import calculate_refund
from support.handoff import create_handoff


def _inside_return_window(order):
    delivered_at = datetime.fromisoformat(order["delivered_at"])
    return datetime.now(timezone.utc) - delivered_at <= timedelta(days=RETURN_WINDOW_DAYS)


def on_refund_requested(event):
    order = event["order"]
    items = event.get("items")  # None means a full refund
    reason = event.get("reason", "changed_mind")

    if reason not in PARTIAL_REFUND_REASONS:
        return {"status": "rejected", "why": f"unknown reason {reason!r}"}
    if not _inside_return_window(order):
        return {"status": "rejected", "why": "outside the return window"}

    refund = calculate_refund(order, items)
    if refund["needs_approval"]:
        return create_handoff(order, refund, reason)
    send_refund_email(order, refund)
    return {"status": "refunded", "refund": refund}

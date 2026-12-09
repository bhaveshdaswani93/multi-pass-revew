from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from hooks.refund_hook import on_refund_requested


def _order(days_ago):
    delivered = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return {
        "id": "ORD-10000004",
        "currency": "USD",
        "customer_name": "Sam",
        "email": "sam@example.com",
        "delivered_at": delivered.isoformat(),
        "lines": [{"id": "L1", "unit_price_cents": 2_500, "qty": 1}],
    }


@patch("hooks.refund_hook.send_refund_email")
def test_small_refund_inside_window_is_paid(send_email):
    result = on_refund_requested({"order": _order(3), "reason": "damaged"})
    assert result["status"] == "refunded"
    send_email.assert_called_once()


def test_refund_outside_window_is_rejected():
    result = on_refund_requested({"order": _order(45), "reason": "damaged"})
    assert result["status"] == "rejected"

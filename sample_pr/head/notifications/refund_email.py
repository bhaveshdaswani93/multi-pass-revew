"""Emails the customer when a refund is issued."""

from notifications.mailer import send


def _dollars(cents):
    return f"${cents / 100:,.2f}"


def send_refund_email(order, refund):
    what = "part of your order" if refund.get("partial") else "your order"
    body = (
        f"Hi {order['customer_name']},\n\n"
        f"We have refunded {_dollars(refund['amount'])} for {what} "
        f"to your original payment method.\n"
    )
    send(to=order["email"], subject="Your refund", body=body)

"""Emails the customer when a refund is issued."""

from notifications.mailer import send


def send_refund_email(order, refund):
    body = (
        f"Hi {order['customer_name']},\n\n"
        f"We have refunded ${refund['amount']:,.2f} to your original payment method.\n"
    )
    send(to=order["email"], subject="Your refund", body=body)

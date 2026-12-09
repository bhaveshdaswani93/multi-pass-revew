"""Builds the ticket a support agent works from when a refund needs a person."""


def create_handoff(order, refund):
    # refund comes from refunds.refund_service.calculate_refund()
    lines = [
        f"Order {order['id']}: customer asked for a refund.",
        f"Refund amount: ${refund['amount']:,.2f} {refund['currency']}",
        "Please check the order and issue the refund in the payments console.",
    ]
    return {"status": "handed_off", "queue": "refunds", "ticket": "\n".join(lines)}

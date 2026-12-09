"""Builds the ticket a support agent works from when a refund needs a person."""

REASON_LABELS = {
    "damaged": "item arrived damaged",
    "missing_item": "item missing from the parcel",
    "wrong_item": "wrong item sent",
    "changed_mind": "customer changed their mind",
}


def create_handoff(order, refund, reason):
    # refund comes from refunds.refund_service.calculate_refund()
    kind = "partial refund" if refund.get("partial") else "refund"
    lines = [
        f"Order {order['id']}: customer asked for a {kind}.",
        f"Reason: {REASON_LABELS.get(reason, reason)}",
        f"Refund amount: ${refund['amount']:,.2f} {refund['currency']}",
        "Please check the order and issue the refund in the payments console.",
    ]
    if refund.get("partial"):
        lines.append("Only refund the lines listed on the request, not the whole order.")
    return {"status": "handed_off", "queue": "refunds", "ticket": "\n".join(lines)}

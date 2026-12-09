from support.handoff import create_handoff


def test_ticket_shows_amount():
    order = {"id": "ORD-10000002"}
    refund = {"amount": 620.00, "currency": "USD", "partial": False}
    ticket = create_handoff(order, refund, "damaged")["ticket"]
    assert "$620.00" in ticket
    assert "item arrived damaged" in ticket


def test_partial_ticket_warns_agent():
    order = {"id": "ORD-10000003"}
    refund = {"amount": 620.00, "currency": "USD", "partial": True}
    ticket = create_handoff(order, refund, "wrong_item")["ticket"]
    assert "partial refund" in ticket
    assert "Only refund the lines listed" in ticket

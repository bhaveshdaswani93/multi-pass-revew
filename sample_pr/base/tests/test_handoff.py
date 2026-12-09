from support.handoff import create_handoff


def test_ticket_shows_amount():
    order = {"id": "ORD-10000002"}
    refund = {"amount": 620.00, "currency": "USD"}
    ticket = create_handoff(order, refund)["ticket"]
    assert "$620.00" in ticket

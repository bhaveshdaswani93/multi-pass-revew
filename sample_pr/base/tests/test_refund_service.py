from refunds.refund_service import calculate_refund


def test_full_refund_in_dollars():
    order = {
        "id": "ORD-10000001",
        "currency": "USD",
        "lines": [{"id": "L1", "unit_price": 40.00, "qty": 2}],
        "shipping": 5.00,
    }
    assert calculate_refund(order)["amount"] == 85.00

from refunds.refund_service import calculate_refund

ORDER = {
    "id": "ORD-10000001",
    "currency": "USD",
    "lines": [
        {"id": "L1", "unit_price_cents": 31_000, "qty": 2},
        {"id": "L2", "unit_price_cents": 2_000, "qty": 1},
    ],
    "shipping_cents": 900,
    "discount_cents": 0,
}


def test_full_refund_in_cents():
    refund = calculate_refund(ORDER)
    assert refund["amount"] == 64_900
    assert refund["partial"] is False


def test_partial_refund_of_two_jackets():
    refund = calculate_refund(ORDER, {"L1": 2})
    assert refund["amount"] == 62_600  # two $310 jackets + 2/3 of the $9 shipping
    assert refund["partial"] is True
    assert refund["needs_approval"] is True

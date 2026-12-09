"""Refund rules shared by the service and the hook."""

MAX_AUTO_REFUND_CENTS = 50_000  # $500.00; bigger refunds go to a person
RETURN_WINDOW_DAYS = 30
PARTIAL_REFUND_REASONS = ("damaged", "missing_item", "wrong_item", "changed_mind")

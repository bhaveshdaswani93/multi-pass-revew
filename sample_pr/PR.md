# PR: Partial refunds

Customers can now ask for a refund on some lines of an order instead of the whole order.

- `calculate_refund()` takes an optional `items_to_refund` map (line id -> quantity).
- All refund amounts are now **integer cents** instead of float dollars. Floats gave
  off-by-a-cent errors when we prorated discounts and shipping.
- New helpers prorate the order discount and the shipping per line.
- The refund hook checks the 30-day return window and the refund reason.
- The support handoff ticket and the customer email mention partial refunds.
- Tests updated for cents and partial refunds.

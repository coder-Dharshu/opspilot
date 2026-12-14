# OpsPilot Refund & Returns Policy

## 7-Day Damaged or Defective Item Refund
Customers are eligible for a 100% full refund if an order was delivered within the last 7 calendar days and arrived damaged, defective, or missing core accessories. The order status in PostgreSQL must be `delivered` or `paid` (not already `refunded` or `cancelled`). Agents must reference the exact order UUID and INR amount (`amount_paise / 100`) in the draft reply.

## Late Delivery Goodwill Refund
If a paid order has not been marked `delivered` within 10 days of purchase, customers may receive a full refund upon request via `issue_refund`.

## Non-Refundable Cases
Orders marked `delivered` more than 30 days ago, or orders already in `refunded` status, are not eligible for automated refunds. Propose `action_type: none` and politely explain the 30-day window.

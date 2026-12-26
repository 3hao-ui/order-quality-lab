-- Independent MySQL 8 reconciliation verification query.
-- Aggregates payments and refunds separately per order_id BEFORE joining to orders
-- so a multi-row join can never double count amounts.

SELECT
    o.id AS order_id,
    o.user_id,
    o.status,
    o.total_cents,
    COALESCE(p.payment_count, 0) AS payment_count,
    COALESCE(p.payment_cents, 0) AS payment_cents,
    COALESCE(r.refund_count, 0) AS refund_count,
    COALESCE(r.refund_cents, 0) AS refund_cents,
    COALESCE(p.payment_cents, 0) - COALESCE(r.refund_cents, 0) AS net_paid_cents,
    CASE
        WHEN o.status IN ('pending', 'cancelled')
             AND COALESCE(p.payment_count, 0) = 0
             AND COALESCE(r.refund_count, 0) = 0 THEN 'OK'
        WHEN o.status = 'paid'
             AND COALESCE(p.payment_count, 0) = 1
             AND COALESCE(p.payment_cents, 0) = o.total_cents
             AND COALESCE(r.refund_count, 0) = 0 THEN 'OK'
        WHEN o.status = 'refunded'
             AND COALESCE(p.payment_count, 0) = 1
             AND COALESCE(p.payment_cents, 0) = o.total_cents
             AND COALESCE(r.refund_count, 0) = 1
             AND COALESCE(r.refund_cents, 0) = o.total_cents THEN 'OK'
        ELSE 'ANOMALY'
    END AS check_result
FROM orders AS o
LEFT JOIN (
    SELECT
        order_id,
        COUNT(*) AS payment_count,
        COALESCE(SUM(amount_cents), 0) AS payment_cents
    FROM payments
    GROUP BY order_id
) AS p ON p.order_id = o.id
LEFT JOIN (
    SELECT
        order_id,
        COUNT(*) AS refund_count,
        COALESCE(SUM(amount_cents), 0) AS refund_cents
    FROM refunds
    GROUP BY order_id
) AS r ON r.order_id = o.id
ORDER BY o.id;

-- Summary by order status
SELECT
    status,
    COUNT(*) AS order_count,
    COALESCE(SUM(total_cents), 0) AS order_total_cents
FROM orders
GROUP BY status
ORDER BY status;

-- Independent flow totals
SELECT
    (SELECT COUNT(*) FROM payments) AS payment_count,
    (SELECT COALESCE(SUM(amount_cents), 0) FROM payments) AS payment_total_cents,
    (SELECT COUNT(*) FROM refunds) AS refund_count,
    (SELECT COALESCE(SUM(amount_cents), 0) FROM refunds) AS refund_total_cents,
    (SELECT COALESCE(SUM(amount_cents), 0) FROM payments)
      - (SELECT COALESCE(SUM(amount_cents), 0) FROM refunds) AS net_paid_cents;

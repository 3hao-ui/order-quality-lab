-- Read-only comparison: historical item values versus the current catalog.
SELECT o.id AS order_id, o.status,
       oi.product_id, oi.name_snapshot, oi.unit_price_cents, oi.quantity,
       oi.unit_price_cents * oi.quantity AS line_total_cents,
       p.name AS current_name, p.price_cents AS current_price_cents
FROM orders AS o
JOIN order_items AS oi ON oi.order_id = o.id
JOIN products AS p ON p.id = oi.product_id
ORDER BY o.id, oi.product_id;

-- Cross-row consistency is an application responsibility, not a row CHECK.
-- No rows means no mismatch found. An empty database also returns no rows.
SELECT o.id AS order_id, o.subtotal_cents,
       COUNT(oi.id) AS item_count,
       COALESCE(SUM(oi.unit_price_cents * oi.quantity), 0) AS items_subtotal_cents
FROM orders AS o
LEFT JOIN order_items AS oi ON oi.order_id = o.id
GROUP BY o.id, o.subtotal_cents
HAVING COUNT(oi.id) NOT BETWEEN 1 AND 20
    OR COALESCE(SUM(oi.unit_price_cents * oi.quantity), 0) <> o.subtotal_cents
ORDER BY o.id;

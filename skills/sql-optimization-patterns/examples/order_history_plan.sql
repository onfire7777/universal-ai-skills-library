-- Adjust the relation, selected columns and representative filters to the actual query.
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
SELECT order_id
FROM order_history
WHERE customer_id = 42 AND ordered_at >= DATE '2025-10-01';

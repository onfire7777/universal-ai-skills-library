-- Run as a standalone statement outside a transaction block.
CREATE INDEX CONCURRENTLY order_history_customer_ordered_idx
    ON order_history (customer_id, ordered_at);

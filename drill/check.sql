-- Consistency check after a fault: every order's traded quantity matches its trades.
-- Run with: docker exec ctenex_db psql -U ctenex -d ctenex -f - < drill/check.sql
-- Each row returned is an order whose stored state disagrees with its trades (a double
-- fill shows as traded above quantity); no rows means the journal is consistent.
WITH traded AS (
    SELECT contract_id, order_id, sum(quantity) AS quantity
    FROM (
        SELECT contract_id, buy_order_id AS order_id, quantity FROM book.trades
        UNION ALL
        SELECT contract_id, sell_order_id, quantity FROM book.trades
    ) fills
    GROUP BY contract_id, order_id
)
SELECT o.id, o.contract_id, o.status, o.quantity, o.remaining_quantity,
       coalesce(t.quantity, 0) AS traded
FROM book.orders o
LEFT JOIN traded t ON t.contract_id = o.contract_id AND t.order_id = o.id
WHERE o.quantity - o.remaining_quantity <> coalesce(t.quantity, 0)
   OR (o.status = 'filled' AND o.remaining_quantity <> 0)
   OR (o.status = 'open' AND o.remaining_quantity <> o.quantity);

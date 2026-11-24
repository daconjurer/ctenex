-- Adds :count resting limit orders that never cross (bids 50-90, asks 110-150), spread
-- over the seeded contracts and placed before anything else, to time a restart's rebuild.
-- Ids continue after the highest stored one, so they stay unique within each contract.
-- Run with: docker exec -i ctenex_db psql -U ctenex -d ctenex -v count=1000000 < drill/big_book.sql
INSERT INTO book.orders (
    id, contract_id, trader_id, side, type, price, quantity, remaining_quantity,
    status, placed_at, is_deleted, is_active
)
SELECT
    (SELECT coalesce(max(id), 0) FROM book.orders) + i,
    (ARRAY['UK-BL-MAR-25', 'DE-BL-MAR-25', 'UK-BL-Q2-25'])[1 + i % 3],
    gen_random_uuid(),
    CASE WHEN i % 2 = 0 THEN 'buy' ELSE 'sell' END,
    'limit',
    CASE WHEN i % 2 = 0 THEN 50 ELSE 110 END + (i % 800) * 0.05,
    5,
    5,
    'open',
    now() - interval '1 day' + i * interval '1 microsecond',
    false,
    true
FROM generate_series(1, :count) AS i;

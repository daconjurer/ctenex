-- Adds :count resting limit orders that never cross (bids 50-90, asks 110-150), spread
-- over the seeded contracts and placed before anything else, to time a restart's rebuild.
-- Each order is journaled with its place command, as the dispatcher would, under an id
-- that continues after the highest journaled sequence, so ids stay unique within each
-- contract and the rebuild numbers new cycles after them. Engine version 1 is
-- MatchingEngine.VERSION; keep them in step.
-- Run with: docker exec -i ctenex_db psql -U ctenex -d ctenex -v count=1000000 < drill/big_book.sql
BEGIN;

CREATE TEMPORARY TABLE big_book ON COMMIT DROP AS
SELECT
    (SELECT coalesce(max(sequence), 0) FROM book.commands) + i AS id,
    (ARRAY['UK-BL-MAR-25', 'DE-BL-MAR-25', 'UK-BL-Q2-25'])[1 + i % 3] AS contract_id,
    gen_random_uuid() AS trader_id,
    CASE WHEN i % 2 = 0 THEN 'buy' ELSE 'sell' END AS side,
    CASE WHEN i % 2 = 0 THEN 50 ELSE 110 END + (i % 800) * 0.05 AS price,
    now() - interval '1 day' + i * interval '1 microsecond' AS placed_at
FROM generate_series(1, :count) AS i;

INSERT INTO book.commands (
    contract_id, sequence, at, engine_version, kind, trader_id, side, type, price,
    quantity
)
SELECT contract_id, id, placed_at, 1, 'place', trader_id, side, 'limit', price, 5
FROM big_book;

INSERT INTO book.orders (
    id, contract_id, trader_id, side, type, price, quantity, remaining_quantity,
    status, placed_at, is_deleted, is_active
)
SELECT id, contract_id, trader_id, side, 'limit', price, 5, 5, 'open', placed_at,
    false, true
FROM big_book;

COMMIT;

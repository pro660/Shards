\set ON_ERROR_STOP on
DO $$ BEGIN
    IF current_database() <> 'shards_resource_bench' THEN
        RAISE EXCEPTION 'Use the dedicated shards_resource_bench database';
    END IF;
END $$;

-- 실험용 DB A/B/C에 각각 user_id 1/5/3, bucket_id 3/13/5를 전달한다.
-- 동일한 조건으로 다시 실행해도 같은 UUID의 주문을 중복 저장하지 않는다.
INSERT INTO public.orders (order_id, user_id, bucket_id, amount, created_at, updated_at)
SELECT ('d3b6000' || :user_id || '-0000-4000-8000-' || lpad(to_hex(n), 12, '0'))::uuid,
       :user_id, :bucket_id, 1000 + n % 50000,
       TIMESTAMPTZ '2026-01-01 00:00:00+00', TIMESTAMPTZ '2026-01-01 00:00:00+00'
FROM generate_series(1, :row_count) AS rows(n)
ON CONFLICT (order_id) DO NOTHING;

ANALYZE public.orders;

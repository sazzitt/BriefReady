-- ============================================================================
-- Migration: 20261213090000_distributed_rate_limiting.sql
-- Purpose:   PostgreSQL-backed sliding-window distributed rate limiting across
--            FastAPI worker processes for document uploads and public client
--            review endpoints, without weakening RLS or storing raw client IPs.
-- ============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.rate_limit_counters (
    scope VARCHAR(40) NOT NULL CHECK (scope IN ('document_upload', 'public_review')),
    bucket_hash CHAR(64) NOT NULL CHECK (bucket_hash ~ '^[0-9a-f]{64}$'),
    request_timestamps TIMESTAMPTZ[] NOT NULL DEFAULT ARRAY[]::TIMESTAMPTZ[],
    updated_at TIMESTAMPTZ NOT NULL DEFAULT pg_catalog.clock_timestamp(),
    PRIMARY KEY (scope, bucket_hash)
);

CREATE INDEX IF NOT EXISTS idx_rate_limit_counters_updated_at
    ON public.rate_limit_counters (updated_at);

ALTER TABLE public.rate_limit_counters ENABLE ROW LEVEL SECURITY;

-- Fail closed on direct table access: application role interacts strictly via SECURITY DEFINER RPC.
REVOKE ALL ON TABLE public.rate_limit_counters
    FROM PUBLIC, anon, authenticated, briefready_app;

CREATE OR REPLACE FUNCTION public.consume_rate_limit(
    p_scope TEXT,
    p_bucket_hash TEXT,
    p_max_requests INTEGER,
    p_window_seconds INTEGER
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_now TIMESTAMPTZ := pg_catalog.clock_timestamp();
    v_cutoff TIMESTAMPTZ;
    v_existing TIMESTAMPTZ[];
    v_active TIMESTAMPTZ[];
BEGIN
    IF p_scope IS NULL OR p_scope NOT IN ('document_upload', 'public_review') THEN
        RAISE EXCEPTION 'Invalid rate limit scope.';
    END IF;

    IF p_bucket_hash IS NULL OR p_bucket_hash !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'Invalid rate limit bucket hash.';
    END IF;

    IF p_max_requests IS NULL OR p_max_requests < 1 OR p_max_requests > 10000 THEN
        RAISE EXCEPTION 'Invalid max_requests bound.';
    END IF;

    IF p_window_seconds IS NULL OR p_window_seconds < 1 OR p_window_seconds > 86400 THEN
        RAISE EXCEPTION 'Invalid window_seconds bound.';
    END IF;

    v_cutoff := v_now - pg_catalog.make_interval(secs => p_window_seconds);

    INSERT INTO public.rate_limit_counters (scope, bucket_hash, request_timestamps, updated_at)
    VALUES (p_scope, p_bucket_hash, ARRAY[]::TIMESTAMPTZ[], v_now)
    ON CONFLICT (scope, bucket_hash) DO NOTHING;

    SELECT r.request_timestamps
      INTO v_existing
      FROM public.rate_limit_counters r
     WHERE r.scope = p_scope
       AND r.bucket_hash = p_bucket_hash
     FOR UPDATE;

    SELECT COALESCE(pg_catalog.array_agg(ts ORDER BY ts), ARRAY[]::TIMESTAMPTZ[])
      INTO v_active
      FROM pg_catalog.unnest(COALESCE(v_existing, ARRAY[]::TIMESTAMPTZ[])) AS ts
     WHERE ts > v_cutoff;

    IF COALESCE(pg_catalog.array_length(v_active, 1), 0) >= p_max_requests THEN
        UPDATE public.rate_limit_counters
           SET request_timestamps = v_active,
               updated_at = v_now
         WHERE scope = p_scope
           AND bucket_hash = p_bucket_hash;
        RETURN FALSE;
    END IF;

    v_active := pg_catalog.array_append(v_active, v_now);

    UPDATE public.rate_limit_counters
       SET request_timestamps = v_active,
           updated_at = v_now
     WHERE scope = p_scope
       AND bucket_hash = p_bucket_hash;

    -- Bounded opportunistic eviction of stale buckets older than 24 hours.
    DELETE FROM public.rate_limit_counters
     WHERE ctid IN (
         SELECT d.ctid
           FROM public.rate_limit_counters d
          WHERE d.updated_at < (v_now - INTERVAL '1 day')
          LIMIT 25
     );

    RETURN TRUE;
END;
$$;

REVOKE ALL ON FUNCTION public.consume_rate_limit(TEXT, TEXT, INTEGER, INTEGER)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.consume_rate_limit(TEXT, TEXT, INTEGER, INTEGER)
    TO briefready_app;

COMMIT;

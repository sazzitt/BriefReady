-- ============================================================================
-- Migration: 20261229150000_persistent_generation_jobs.sql
-- Purpose:   Persist background AI generation job state in PostgreSQL under
--            Strategy B RLS so Render restarts, sleeps, or multiple workers
--            never wipe active/completed/failed job status with 404 errors.
-- Depends on: 20261205185300_initial_schema.sql,
--             20261205220000_auth_profile_sync_and_rls.sql
-- ============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.generation_jobs (
    id UUID PRIMARY KEY,
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL CHECK (status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED')),
    stage VARCHAR(40) NOT NULL CHECK (
        stage IN (
            'queued',
            'analyzing_requirements',
            'identifying_artifacts',
            'generating_brief',
            'preparing_results',
            'completed',
            'failed'
        )
    ),
    error_code VARCHAR(64) NULL,
    error_message VARCHAR(500) NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS idx_generation_jobs_project_status
    ON public.generation_jobs (project_id, status, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_generation_jobs_updated_at
    ON public.generation_jobs (updated_at);

DROP TRIGGER IF EXISTS trg_generation_jobs_updated_at ON public.generation_jobs;
CREATE TRIGGER trg_generation_jobs_updated_at
    BEFORE UPDATE ON public.generation_jobs
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.generation_jobs ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.generation_jobs FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.generation_jobs TO briefready_app;

DROP POLICY IF EXISTS generation_jobs_select_owner ON public.generation_jobs;
CREATE POLICY generation_jobs_select_owner
    ON public.generation_jobs
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects AS p
            WHERE p.id = generation_jobs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

DROP POLICY IF EXISTS generation_jobs_insert_owner ON public.generation_jobs;
CREATE POLICY generation_jobs_insert_owner
    ON public.generation_jobs
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects AS p
            WHERE p.id = generation_jobs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

DROP POLICY IF EXISTS generation_jobs_update_owner ON public.generation_jobs;
CREATE POLICY generation_jobs_update_owner
    ON public.generation_jobs
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects AS p
            WHERE p.id = generation_jobs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects AS p
            WHERE p.id = generation_jobs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

DROP POLICY IF EXISTS generation_jobs_delete_owner ON public.generation_jobs;
CREATE POLICY generation_jobs_delete_owner
    ON public.generation_jobs
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects AS p
            WHERE p.id = generation_jobs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

COMMIT;

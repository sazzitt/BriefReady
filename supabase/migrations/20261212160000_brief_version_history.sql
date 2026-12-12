-- BriefReady Task 2 — Brief Version History & Immutable Snapshots
-- Depends on: 20261205185300_initial_schema.sql, 20261205220000_auth_profile_sync_and_rls.sql, 20261212151000_round3_features.sql
-- Target platform: Supabase PostgreSQL (PostgreSQL 15+ / 17.12)
-- Executed strictly as role `postgres` (never `supabase_admin`).

BEGIN;

-- ============================================================================
-- 1. Immutable Point-in-Time Brief Version Snapshots (`project_brief_versions`)
-- ============================================================================

CREATE TABLE public.project_brief_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    project_brief_id UUID NOT NULL,
    analysis_run_id UUID NULL,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    change_source VARCHAR(24) NOT NULL
        CHECK (change_source IN ('AI_GENERATED', 'USER_EDITED', 'CLARIFICATION_SYNC', 'RESTORED')),
    change_reason VARCHAR(300) NULL
        CHECK (change_reason IS NULL OR char_length(btrim(change_reason)) BETWEEN 1 AND 300),
    restored_from_version INTEGER NULL
        CHECK (restored_from_version IS NULL OR restored_from_version >= 1),
    content_hash VARCHAR(64) NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    brief_snapshot JSONB NOT NULL CHECK (jsonb_typeof(brief_snapshot) = 'object'),
    requirements_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(requirements_snapshot) = 'array'),
    clarifications_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(clarifications_snapshot) = 'array'),
    deliverables_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(deliverables_snapshot) = 'array'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, project_brief_id, version_number)
        REFERENCES public.project_briefs(project_id, id, version) ON DELETE CASCADE,
    FOREIGN KEY (project_id, analysis_run_id)
        REFERENCES public.analysis_runs(project_id, id) ON DELETE SET NULL (analysis_run_id),
    UNIQUE (project_id, version_number),
    UNIQUE (project_id, project_brief_id),
    CONSTRAINT chk_project_brief_versions_restore_consistency CHECK (
        (
            change_source = 'RESTORED'
            AND restored_from_version IS NOT NULL
            AND restored_from_version < version_number
        )
        OR (
            change_source <> 'RESTORED'
            AND restored_from_version IS NULL
        )
    )
);

CREATE INDEX idx_project_brief_versions_project_version
    ON public.project_brief_versions (project_id, version_number DESC);
CREATE INDEX idx_project_brief_versions_brief
    ON public.project_brief_versions (project_brief_id);
CREATE INDEX idx_project_brief_versions_project_created
    ON public.project_brief_versions (project_id, created_at DESC);

-- ============================================================================
-- 2. Historical Snapshot Immutability & Least-Privilege Grants
-- ============================================================================

REVOKE ALL ON TABLE public.project_brief_versions FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON public.project_brief_versions TO briefready_app;

CREATE OR REPLACE FUNCTION public.prevent_project_brief_version_snapshot_overwrite()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.project_id IS DISTINCT FROM OLD.project_id
       OR NEW.project_brief_id IS DISTINCT FROM OLD.project_brief_id
       OR NEW.version_number IS DISTINCT FROM OLD.version_number
       OR NEW.change_source IS DISTINCT FROM OLD.change_source
       OR NEW.change_reason IS DISTINCT FROM OLD.change_reason
       OR NEW.restored_from_version IS DISTINCT FROM OLD.restored_from_version
       OR NEW.content_hash IS DISTINCT FROM OLD.content_hash
       OR NEW.brief_snapshot IS DISTINCT FROM OLD.brief_snapshot
       OR NEW.requirements_snapshot IS DISTINCT FROM OLD.requirements_snapshot
       OR NEW.clarifications_snapshot IS DISTINCT FROM OLD.clarifications_snapshot
       OR NEW.deliverables_snapshot IS DISTINCT FROM OLD.deliverables_snapshot
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR (
           NEW.analysis_run_id IS DISTINCT FROM OLD.analysis_run_id
           AND NEW.analysis_run_id IS NOT NULL
       ) THEN
        RAISE EXCEPTION 'Historical project_brief_versions snapshots are immutable.';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.prevent_project_brief_version_snapshot_overwrite()
    FROM PUBLIC, anon, authenticated;

CREATE TRIGGER trg_project_brief_versions_01_immutable
    BEFORE UPDATE ON public.project_brief_versions
    FOR EACH ROW EXECUTE FUNCTION public.prevent_project_brief_version_snapshot_overwrite();

-- ============================================================================
-- 3. Row-Level Security Policies (`authenticated` + `briefready_app`)
-- ============================================================================

ALTER TABLE public.project_brief_versions ENABLE ROW LEVEL SECURITY;

CREATE POLICY project_brief_versions_select_authenticated_own
    ON public.project_brief_versions
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_brief_versions.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY project_brief_versions_select_backend_own
    ON public.project_brief_versions
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_brief_versions.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_brief_versions_insert_backend_own
    ON public.project_brief_versions
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_brief_versions.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- ============================================================================
-- 4. Idempotent Backfill for Any Pre-Existing `project_briefs` Rows
-- ============================================================================

INSERT INTO public.project_brief_versions (
    project_id,
    project_brief_id,
    analysis_run_id,
    version_number,
    change_source,
    change_reason,
    restored_from_version,
    content_hash,
    brief_snapshot,
    requirements_snapshot,
    clarifications_snapshot,
    deliverables_snapshot,
    created_at
)
SELECT
    pb.project_id,
    pb.id,
    pb.analysis_run_id,
    pb.version,
    pb.source_type,
    pb.revision_note,
    pb.restored_from_version,
    pg_catalog.encode(
        pg_catalog.sha256(
            pg_catalog.convert_to(
                pg_catalog.jsonb_build_object(
                    'title', pb.title,
                    'summary', pb.summary,
                    'objectives', pb.objectives,
                    'scope_in', pb.scope_in,
                    'scope_out', pb.scope_out,
                    'target_users', pb.target_users,
                    'constraints', pb.constraints,
                    'assumptions', pb.assumptions
                )::text,
                'UTF8'
            )
        ),
        'hex'
    ),
    pg_catalog.jsonb_build_object(
        'title', pb.title,
        'summary', pb.summary,
        'objectives', pb.objectives,
        'scope_in', pb.scope_in,
        'scope_out', pb.scope_out,
        'target_users', pb.target_users,
        'constraints', pb.constraints,
        'assumptions', pb.assumptions
    ),
    COALESCE(
        (
            SELECT pg_catalog.jsonb_agg(
                pg_catalog.jsonb_build_object(
                    'id', r.req_code,
                    'title', r.title,
                    'description', r.description,
                    'status', r.status,
                    'source_text', r.source_text,
                    'clarification_needed', r.clarification_needed
                )
                ORDER BY r.display_order ASC, r.created_at ASC
            )
            FROM public.requirements r
            WHERE r.project_id = pb.project_id
              AND r.analysis_run_id = pb.analysis_run_id
        ),
        '[]'::jsonb
    ),
    COALESCE(
        (
            SELECT pg_catalog.jsonb_agg(
                pg_catalog.jsonb_build_object(
                    'id', cq.question_code,
                    'question', cq.question,
                    'priority', cq.priority,
                    'reason', cq.reason,
                    'answered', cq.answered,
                    'answer', cq.answer
                )
                ORDER BY cq.display_order ASC, cq.created_at ASC
            )
            FROM public.clarification_questions cq
            WHERE cq.project_id = pb.project_id
              AND cq.analysis_run_id = pb.analysis_run_id
        ),
        '[]'::jsonb
    ),
    '[]'::jsonb,
    pb.created_at
FROM public.project_briefs pb
ON CONFLICT (project_id, project_brief_id) DO NOTHING;

COMMIT;

-- BriefReady Round 3 — Document Intelligence, Version Metadata & Shareable Client Review
-- Depends on: 20261205185300_initial_schema.sql, 20261205220000_auth_profile_sync_and_rls.sql
-- Target platform: Supabase PostgreSQL (PostgreSQL 15+ / 17.12)
-- Executed strictly as role `postgres` (never `supabase_admin`).

BEGIN;

-- ============================================================================
-- 1. Feature 01 — Client Document Intelligence
-- ============================================================================

ALTER TABLE public.requirements
    ADD COLUMN IF NOT EXISTS source_page INTEGER NULL,
    ADD COLUMN IF NOT EXISTS source_label VARCHAR(120) NULL;

ALTER TABLE public.requirements
    ADD CONSTRAINT chk_requirements_source_page
        CHECK (source_page IS NULL OR source_page >= 1),
    ADD CONSTRAINT chk_requirements_source_label
        CHECK (source_label IS NULL OR char_length(btrim(source_label)) BETWEEN 1 AND 120),
    ADD CONSTRAINT chk_requirements_missing_no_source_page
        CHECK ((status <> 'MISSING') OR (source_page IS NULL));

CREATE TABLE public.project_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    analysis_run_id UUID NULL,
    filename VARCHAR(255) NOT NULL CHECK (char_length(btrim(filename)) BETWEEN 1 AND 255),
    mime_type VARCHAR(120) NOT NULL CHECK (char_length(btrim(mime_type)) BETWEEN 1 AND 120),
    file_format VARCHAR(16) NOT NULL CHECK (file_format IN ('PDF', 'DOCX')),
    file_size_bytes INTEGER NOT NULL CHECK (file_size_bytes > 0 AND file_size_bytes <= 26214400),
    page_count INTEGER NULL CHECK (page_count IS NULL OR page_count >= 1),
    extracted_char_count INTEGER NOT NULL DEFAULT 0 CHECK (extracted_char_count >= 0),
    extraction_status VARCHAR(24) NOT NULL DEFAULT 'PENDING'
        CHECK (extraction_status IN ('PENDING', 'COMPLETED', 'FAILED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, analysis_run_id)
        REFERENCES public.analysis_runs(project_id, id) ON DELETE SET NULL (analysis_run_id)
);

CREATE INDEX idx_project_documents_project_created
    ON public.project_documents (project_id, created_at DESC);
CREATE INDEX idx_project_documents_analysis_run
    ON public.project_documents (analysis_run_id)
    WHERE analysis_run_id IS NOT NULL;

REVOKE ALL ON TABLE public.project_documents FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, DELETE ON public.project_documents TO briefready_app;
GRANT UPDATE (page_count, extracted_char_count, extraction_status)
    ON public.project_documents TO briefready_app;

ALTER TABLE public.project_documents ENABLE ROW LEVEL SECURITY;

CREATE POLICY project_documents_select_authenticated_own
    ON public.project_documents
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_documents.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY project_documents_select_backend_own
    ON public.project_documents
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_documents.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_documents_insert_backend_own
    ON public.project_documents
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_documents.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_documents_delete_backend_own
    ON public.project_documents
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_documents.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_documents_update_backend_own
    ON public.project_documents
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_documents.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_documents.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- ============================================================================
-- 2. Feature 02 — Brief Version History & Historical Immutability
-- ============================================================================

-- Drop only the exact original inline source_type check constraint created by initial_schema.sql
ALTER TABLE public.project_briefs
    DROP CONSTRAINT project_briefs_source_type_check;

ALTER TABLE public.project_briefs
    ADD COLUMN IF NOT EXISTS revision_note VARCHAR(300) NULL,
    ADD COLUMN IF NOT EXISTS restored_from_version INTEGER NULL;

ALTER TABLE public.project_briefs
    ADD CONSTRAINT chk_project_briefs_source_type
        CHECK (source_type IN ('AI_GENERATED', 'USER_EDITED', 'CLARIFICATION_SYNC', 'RESTORED')),
    ADD CONSTRAINT chk_project_briefs_revision_note
        CHECK (revision_note IS NULL OR char_length(btrim(revision_note)) BETWEEN 1 AND 300),
    ADD CONSTRAINT chk_project_briefs_restored_from_version
        CHECK (restored_from_version IS NULL OR restored_from_version >= 1),
    ADD CONSTRAINT chk_project_briefs_restore_consistency
        CHECK (
            (
                source_type = 'RESTORED'
                AND restored_from_version IS NOT NULL
                AND restored_from_version < version
            )
            OR (
                source_type <> 'RESTORED'
                AND restored_from_version IS NULL
            )
        ),
    ADD CONSTRAINT uq_project_briefs_project_id_version
        UNIQUE (project_id, id, version);

CREATE INDEX idx_project_briefs_project_version
    ON public.project_briefs (project_id, version DESC);

-- Prevent overwriting or directly deleting historical brief versions; only is_current TRUE -> FALSE rotation
-- (and FK ON DELETE SET NULL on analysis_run_id) is permitted, while whole-project deletion still cascades as owner.
REVOKE UPDATE, DELETE ON public.project_briefs FROM briefready_app;
GRANT UPDATE (is_current) ON public.project_briefs TO briefready_app;
DROP POLICY IF EXISTS project_briefs_delete_backend_own ON public.project_briefs;

CREATE OR REPLACE FUNCTION public.prevent_project_brief_content_overwrite()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.project_id IS DISTINCT FROM OLD.project_id
       OR NEW.version IS DISTINCT FROM OLD.version
       OR (OLD.is_current = FALSE AND NEW.is_current = TRUE)
       OR NEW.source_type IS DISTINCT FROM OLD.source_type
       OR NEW.revision_note IS DISTINCT FROM OLD.revision_note
       OR NEW.restored_from_version IS DISTINCT FROM OLD.restored_from_version
       OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.summary IS DISTINCT FROM OLD.summary
       OR NEW.objectives IS DISTINCT FROM OLD.objectives
       OR NEW.scope_in IS DISTINCT FROM OLD.scope_in
       OR NEW.scope_out IS DISTINCT FROM OLD.scope_out
       OR NEW.target_users IS DISTINCT FROM OLD.target_users
       OR NEW.constraints IS DISTINCT FROM OLD.constraints
       OR NEW.assumptions IS DISTINCT FROM OLD.assumptions
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.updated_at IS DISTINCT FROM OLD.updated_at
       OR (
           NEW.analysis_run_id IS DISTINCT FROM OLD.analysis_run_id
           AND NEW.analysis_run_id IS NOT NULL
       ) THEN
        RAISE EXCEPTION 'Historical project_briefs content is immutable; create a new brief version instead.';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.prevent_project_brief_content_overwrite() FROM PUBLIC, anon, authenticated;

CREATE TRIGGER trg_project_briefs_01_immutable_history
    BEFORE UPDATE ON public.project_briefs
    FOR EACH ROW EXECUTE FUNCTION public.prevent_project_brief_content_overwrite();

-- ============================================================================
-- 3. Feature 03 — Shareable Client Review & Approval
-- ============================================================================

ALTER TABLE public.projects
    ADD COLUMN IF NOT EXISTS approval_status VARCHAR(24) NOT NULL DEFAULT 'NONE';

ALTER TABLE public.projects
    ADD CONSTRAINT chk_projects_approval_status
        CHECK (approval_status IN ('NONE', 'PENDING_REVIEW', 'APPROVED', 'CHANGES_REQUESTED'));

CREATE INDEX idx_projects_approval_status
    ON public.projects (approval_status);

GRANT UPDATE (approval_status) ON public.projects TO briefready_app;

CREATE TABLE public.project_share_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    token_hash VARCHAR(64) NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    label VARCHAR(120) NULL CHECK (label IS NULL OR char_length(btrim(label)) BETWEEN 1 AND 120),
    allow_clarifications BOOLEAN NOT NULL DEFAULT TRUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, id),
    CONSTRAINT chk_project_share_links_active_revoked
        CHECK ((is_active = TRUE AND revoked_at IS NULL) OR (is_active = FALSE)),
    CONSTRAINT chk_project_share_links_expiry
        CHECK (expires_at > created_at),
    CONSTRAINT chk_project_share_links_revoked_after_create
        CHECK (revoked_at IS NULL OR revoked_at >= created_at)
);

CREATE INDEX idx_project_share_links_project_active
    ON public.project_share_links (project_id, is_active, expires_at DESC);

CREATE TRIGGER trg_project_share_links_set_updated_at
    BEFORE UPDATE ON public.project_share_links
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

REVOKE ALL ON TABLE public.project_share_links FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, DELETE ON public.project_share_links TO briefready_app;
GRANT UPDATE (label, allow_clarifications, is_active, revoked_at, expires_at)
    ON public.project_share_links TO briefready_app;

ALTER TABLE public.project_share_links ENABLE ROW LEVEL SECURITY;

CREATE POLICY project_share_links_select_authenticated_own
    ON public.project_share_links
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_share_links.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY project_share_links_select_backend_own
    ON public.project_share_links
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_share_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_share_links_insert_backend_own
    ON public.project_share_links
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_share_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_share_links_update_backend_own
    ON public.project_share_links
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_share_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_share_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_share_links_delete_backend_own
    ON public.project_share_links
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_share_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE TABLE public.project_brief_reviews (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    project_brief_id UUID NOT NULL,
    share_link_id UUID NULL,
    brief_version INTEGER NOT NULL CHECK (brief_version >= 1),
    decision VARCHAR(24) NOT NULL CHECK (decision IN ('APPROVED', 'CHANGES_REQUESTED')),
    reviewer_name VARCHAR(120) NOT NULL CHECK (char_length(btrim(reviewer_name)) BETWEEN 1 AND 120),
    reviewer_email VARCHAR(320) NULL CHECK (reviewer_email IS NULL OR char_length(btrim(reviewer_email)) BETWEEN 3 AND 320),
    feedback TEXT NULL CHECK (feedback IS NULL OR char_length(btrim(feedback)) BETWEEN 1 AND 5000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- ON DELETE NO ACTION blocks direct deletion of a reviewed brief version (preserving audit history),
    -- while allowing whole-project deletion (`projects.id ON DELETE CASCADE`) to cascade both tables cleanly.
    FOREIGN KEY (project_id, project_brief_id, brief_version)
        REFERENCES public.project_briefs(project_id, id, version) ON DELETE NO ACTION,
    FOREIGN KEY (project_id, share_link_id)
        REFERENCES public.project_share_links(project_id, id) ON DELETE SET NULL (share_link_id)
);

CREATE INDEX idx_project_brief_reviews_project_created
    ON public.project_brief_reviews (project_id, created_at DESC);
CREATE INDEX idx_project_brief_reviews_brief
    ON public.project_brief_reviews (project_brief_id, created_at DESC);
CREATE INDEX idx_project_brief_reviews_share_link
    ON public.project_brief_reviews (share_link_id)
    WHERE share_link_id IS NOT NULL;

REVOKE ALL ON TABLE public.project_brief_reviews FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.project_brief_reviews TO briefready_app;

ALTER TABLE public.project_brief_reviews ENABLE ROW LEVEL SECURITY;

CREATE POLICY project_brief_reviews_select_authenticated_own
    ON public.project_brief_reviews
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_brief_reviews.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY project_brief_reviews_select_backend_own
    ON public.project_brief_reviews
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_brief_reviews.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- ============================================================================
-- 4. Isolated Share-Token Context & Scoped Client Review Functions
-- ============================================================================

-- Separate GUC (`app.share_token_hash`) strictly isolated from `app.claim_token_hash`.
-- Public share-link callers match zero table RLS rows and interact exclusively through
-- narrow `SECURITY DEFINER` RPCs projecting non-sensitive brief/review fields.
CREATE OR REPLACE FUNCTION public.actor_share_hash()
RETURNS TEXT
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
    SELECT CASE
        WHEN pg_catalog.btrim(pg_catalog.current_setting('app.share_token_hash', true)) ~ '^[0-9a-f]{64}$'
        THEN pg_catalog.btrim(pg_catalog.current_setting('app.share_token_hash', true))
        ELSE NULL
    END;
$$;

CREATE OR REPLACE FUNCTION public.get_shared_project_context()
RETURNS TABLE (
    project_id UUID,
    title TEXT,
    approval_status TEXT,
    allow_clarifications BOOLEAN,
    expires_at TIMESTAMPTZ
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT
        p.id,
        p.title::text,
        p.approval_status::text,
        sl.allow_clarifications,
        sl.expires_at
    FROM public.project_share_links AS sl
    JOIN public.projects AS p
      ON p.id = sl.project_id
    WHERE public.actor_share_hash() IS NOT NULL
      AND sl.token_hash = public.actor_share_hash()
      AND sl.is_active = TRUE
      AND sl.revoked_at IS NULL
      AND sl.expires_at > pg_catalog.now()
    LIMIT 1;
$$;

CREATE OR REPLACE FUNCTION public.get_shared_current_brief()
RETURNS TABLE (
    id UUID,
    version INTEGER,
    source_type TEXT,
    title TEXT,
    summary TEXT,
    objectives JSONB,
    scope_in JSONB,
    scope_out JSONB,
    target_users JSONB,
    constraints JSONB,
    assumptions JSONB,
    revision_note TEXT,
    restored_from_version INTEGER,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT
        pb.id,
        pb.version,
        pb.source_type::text,
        pb.title::text,
        pb.summary::text,
        pb.objectives,
        pb.scope_in,
        pb.scope_out,
        pb.target_users,
        pb.constraints,
        pb.assumptions,
        pb.revision_note::text,
        pb.restored_from_version,
        pb.created_at,
        pb.updated_at
    FROM public.project_share_links AS sl
    JOIN public.project_briefs AS pb
      ON pb.project_id = sl.project_id
    WHERE public.actor_share_hash() IS NOT NULL
      AND sl.token_hash = public.actor_share_hash()
      AND sl.is_active = TRUE
      AND sl.revoked_at IS NULL
      AND sl.expires_at > pg_catalog.now()
      AND pb.is_current = TRUE
    LIMIT 1;
$$;

CREATE OR REPLACE FUNCTION public.list_shared_clarifications()
RETURNS TABLE (
    id UUID,
    question_code TEXT,
    question TEXT,
    priority TEXT,
    reason TEXT,
    answered BOOLEAN,
    answer TEXT,
    answered_at TIMESTAMPTZ,
    display_order INTEGER
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT
        cq.id,
        cq.question_code::text,
        cq.question::text,
        cq.priority::text,
        cq.reason::text,
        cq.answered,
        cq.answer::text,
        cq.answered_at,
        cq.display_order
    FROM public.project_share_links AS sl
    JOIN public.analysis_runs AS ar
      ON ar.project_id = sl.project_id
     AND ar.is_current = TRUE
    JOIN public.clarification_questions AS cq
      ON cq.project_id = sl.project_id
     AND cq.analysis_run_id = ar.id
    WHERE public.actor_share_hash() IS NOT NULL
      AND sl.token_hash = public.actor_share_hash()
      AND sl.is_active = TRUE
      AND sl.revoked_at IS NULL
      AND sl.expires_at > pg_catalog.now()
      AND sl.allow_clarifications = TRUE
    ORDER BY cq.display_order ASC, cq.created_at ASC;
$$;

-- Isolate review history strictly to the presenting share link (never expose sibling links or share_link_id IS NULL rows).
CREATE OR REPLACE FUNCTION public.list_shared_brief_reviews()
RETURNS TABLE (
    id UUID,
    project_brief_id UUID,
    brief_version INTEGER,
    decision TEXT,
    reviewer_name TEXT,
    feedback TEXT,
    created_at TIMESTAMPTZ
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT
        r.id,
        r.project_brief_id,
        r.brief_version,
        r.decision::text,
        r.reviewer_name::text,
        r.feedback::text,
        r.created_at
    FROM public.project_share_links AS sl
    JOIN public.project_brief_reviews AS r
      ON r.project_id = sl.project_id
     AND r.share_link_id = sl.id
    WHERE public.actor_share_hash() IS NOT NULL
      AND sl.token_hash = public.actor_share_hash()
      AND sl.is_active = TRUE
      AND sl.revoked_at IS NULL
      AND sl.expires_at > pg_catalog.now()
    ORDER BY r.created_at DESC;
$$;

CREATE OR REPLACE FUNCTION public.answer_shared_clarification(
    p_clarification_id UUID,
    p_answered BOOLEAN,
    p_answer VARCHAR
)
RETURNS TABLE (
    id UUID,
    question_code TEXT,
    question TEXT,
    priority TEXT,
    reason TEXT,
    answered BOOLEAN,
    answer TEXT,
    answered_at TIMESTAMPTZ,
    display_order INTEGER
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_share_hash TEXT;
    v_project_id UUID;
    v_run_id UUID;
    v_clean_answer TEXT;
BEGIN
    v_share_hash := public.actor_share_hash();
    IF v_share_hash IS NULL OR p_clarification_id IS NULL THEN
        RETURN;
    END IF;

    SELECT sl.project_id
    INTO v_project_id
    FROM public.project_share_links AS sl
    WHERE sl.token_hash = v_share_hash
      AND sl.is_active = TRUE
      AND sl.revoked_at IS NULL
      AND sl.expires_at > pg_catalog.now()
      AND sl.allow_clarifications = TRUE
    LIMIT 1;

    IF v_project_id IS NULL THEN
        RETURN;
    END IF;

    SELECT ar.id
    INTO v_run_id
    FROM public.analysis_runs AS ar
    WHERE ar.project_id = v_project_id
      AND ar.is_current = TRUE
    LIMIT 1;

    IF v_run_id IS NULL THEN
        RETURN;
    END IF;

    v_clean_answer := CASE
        WHEN p_answered IS TRUE AND p_answer IS NOT NULL
            THEN NULLIF(pg_catalog.btrim(p_answer), '')
        ELSE NULL
    END;

    IF p_answered IS TRUE AND v_clean_answer IS NULL THEN
        RAISE EXCEPTION 'Clarification answer cannot be blank when answered is TRUE.';
    END IF;

    IF v_clean_answer IS NOT NULL AND pg_catalog.char_length(v_clean_answer) > 2000 THEN
        RAISE EXCEPTION 'Clarification answer must be at most 2000 characters.';
    END IF;

    RETURN QUERY
    UPDATE public.clarification_questions AS cq
    SET answered = COALESCE(p_answered, FALSE),
        answer = v_clean_answer
    WHERE cq.id = p_clarification_id
      AND cq.project_id = v_project_id
      AND cq.analysis_run_id = v_run_id
    RETURNING
        cq.id,
        cq.question_code::text,
        cq.question::text,
        cq.priority::text,
        cq.reason::text,
        cq.answered,
        cq.answer::text,
        cq.answered_at,
        cq.display_order;
END;
$$;

-- Repeated submissions append immutable review rows bound to the current brief version
-- under serialized row locks and update projects.approval_status to the latest decision.
CREATE OR REPLACE FUNCTION public.submit_shared_brief_review(
    p_decision VARCHAR,
    p_reviewer_name VARCHAR,
    p_reviewer_email VARCHAR DEFAULT NULL,
    p_feedback TEXT DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    project_brief_id UUID,
    brief_version INTEGER,
    decision TEXT,
    reviewer_name TEXT,
    feedback TEXT,
    created_at TIMESTAMPTZ
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_share_hash TEXT;
    v_share_link_id UUID;
    v_project_id UUID;
    v_brief_id UUID;
    v_brief_version INTEGER;
    v_clean_decision TEXT;
    v_clean_name TEXT;
    v_clean_email TEXT;
    v_clean_feedback TEXT;
BEGIN
    v_share_hash := public.actor_share_hash();
    IF v_share_hash IS NULL THEN
        RETURN;
    END IF;

    SELECT sl.id, sl.project_id
    INTO v_share_link_id, v_project_id
    FROM public.project_share_links AS sl
    WHERE sl.token_hash = v_share_hash
      AND sl.is_active = TRUE
      AND sl.revoked_at IS NULL
      AND sl.expires_at > pg_catalog.now()
    FOR UPDATE;

    IF v_project_id IS NULL THEN
        RETURN;
    END IF;

    PERFORM 1
    FROM public.projects AS p
    WHERE p.id = v_project_id
    FOR UPDATE;

    SELECT pb.id, pb.version
    INTO v_brief_id, v_brief_version
    FROM public.project_briefs AS pb
    WHERE pb.project_id = v_project_id
      AND pb.is_current = TRUE
    LIMIT 1;

    IF v_brief_id IS NULL THEN
        RETURN;
    END IF;

    v_clean_decision := NULLIF(pg_catalog.btrim(p_decision), '');
    IF v_clean_decision IS NULL OR v_clean_decision NOT IN ('APPROVED', 'CHANGES_REQUESTED') THEN
        RAISE EXCEPTION 'Invalid review decision: %', v_clean_decision;
    END IF;

    v_clean_name := NULLIF(pg_catalog.btrim(p_reviewer_name), '');
    IF v_clean_name IS NULL OR pg_catalog.char_length(v_clean_name) > 120 THEN
        RAISE EXCEPTION 'Reviewer name must be between 1 and 120 characters.';
    END IF;

    v_clean_email := NULLIF(pg_catalog.btrim(p_reviewer_email), '');
    IF v_clean_email IS NOT NULL AND (pg_catalog.char_length(v_clean_email) < 3 OR pg_catalog.char_length(v_clean_email) > 320) THEN
        RAISE EXCEPTION 'Reviewer email must be between 3 and 320 characters.';
    END IF;

    v_clean_feedback := NULLIF(pg_catalog.btrim(p_feedback), '');
    IF v_clean_feedback IS NOT NULL AND pg_catalog.char_length(v_clean_feedback) > 5000 THEN
        RAISE EXCEPTION 'Feedback must be at most 5000 characters.';
    END IF;

    UPDATE public.projects
    SET approval_status = v_clean_decision
    WHERE public.projects.id = v_project_id;

    RETURN QUERY
    INSERT INTO public.project_brief_reviews (
        project_id,
        project_brief_id,
        share_link_id,
        brief_version,
        decision,
        reviewer_name,
        reviewer_email,
        feedback
    )
    VALUES (
        v_project_id,
        v_brief_id,
        v_share_link_id,
        v_brief_version,
        v_clean_decision,
        v_clean_name,
        v_clean_email,
        v_clean_feedback
    )
    RETURNING
        public.project_brief_reviews.id,
        public.project_brief_reviews.project_brief_id,
        public.project_brief_reviews.brief_version,
        public.project_brief_reviews.decision::text,
        public.project_brief_reviews.reviewer_name::text,
        public.project_brief_reviews.feedback::text,
        public.project_brief_reviews.created_at;
END;
$$;

REVOKE ALL ON FUNCTION public.actor_share_hash() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.actor_share_hash() TO briefready_app;

REVOKE ALL ON FUNCTION public.get_shared_project_context() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_shared_project_context() TO briefready_app;

REVOKE ALL ON FUNCTION public.get_shared_current_brief() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_shared_current_brief() TO briefready_app;

REVOKE ALL ON FUNCTION public.list_shared_clarifications() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.list_shared_clarifications() TO briefready_app;

REVOKE ALL ON FUNCTION public.list_shared_brief_reviews() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.list_shared_brief_reviews() TO briefready_app;

REVOKE ALL ON FUNCTION public.answer_shared_clarification(UUID, BOOLEAN, VARCHAR) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.answer_shared_clarification(UUID, BOOLEAN, VARCHAR) TO briefready_app;

REVOKE ALL ON FUNCTION public.submit_shared_brief_review(VARCHAR, VARCHAR, VARCHAR, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.submit_shared_brief_review(VARCHAR, VARCHAR, VARCHAR, TEXT) TO briefready_app;

COMMIT;

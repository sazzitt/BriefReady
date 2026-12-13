-- BriefReady Round 3 — Client Collaboration Portal Enhancements
-- Features:
--   1. Standalone two-way Client <-> Owner Comment Threads (`public.project_comments`)
--   2. Client-Initiated Clarification Requests (`public.client_clarification_requests`)
-- Depends on: 20261205185300_initial_schema.sql, 20261205220000_auth_profile_sync_and_rls.sql,
--             20261212151000_round3_features.sql
-- Target platform: Supabase PostgreSQL (PostgreSQL 15+ / 17.12)
-- Executed strictly as role `postgres` (never `supabase_admin`).

BEGIN;

-- ============================================================================
-- 1. Standalone Two-Way Comment Threads (`public.project_comments`)
-- ============================================================================

CREATE TABLE public.project_comments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    share_link_id UUID NOT NULL,
    parent_comment_id UUID NULL,
    author_role VARCHAR(16) NOT NULL CHECK (author_role IN ('CLIENT', 'OWNER')),
    author_name VARCHAR(120) NOT NULL CHECK (char_length(btrim(author_name)) BETWEEN 1 AND 120),
    body TEXT NOT NULL CHECK (char_length(btrim(body)) BETWEEN 1 AND 4000),
    owner_read_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, share_link_id, id),
    FOREIGN KEY (project_id, share_link_id)
        REFERENCES public.project_share_links(project_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, share_link_id, parent_comment_id)
        REFERENCES public.project_comments(project_id, share_link_id, id) ON DELETE CASCADE
);

CREATE INDEX idx_project_comments_project_created
    ON public.project_comments (project_id, created_at ASC, id ASC);
CREATE INDEX idx_project_comments_share_created
    ON public.project_comments (project_id, share_link_id, created_at ASC, id ASC);
CREATE INDEX idx_project_comments_owner_unread
    ON public.project_comments (project_id)
    WHERE author_role = 'CLIENT' AND owner_read_at IS NULL;

CREATE OR REPLACE FUNCTION public.guard_project_comment_write()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.author_name := NULLIF(pg_catalog.btrim(NEW.author_name), '');
        NEW.body := NULLIF(pg_catalog.btrim(NEW.body), '');
        IF NEW.author_role = 'OWNER' THEN
            NEW.owner_read_at := COALESCE(NEW.owner_read_at, pg_catalog.now());
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.project_id IS DISTINCT FROM OLD.project_id
       OR NEW.share_link_id IS DISTINCT FROM OLD.share_link_id
       OR NEW.parent_comment_id IS DISTINCT FROM OLD.parent_comment_id
       OR NEW.author_role IS DISTINCT FROM OLD.author_role
       OR NEW.author_name IS DISTINCT FROM OLD.author_name
       OR NEW.body IS DISTINCT FROM OLD.body
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Historical project_comments cannot be altered.';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_project_comment_write()
    FROM PUBLIC, anon, authenticated;

CREATE TRIGGER trg_project_comments_01_guard_write
    BEFORE INSERT OR UPDATE ON public.project_comments
    FOR EACH ROW EXECUTE FUNCTION public.guard_project_comment_write();

REVOKE ALL ON TABLE public.project_comments FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON public.project_comments TO briefready_app;
GRANT UPDATE (owner_read_at) ON public.project_comments TO briefready_app;

ALTER TABLE public.project_comments ENABLE ROW LEVEL SECURITY;

CREATE POLICY project_comments_select_authenticated_own
    ON public.project_comments
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_comments.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY project_comments_select_backend_own
    ON public.project_comments
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_comments.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_comments_insert_backend_own
    ON public.project_comments
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        author_role = 'OWNER'
        AND EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_comments.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_comments_update_backend_own
    ON public.project_comments
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_comments.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_comments.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- ============================================================================
-- 2. Client-Initiated Clarification Requests (`public.client_clarification_requests`)
-- ============================================================================

CREATE TABLE public.client_clarification_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    share_link_id UUID NOT NULL,
    requester_name VARCHAR(120) NOT NULL CHECK (char_length(btrim(requester_name)) BETWEEN 1 AND 120),
    question TEXT NOT NULL CHECK (char_length(btrim(question)) BETWEEN 1 AND 2000),
    context_note TEXT NULL CHECK (context_note IS NULL OR char_length(btrim(context_note)) BETWEEN 1 AND 2000),
    status VARCHAR(16) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'ANSWERED', 'RESOLVED')),
    owner_response TEXT NULL CHECK (owner_response IS NULL OR char_length(btrim(owner_response)) BETWEEN 1 AND 4000),
    responded_at TIMESTAMPTZ NULL,
    resolved_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, share_link_id)
        REFERENCES public.project_share_links(project_id, id) ON DELETE CASCADE,
    CONSTRAINT chk_client_clarification_requests_status CHECK (
        (status = 'OPEN' AND resolved_at IS NULL)
        OR (
            status = 'ANSWERED'
            AND owner_response IS NOT NULL
            AND char_length(btrim(owner_response)) BETWEEN 1 AND 4000
            AND responded_at IS NOT NULL
            AND resolved_at IS NULL
        )
        OR (
            status = 'RESOLVED'
            AND resolved_at IS NOT NULL
            AND (
                (owner_response IS NULL AND responded_at IS NULL)
                OR (
                    owner_response IS NOT NULL
                    AND char_length(btrim(owner_response)) BETWEEN 1 AND 4000
                    AND responded_at IS NOT NULL
                )
            )
        )
    )
);

CREATE INDEX idx_client_clarification_requests_share_created
    ON public.client_clarification_requests (project_id, share_link_id, created_at DESC, id DESC);
CREATE INDEX idx_client_clarification_requests_project_status
    ON public.client_clarification_requests (project_id, status, created_at DESC);

CREATE OR REPLACE FUNCTION public.sync_client_clarification_request_write()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.requester_name := NULLIF(pg_catalog.btrim(NEW.requester_name), '');
        NEW.question := NULLIF(pg_catalog.btrim(NEW.question), '');
        NEW.context_note := NULLIF(pg_catalog.btrim(NEW.context_note), '');
    ELSE
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.project_id IS DISTINCT FROM OLD.project_id
           OR NEW.share_link_id IS DISTINCT FROM OLD.share_link_id
           OR NEW.requester_name IS DISTINCT FROM OLD.requester_name
           OR NEW.question IS DISTINCT FROM OLD.question
           OR NEW.context_note IS DISTINCT FROM OLD.context_note
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'Client clarification prompt metadata cannot be altered.';
        END IF;
    END IF;

    IF NEW.owner_response IS NOT NULL THEN
        NEW.owner_response := NULLIF(pg_catalog.btrim(NEW.owner_response), '');
    END IF;

    IF NEW.owner_response IS NULL THEN
        NEW.responded_at := NULL;
    ELSIF TG_OP = 'INSERT'
       OR OLD.owner_response IS DISTINCT FROM NEW.owner_response
       OR OLD.responded_at IS NULL THEN
        NEW.responded_at := pg_catalog.now();
    ELSE
        NEW.responded_at := OLD.responded_at;
    END IF;

    IF NEW.status = 'RESOLVED' THEN
        IF TG_OP = 'INSERT' OR OLD.status <> 'RESOLVED' OR OLD.resolved_at IS NULL THEN
            NEW.resolved_at := pg_catalog.now();
        ELSE
            NEW.resolved_at := OLD.resolved_at;
        END IF;
    ELSE
        NEW.resolved_at := NULL;
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.sync_client_clarification_request_write()
    FROM PUBLIC, anon, authenticated;

CREATE TRIGGER trg_client_clarification_requests_01_sync
    BEFORE INSERT OR UPDATE ON public.client_clarification_requests
    FOR EACH ROW EXECUTE FUNCTION public.sync_client_clarification_request_write();

CREATE TRIGGER trg_client_clarification_requests_02_set_updated_at
    BEFORE UPDATE ON public.client_clarification_requests
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

REVOKE ALL ON TABLE public.client_clarification_requests FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.client_clarification_requests TO briefready_app;
GRANT UPDATE (status, owner_response, responded_at, resolved_at, updated_at)
    ON public.client_clarification_requests TO briefready_app;

ALTER TABLE public.client_clarification_requests ENABLE ROW LEVEL SECURITY;

CREATE POLICY client_clarification_requests_select_authenticated_own
    ON public.client_clarification_requests
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = client_clarification_requests.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY client_clarification_requests_select_backend_own
    ON public.client_clarification_requests
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = client_clarification_requests.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY client_clarification_requests_update_backend_own
    ON public.client_clarification_requests
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = client_clarification_requests.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = client_clarification_requests.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- ============================================================================
-- 3. Share-Token-Isolated SECURITY DEFINER RPCs
-- ============================================================================

CREATE OR REPLACE FUNCTION public.list_shared_comments()
RETURNS TABLE (
    id UUID,
    parent_comment_id UUID,
    author_role TEXT,
    author_name TEXT,
    body TEXT,
    created_at TIMESTAMPTZ
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT
        c.id,
        c.parent_comment_id,
        c.author_role::text,
        c.author_name::text,
        c.body,
        c.created_at
    FROM public.project_share_links AS sl
    JOIN public.project_comments AS c
      ON c.project_id = sl.project_id
     AND c.share_link_id = sl.id
    WHERE public.actor_share_hash() IS NOT NULL
      AND sl.token_hash = public.actor_share_hash()
      AND sl.is_active = TRUE
      AND sl.revoked_at IS NULL
      AND sl.expires_at > pg_catalog.now()
    ORDER BY c.created_at ASC, c.id ASC;
$$;

CREATE OR REPLACE FUNCTION public.create_shared_comment(
    p_author_name VARCHAR,
    p_body TEXT,
    p_parent_comment_id UUID DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    parent_comment_id UUID,
    author_role TEXT,
    author_name TEXT,
    body TEXT,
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
    v_clean_name TEXT;
    v_clean_body TEXT;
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
    FOR SHARE;

    IF v_project_id IS NULL THEN
        RETURN;
    END IF;

    v_clean_name := NULLIF(pg_catalog.btrim(p_author_name), '');
    IF v_clean_name IS NULL OR pg_catalog.char_length(v_clean_name) > 120 THEN
        RAISE EXCEPTION 'Author name must be between 1 and 120 characters.';
    END IF;

    v_clean_body := NULLIF(pg_catalog.btrim(p_body), '');
    IF v_clean_body IS NULL OR pg_catalog.char_length(v_clean_body) > 4000 THEN
        RAISE EXCEPTION 'Comment body must be between 1 and 4000 characters.';
    END IF;

    IF p_parent_comment_id IS NOT NULL AND NOT EXISTS (
        SELECT 1
        FROM public.project_comments AS pc
        WHERE pc.id = p_parent_comment_id
          AND pc.project_id = v_project_id
          AND pc.share_link_id = v_share_link_id
    ) THEN
        RAISE EXCEPTION 'PARENT_COMMENT_NOT_FOUND';
    END IF;

    RETURN QUERY
    INSERT INTO public.project_comments (
        project_id,
        share_link_id,
        parent_comment_id,
        author_role,
        author_name,
        body,
        owner_read_at
    )
    VALUES (
        v_project_id,
        v_share_link_id,
        p_parent_comment_id,
        'CLIENT',
        v_clean_name,
        v_clean_body,
        NULL
    )
    RETURNING
        public.project_comments.id,
        public.project_comments.parent_comment_id,
        public.project_comments.author_role::text,
        public.project_comments.author_name::text,
        public.project_comments.body,
        public.project_comments.created_at;
END;
$$;

CREATE OR REPLACE FUNCTION public.list_shared_clarification_requests()
RETURNS TABLE (
    id UUID,
    requester_name TEXT,
    question TEXT,
    context_note TEXT,
    status TEXT,
    owner_response TEXT,
    responded_at TIMESTAMPTZ,
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT
        cr.id,
        cr.requester_name::text,
        cr.question,
        cr.context_note,
        cr.status::text,
        cr.owner_response,
        cr.responded_at,
        cr.resolved_at,
        cr.created_at,
        cr.updated_at
    FROM public.project_share_links AS sl
    JOIN public.client_clarification_requests AS cr
      ON cr.project_id = sl.project_id
     AND cr.share_link_id = sl.id
    WHERE public.actor_share_hash() IS NOT NULL
      AND sl.token_hash = public.actor_share_hash()
      AND sl.is_active = TRUE
      AND sl.revoked_at IS NULL
      AND sl.expires_at > pg_catalog.now()
      AND sl.allow_clarifications = TRUE
    ORDER BY cr.created_at DESC, cr.id DESC;
$$;

CREATE OR REPLACE FUNCTION public.create_shared_clarification_request(
    p_requester_name VARCHAR,
    p_question TEXT,
    p_context_note TEXT DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    requester_name TEXT,
    question TEXT,
    context_note TEXT,
    status TEXT,
    owner_response TEXT,
    responded_at TIMESTAMPTZ,
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_share_hash TEXT;
    v_share_link_id UUID;
    v_project_id UUID;
    v_allow_clarifications BOOLEAN;
    v_clean_name TEXT;
    v_clean_question TEXT;
    v_clean_context TEXT;
BEGIN
    v_share_hash := public.actor_share_hash();
    IF v_share_hash IS NULL THEN
        RETURN;
    END IF;

    SELECT sl.id, sl.project_id, sl.allow_clarifications
    INTO v_share_link_id, v_project_id, v_allow_clarifications
    FROM public.project_share_links AS sl
    WHERE sl.token_hash = v_share_hash
      AND sl.is_active = TRUE
      AND sl.revoked_at IS NULL
      AND sl.expires_at > pg_catalog.now()
    FOR SHARE;

    IF v_project_id IS NULL THEN
        RETURN;
    END IF;

    IF v_allow_clarifications IS NOT TRUE THEN
        RAISE EXCEPTION 'CLARIFICATIONS_DISABLED';
    END IF;

    v_clean_name := NULLIF(pg_catalog.btrim(p_requester_name), '');
    IF v_clean_name IS NULL OR pg_catalog.char_length(v_clean_name) > 120 THEN
        RAISE EXCEPTION 'Requester name must be between 1 and 120 characters.';
    END IF;

    v_clean_question := NULLIF(pg_catalog.btrim(p_question), '');
    IF v_clean_question IS NULL OR pg_catalog.char_length(v_clean_question) > 2000 THEN
        RAISE EXCEPTION 'Clarification question must be between 1 and 2000 characters.';
    END IF;

    v_clean_context := NULLIF(pg_catalog.btrim(p_context_note), '');
    IF v_clean_context IS NOT NULL AND pg_catalog.char_length(v_clean_context) > 2000 THEN
        RAISE EXCEPTION 'Context note must be at most 2000 characters.';
    END IF;

    RETURN QUERY
    INSERT INTO public.client_clarification_requests (
        project_id,
        share_link_id,
        requester_name,
        question,
        context_note,
        status
    )
    VALUES (
        v_project_id,
        v_share_link_id,
        v_clean_name,
        v_clean_question,
        v_clean_context,
        'OPEN'
    )
    RETURNING
        public.client_clarification_requests.id,
        public.client_clarification_requests.requester_name::text,
        public.client_clarification_requests.question,
        public.client_clarification_requests.context_note,
        public.client_clarification_requests.status::text,
        public.client_clarification_requests.owner_response,
        public.client_clarification_requests.responded_at,
        public.client_clarification_requests.resolved_at,
        public.client_clarification_requests.created_at,
        public.client_clarification_requests.updated_at;
END;
$$;

REVOKE ALL ON FUNCTION public.list_shared_comments() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.list_shared_comments() TO briefready_app;

REVOKE ALL ON FUNCTION public.create_shared_comment(VARCHAR, TEXT, UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.create_shared_comment(VARCHAR, TEXT, UUID) TO briefready_app;

REVOKE ALL ON FUNCTION public.list_shared_clarification_requests() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.list_shared_clarification_requests() TO briefready_app;

REVOKE ALL ON FUNCTION public.create_shared_clarification_request(VARCHAR, TEXT, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.create_shared_clarification_request(VARCHAR, TEXT, TEXT) TO briefready_app;

COMMIT;

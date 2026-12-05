-- BriefReady Phase 4 — Security Hardening, Auth Profile Sync & RLS
-- Depends on: 20261205185300_initial_schema.sql
-- Sources of truth: docs/DATABASE_ARCHITECTURE.md, docs/DATABASE_SECURITY.md (PostgreSQL 15+ / 17.12)
-- Executed strictly as role `postgres` (never `supabase_admin`).

BEGIN;

-- ============================================================================
-- 1. Least-Privilege Runtime Role (`briefready_app`)
-- ============================================================================

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_roles
        WHERE rolname = 'briefready_app'
    ) THEN
        CREATE ROLE briefready_app
            NOLOGIN
            NOINHERIT
            NOBYPASSRLS
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION;
    ELSE
        ALTER ROLE briefready_app
            NOLOGIN
            NOINHERIT
            NOBYPASSRLS
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION;
    END IF;
END
$$;

-- Allow `postgres` to switch into `briefready_app` per transaction via
-- `SET LOCAL ROLE briefready_app` without implicitly inheriting it.
GRANT briefready_app TO postgres WITH INHERIT FALSE, SET TRUE;

-- ============================================================================
-- 2. Existing Privilege Revocations & Default ACL Hardening (`postgres`)
-- ============================================================================

-- Revoke inherited broad privileges from PUBLIC, anon, and authenticated on existing objects.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, anon, authenticated;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, anon, authenticated;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC, anon, authenticated;

-- Global default privileges for `postgres` (defaclnamespace = 0)
ALTER DEFAULT PRIVILEGES FOR ROLE postgres
    REVOKE ALL ON TABLES FROM PUBLIC, anon, authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres
    REVOKE ALL ON SEQUENCES FROM PUBLIC, anon, authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres
    REVOKE ALL ON FUNCTIONS FROM PUBLIC, anon, authenticated;

-- Schema-specific default privileges for `postgres` in `public`
-- Note: `supabase_admin` default ACLs cannot be altered by `postgres`;
-- all application migrations must run as `postgres`.
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    REVOKE ALL ON TABLES FROM PUBLIC, anon, authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    REVOKE ALL ON SEQUENCES FROM PUBLIC, anon, authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    REVOKE ALL ON FUNCTIONS FROM PUBLIC, anon, authenticated;

REVOKE CREATE ON SCHEMA public FROM PUBLIC, anon, authenticated, briefready_app;

-- ============================================================================
-- 3. Least-Privilege Grants to `briefready_app`
-- ============================================================================

GRANT USAGE ON SCHEMA public TO briefready_app;

-- No TRUNCATE, REFERENCES, TRIGGER, or MAINTAIN on any table.
GRANT SELECT, INSERT, UPDATE ON public.users TO briefready_app;

-- Column-level UPDATE on `public.projects` locks ownership & claim columns
-- (`id`, `user_id`, `claim_token_hash`, `claim_expires_at`, `created_at`, `updated_at`).
GRANT SELECT, INSERT, DELETE ON public.projects TO briefready_app;
GRANT UPDATE (title, original_text, project_context, status)
    ON public.projects TO briefready_app;

GRANT SELECT, INSERT, UPDATE, DELETE ON
    public.analysis_runs,
    public.requirements,
    public.clarification_questions,
    public.project_briefs,
    public.deliverables
    TO briefready_app;

-- Immutable link tables: no UPDATE privilege.
GRANT SELECT, INSERT, DELETE ON
    public.clarification_requirement_links,
    public.deliverable_requirement_links
    TO briefready_app;

-- ============================================================================
-- 4. Helper, Claim & Auth Synchronization Functions
-- ============================================================================

-- Extract verified user UUID from transaction-local GUC `app.actor_user_id`.
CREATE OR REPLACE FUNCTION public.actor_uid()
RETURNS UUID
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
    SELECT NULLIF(pg_catalog.btrim(pg_catalog.current_setting('app.actor_user_id', true)), '')::uuid;
$$;

-- Extract verified 64-char SHA-256 claim token hex from transaction-local GUC `app.claim_token_hash`.
CREATE OR REPLACE FUNCTION public.actor_claim_hash()
RETURNS TEXT
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
    SELECT CASE
        WHEN pg_catalog.char_length(
            NULLIF(pg_catalog.btrim(pg_catalog.current_setting('app.claim_token_hash', true)), '')
        ) = 64
        THEN pg_catalog.btrim(pg_catalog.current_setting('app.claim_token_hash', true))
        ELSE NULL
    END;
$$;

-- Canonical ownership predicate matching either authenticated user_id or active claim_token_hash.
CREATE OR REPLACE FUNCTION public.projects_actor_owns(
    p_user_id UUID,
    p_claim_token_hash VARCHAR,
    p_claim_expires_at TIMESTAMPTZ
)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
    SELECT
        (
            p_user_id IS NOT NULL
            AND p_user_id = public.actor_uid()
        )
        OR (
            p_user_id IS NULL
            AND p_claim_token_hash IS NOT NULL
            AND p_claim_expires_at IS NOT NULL
            AND p_claim_expires_at > pg_catalog.now()
            AND p_claim_token_hash = public.actor_claim_hash()
        );
$$;

-- Dedicated atomic anonymous-to-authenticated claim transition.
-- `SECURITY DEFINER` owned by `postgres` so `briefready_app` never holds UPDATE
-- privilege on `projects.(user_id, claim_token_hash, claim_expires_at)`.
CREATE OR REPLACE FUNCTION public.claim_anonymous_project(p_project_id UUID)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_actor_uid  UUID;
    v_claim_hash TEXT;
    v_claimed_id UUID;
BEGIN
    v_actor_uid  := public.actor_uid();
    v_claim_hash := public.actor_claim_hash();

    IF p_project_id IS NULL
       OR v_actor_uid IS NULL
       OR v_claim_hash IS NULL
       OR v_claim_hash !~ '^[0-9a-f]{64}$' THEN
        RETURN NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.users u
        WHERE u.id = v_actor_uid
    ) THEN
        RETURN NULL;
    END IF;

    UPDATE public.projects
    SET user_id = v_actor_uid,
        claim_token_hash = NULL,
        claim_expires_at = NULL
    WHERE id = p_project_id
      AND user_id IS NULL
      AND claim_token_hash IS NOT NULL
      AND claim_token_hash = v_claim_hash
      AND claim_expires_at IS NOT NULL
      AND claim_expires_at > pg_catalog.now()
    RETURNING id INTO v_claimed_id;

    RETURN v_claimed_id;
END;
$$;

-- Mirror auth.users signups and email/metadata updates into public.users.
CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_email     VARCHAR(320);
    v_full_name VARCHAR(200);
BEGIN
    v_email := pg_catalog.left(NULLIF(pg_catalog.btrim(NEW.email), ''), 320);
    IF v_email IS NULL THEN
        RETURN NEW;
    END IF;

    v_full_name := pg_catalog.left(
        NULLIF(
            pg_catalog.btrim(
                COALESCE(
                    NEW.raw_user_meta_data ->> 'full_name',
                    NEW.raw_user_meta_data ->> 'name'
                )
            ),
            ''
        ),
        200
    );

    INSERT INTO public.users (id, email, full_name)
    VALUES (NEW.id, v_email, v_full_name)
    ON CONFLICT (id) DO UPDATE
    SET email = EXCLUDED.email,
        full_name = COALESCE(EXCLUDED.full_name, public.users.full_name)
    WHERE public.users.email IS DISTINCT FROM EXCLUDED.email
       OR public.users.full_name IS DISTINCT FROM COALESCE(EXCLUDED.full_name, public.users.full_name);

    RETURN NEW;
END;
$$;

-- Explicitly restrict EXECUTE privileges on all five functions.
REVOKE ALL ON FUNCTION public.actor_uid() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.actor_uid() TO briefready_app;

REVOKE ALL ON FUNCTION public.actor_claim_hash() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.actor_claim_hash() TO briefready_app;

REVOKE ALL ON FUNCTION public.projects_actor_owns(UUID, VARCHAR, TIMESTAMPTZ) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.projects_actor_owns(UUID, VARCHAR, TIMESTAMPTZ) TO briefready_app;

REVOKE ALL ON FUNCTION public.claim_anonymous_project(UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_anonymous_project(UUID) TO briefready_app;

REVOKE ALL ON FUNCTION public.handle_new_auth_user() FROM PUBLIC, anon, authenticated;

-- ============================================================================
-- 5. Auth Profile Backfill & `auth.users` Sync Trigger
-- ============================================================================

INSERT INTO public.users (id, email, full_name)
SELECT
    au.id,
    pg_catalog.left(pg_catalog.btrim(au.email), 320),
    pg_catalog.left(
        NULLIF(
            pg_catalog.btrim(
                COALESCE(
                    au.raw_user_meta_data ->> 'full_name',
                    au.raw_user_meta_data ->> 'name'
                )
            ),
            ''
        ),
        200
    )
FROM auth.users AS au
WHERE au.email IS NOT NULL
  AND pg_catalog.btrim(au.email) <> ''
ON CONFLICT (id) DO UPDATE
SET email = EXCLUDED.email,
    full_name = COALESCE(EXCLUDED.full_name, public.users.full_name)
WHERE public.users.email IS DISTINCT FROM EXCLUDED.email
   OR public.users.full_name IS DISTINCT FROM COALESCE(EXCLUDED.full_name, public.users.full_name);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_trigger AS t
        WHERE t.tgname = 'on_auth_user_created_or_updated'
          AND t.tgrelid = pg_catalog.to_regclass('auth.users')
          AND t.tgfoid = pg_catalog.to_regprocedure('public.handle_new_auth_user()')
          AND t.tgtype = 21
          AND t.tgenabled = 'O'
          AND NOT t.tgisinternal
    ) THEN
        RAISE NOTICE 'Existing auth trigger is correct; preserving it.';
    ELSIF EXISTS (
        SELECT 1
        FROM pg_catalog.pg_trigger AS t
        WHERE t.tgname = 'on_auth_user_created_or_updated'
          AND t.tgrelid = pg_catalog.to_regclass('auth.users')
          AND NOT t.tgisinternal
    ) THEN
        RAISE EXCEPTION 'Existing auth trigger conflicts with expected definition.';
    ELSE
        EXECUTE 'CREATE TRIGGER on_auth_user_created_or_updated
            AFTER INSERT OR UPDATE OF email, raw_user_meta_data ON auth.users
            FOR EACH ROW
            EXECUTE FUNCTION public.handle_new_auth_user()';
    END IF;
END;
$$;

-- ============================================================================
-- 6. Enable Row Level Security on All 9 Tables
-- ============================================================================

ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.analysis_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.requirements ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clarification_questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clarification_requirement_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.project_briefs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.deliverables ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.deliverable_requirement_links ENABLE ROW LEVEL SECURITY;

-- ============================================================================
-- 7. Defense-in-Depth RLS Policies for `authenticated` (0 grants at baseline)
-- ============================================================================

CREATE POLICY users_select_authenticated_own
    ON public.users
    FOR SELECT
    TO authenticated
    USING (id = (SELECT auth.uid()));

CREATE POLICY projects_select_authenticated_own
    ON public.projects
    FOR SELECT
    TO authenticated
    USING (user_id IS NOT NULL AND user_id = (SELECT auth.uid()));

CREATE POLICY analysis_runs_select_authenticated_own
    ON public.analysis_runs
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = analysis_runs.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY requirements_select_authenticated_own
    ON public.requirements
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = requirements.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY clarification_questions_select_authenticated_own
    ON public.clarification_questions
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_questions.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY clarification_requirement_links_select_authenticated_own
    ON public.clarification_requirement_links
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_requirement_links.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY project_briefs_select_authenticated_own
    ON public.project_briefs
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_briefs.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY deliverables_select_authenticated_own
    ON public.deliverables
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverables.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY deliverable_requirement_links_select_authenticated_own
    ON public.deliverable_requirement_links
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverable_requirement_links.project_id
              AND p.user_id IS NOT NULL
              AND p.user_id = (SELECT auth.uid())
        )
    );

-- ============================================================================
-- 8. Backend Runtime RLS Policies for `briefready_app` (`NOBYPASSRLS`)
-- ============================================================================

-- 8.1 public.users
CREATE POLICY users_select_backend_own
    ON public.users
    FOR SELECT
    TO briefready_app
    USING (id = public.actor_uid());

CREATE POLICY users_insert_backend_own
    ON public.users
    FOR INSERT
    TO briefready_app
    WITH CHECK (id = public.actor_uid());

CREATE POLICY users_update_backend_own
    ON public.users
    FOR UPDATE
    TO briefready_app
    USING (id = public.actor_uid())
    WITH CHECK (id = public.actor_uid());

-- 8.2 public.projects (split non-transition INSERT/UPDATE; claims run via claim_anonymous_project)
CREATE POLICY projects_select_backend_own
    ON public.projects
    FOR SELECT
    TO briefready_app
    USING (public.projects_actor_owns(user_id, claim_token_hash, claim_expires_at));

CREATE POLICY projects_insert_backend_authenticated_own
    ON public.projects
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        user_id IS NOT NULL
        AND user_id = public.actor_uid()
        AND claim_token_hash IS NULL
        AND claim_expires_at IS NULL
    );

CREATE POLICY projects_insert_backend_anonymous_own
    ON public.projects
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        user_id IS NULL
        AND claim_token_hash IS NOT NULL
        AND claim_expires_at IS NOT NULL
        AND claim_expires_at > pg_catalog.now()
        AND claim_token_hash = public.actor_claim_hash()
    );

CREATE POLICY projects_update_backend_authenticated_own
    ON public.projects
    FOR UPDATE
    TO briefready_app
    USING (
        user_id IS NOT NULL
        AND user_id = public.actor_uid()
        AND claim_token_hash IS NULL
        AND claim_expires_at IS NULL
    )
    WITH CHECK (
        user_id IS NOT NULL
        AND user_id = public.actor_uid()
        AND claim_token_hash IS NULL
        AND claim_expires_at IS NULL
    );

CREATE POLICY projects_update_backend_anonymous_own
    ON public.projects
    FOR UPDATE
    TO briefready_app
    USING (
        user_id IS NULL
        AND claim_token_hash IS NOT NULL
        AND claim_expires_at IS NOT NULL
        AND claim_expires_at > pg_catalog.now()
        AND claim_token_hash = public.actor_claim_hash()
    )
    WITH CHECK (
        user_id IS NULL
        AND claim_token_hash IS NOT NULL
        AND claim_expires_at IS NOT NULL
        AND claim_expires_at > pg_catalog.now()
        AND claim_token_hash = public.actor_claim_hash()
    );

CREATE POLICY projects_delete_backend_own
    ON public.projects
    FOR DELETE
    TO briefready_app
    USING (public.projects_actor_owns(user_id, claim_token_hash, claim_expires_at));

-- 8.3 public.analysis_runs
CREATE POLICY analysis_runs_select_backend_own
    ON public.analysis_runs
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = analysis_runs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY analysis_runs_insert_backend_own
    ON public.analysis_runs
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = analysis_runs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY analysis_runs_update_backend_own
    ON public.analysis_runs
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = analysis_runs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = analysis_runs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY analysis_runs_delete_backend_own
    ON public.analysis_runs
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = analysis_runs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- 8.4 public.requirements
CREATE POLICY requirements_select_backend_own
    ON public.requirements
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = requirements.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY requirements_insert_backend_own
    ON public.requirements
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = requirements.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY requirements_update_backend_own
    ON public.requirements
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = requirements.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = requirements.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY requirements_delete_backend_own
    ON public.requirements
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = requirements.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- 8.5 public.clarification_questions
CREATE POLICY clarification_questions_select_backend_own
    ON public.clarification_questions
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_questions.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY clarification_questions_insert_backend_own
    ON public.clarification_questions
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_questions.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY clarification_questions_update_backend_own
    ON public.clarification_questions
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_questions.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_questions.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY clarification_questions_delete_backend_own
    ON public.clarification_questions
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_questions.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- 8.6 public.clarification_requirement_links (immutable join table)
CREATE POLICY clarification_requirement_links_select_backend_own
    ON public.clarification_requirement_links
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_requirement_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY clarification_requirement_links_insert_backend_own
    ON public.clarification_requirement_links
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_requirement_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY clarification_requirement_links_delete_backend_own
    ON public.clarification_requirement_links
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = clarification_requirement_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- 8.7 public.project_briefs
CREATE POLICY project_briefs_select_backend_own
    ON public.project_briefs
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_briefs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_briefs_insert_backend_own
    ON public.project_briefs
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_briefs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_briefs_update_backend_own
    ON public.project_briefs
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_briefs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_briefs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY project_briefs_delete_backend_own
    ON public.project_briefs
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = project_briefs.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- 8.8 public.deliverables
CREATE POLICY deliverables_select_backend_own
    ON public.deliverables
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverables.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY deliverables_insert_backend_own
    ON public.deliverables
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverables.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY deliverables_update_backend_own
    ON public.deliverables
    FOR UPDATE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverables.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverables.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY deliverables_delete_backend_own
    ON public.deliverables
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverables.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

-- 8.9 public.deliverable_requirement_links (immutable join table)
CREATE POLICY deliverable_requirement_links_select_backend_own
    ON public.deliverable_requirement_links
    FOR SELECT
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverable_requirement_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY deliverable_requirement_links_insert_backend_own
    ON public.deliverable_requirement_links
    FOR INSERT
    TO briefready_app
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverable_requirement_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

CREATE POLICY deliverable_requirement_links_delete_backend_own
    ON public.deliverable_requirement_links
    FOR DELETE
    TO briefready_app
    USING (
        EXISTS (
            SELECT 1
            FROM public.projects p
            WHERE p.id = deliverable_requirement_links.project_id
              AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)
        )
    );

COMMIT;

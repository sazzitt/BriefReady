-- BriefReady Phase 4 — Initial Supabase PostgreSQL Schema
-- Source of truth: docs/DATABASE_ARCHITECTURE.md (PostgreSQL 15+)
-- Do not add RLS policies, auth triggers, or seed data in this migration.

BEGIN;

-- ============================================================================
-- 1. Trigger Functions
-- ============================================================================

CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.sync_clarification_timestamps()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.answered = FALSE THEN
        NEW.answer := NULL;
        NEW.answered_at := NULL;
    ELSE
        IF NEW.answer IS NOT NULL THEN
            NEW.answer := NULLIF(btrim(NEW.answer), '');
        END IF;

        IF TG_OP = 'INSERT' THEN
            NEW.answered_at := now();
        ELSIF TG_OP = 'UPDATE' THEN
            IF OLD.answered = FALSE THEN
                NEW.answered_at := now();
            ELSE
                NEW.answered_at := OLD.answered_at;
            END IF;
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.sync_deliverable_timestamps()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.completed = FALSE THEN
        NEW.completed_at := NULL;
    ELSE
        IF TG_OP = 'INSERT' THEN
            NEW.completed_at := now();
        ELSIF TG_OP = 'UPDATE' THEN
            IF OLD.completed = FALSE THEN
                NEW.completed_at := now();
            ELSE
                NEW.completed_at := OLD.completed_at;
            END IF;
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

-- ============================================================================
-- 2. Tables & Constraints (Ordered by Foreign-Key Dependencies)
-- ============================================================================

-- 1. Users (mirrors Supabase auth.users)
CREATE TABLE public.users (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email VARCHAR(320) NOT NULL UNIQUE,
    full_name VARCHAR(200) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. Projects
CREATE TABLE public.projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NULL REFERENCES public.users(id) ON DELETE CASCADE,
    claim_token_hash VARCHAR(64) NULL,
    claim_expires_at TIMESTAMPTZ NULL,
    title VARCHAR(200) NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    original_text TEXT NOT NULL CHECK (char_length(btrim(original_text)) BETWEEN 1 AND 20000),
    project_context TEXT NULL CHECK (project_context IS NULL OR char_length(btrim(project_context)) <= 5000),
    status VARCHAR(32) NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT', 'ANALYZED', 'IN_CLARIFICATION', 'BRIEF_READY', 'ARCHIVED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT chk_projects_ownership_claim_state CHECK (
        (
            user_id IS NULL
            AND claim_token_hash IS NOT NULL
            AND claim_expires_at IS NOT NULL
        )
        OR (
            user_id IS NOT NULL
            AND claim_token_hash IS NULL
            AND claim_expires_at IS NULL
        )
    )
);

-- 3. Analysis Runs
CREATE TABLE public.analysis_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    version INTEGER NOT NULL CHECK (version >= 1),
    model_name VARCHAR(120) NOT NULL,
    total_requirements INTEGER NOT NULL CHECK (total_requirements >= 0),
    confirmed_count INTEGER NOT NULL CHECK (confirmed_count >= 0),
    unclear_count INTEGER NOT NULL CHECK (unclear_count >= 0),
    missing_count INTEGER NOT NULL CHECK (missing_count >= 0),
    response_snapshot JSONB NOT NULL CHECK (jsonb_typeof(response_snapshot) = 'object'),
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, version),
    UNIQUE (project_id, id),
    CHECK (confirmed_count + unclear_count + missing_count = total_requirements)
);

-- 4. Requirements
CREATE TABLE public.requirements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    analysis_run_id UUID NOT NULL,
    req_code VARCHAR(64) NOT NULL CHECK (char_length(btrim(req_code)) BETWEEN 1 AND 64),
    title VARCHAR(200) NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    description VARCHAR(2000) NOT NULL CHECK (char_length(btrim(description)) BETWEEN 1 AND 2000),
    status VARCHAR(16) NOT NULL CHECK (status IN ('CONFIRMED', 'UNCLEAR', 'MISSING')),
    source_text VARCHAR(2000) NULL,
    clarification_needed BOOLEAN NOT NULL,
    display_order INTEGER NOT NULL DEFAULT 0 CHECK (display_order >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, analysis_run_id)
        REFERENCES public.analysis_runs(project_id, id) ON DELETE CASCADE,
    UNIQUE (analysis_run_id, req_code),
    UNIQUE (project_id, id),
    UNIQUE (project_id, analysis_run_id, id),
    CHECK ((status <> 'MISSING') OR (source_text IS NULL)),
    CHECK (
        (status = 'CONFIRMED' AND clarification_needed = FALSE)
        OR (status IN ('UNCLEAR', 'MISSING') AND clarification_needed = TRUE)
    )
);

-- 5. Clarification Questions
CREATE TABLE public.clarification_questions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    analysis_run_id UUID NOT NULL,
    question_code VARCHAR(64) NOT NULL CHECK (char_length(btrim(question_code)) BETWEEN 1 AND 64),
    question VARCHAR(2000) NOT NULL CHECK (char_length(btrim(question)) BETWEEN 1 AND 2000),
    priority VARCHAR(16) NOT NULL CHECK (priority IN ('HIGH', 'MEDIUM', 'LOW')),
    reason VARCHAR(2000) NOT NULL CHECK (char_length(btrim(reason)) BETWEEN 1 AND 2000),
    answered BOOLEAN NOT NULL DEFAULT FALSE,
    answer VARCHAR(2000) NULL,
    answered_at TIMESTAMPTZ NULL,
    display_order INTEGER NOT NULL DEFAULT 0 CHECK (display_order >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, analysis_run_id)
        REFERENCES public.analysis_runs(project_id, id) ON DELETE CASCADE,
    UNIQUE (analysis_run_id, question_code),
    UNIQUE (project_id, analysis_run_id, id),
    CHECK (
        (answered = FALSE AND answer IS NULL AND answered_at IS NULL)
        OR (
            answered = TRUE
            AND answer IS NOT NULL
            AND char_length(btrim(answer)) BETWEEN 1 AND 2000
            AND answered_at IS NOT NULL
        )
    )
);

-- 6. Clarification <-> Requirement Links
CREATE TABLE public.clarification_requirement_links (
    clarification_id UUID NOT NULL,
    requirement_id UUID NOT NULL,
    project_id UUID NOT NULL,
    analysis_run_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (clarification_id, requirement_id),
    FOREIGN KEY (project_id, analysis_run_id, clarification_id)
        REFERENCES public.clarification_questions(project_id, analysis_run_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, analysis_run_id, requirement_id)
        REFERENCES public.requirements(project_id, analysis_run_id, id) ON DELETE CASCADE
);

-- 7. Project Briefs (PostgreSQL 15+ column-level ON DELETE SET NULL)
CREATE TABLE public.project_briefs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    analysis_run_id UUID NULL,
    version INTEGER NOT NULL CHECK (version >= 1),
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    source_type VARCHAR(24) NOT NULL DEFAULT 'AI_GENERATED'
        CHECK (source_type IN ('AI_GENERATED', 'USER_EDITED')),
    title VARCHAR(200) NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    summary VARCHAR(2000) NOT NULL CHECK (char_length(btrim(summary)) BETWEEN 1 AND 2000),
    objectives JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(objectives) = 'array'),
    scope_in JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(scope_in) = 'array'),
    scope_out JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(scope_out) = 'array'),
    target_users JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(target_users) = 'array'),
    constraints JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(constraints) = 'array'),
    assumptions JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(assumptions) = 'array'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, analysis_run_id)
        REFERENCES public.analysis_runs(project_id, id) ON DELETE SET NULL (analysis_run_id),
    UNIQUE (project_id, version),
    UNIQUE (project_id, id)
);

-- 8. Deliverables (PostgreSQL 15+ column-level ON DELETE SET NULL)
CREATE TABLE public.deliverables (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    project_brief_id UUID NULL,
    deliverable_code VARCHAR(64) NOT NULL CHECK (char_length(btrim(deliverable_code)) BETWEEN 1 AND 64),
    title VARCHAR(200) NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    description VARCHAR(2000) NOT NULL CHECK (char_length(btrim(description)) BETWEEN 1 AND 2000),
    category VARCHAR(100) NULL,
    completed BOOLEAN NOT NULL DEFAULT FALSE,
    completed_at TIMESTAMPTZ NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    display_order INTEGER NOT NULL DEFAULT 0 CHECK (display_order >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, project_brief_id)
        REFERENCES public.project_briefs(project_id, id) ON DELETE SET NULL (project_brief_id),
    UNIQUE (project_id, id),
    CHECK (
        (completed = FALSE AND completed_at IS NULL)
        OR (completed = TRUE AND completed_at IS NOT NULL)
    )
);

-- 9. Deliverable <-> Requirement Links
CREATE TABLE public.deliverable_requirement_links (
    deliverable_id UUID NOT NULL,
    requirement_id UUID NOT NULL,
    project_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (deliverable_id, requirement_id),
    FOREIGN KEY (project_id, deliverable_id)
        REFERENCES public.deliverables(project_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, requirement_id)
        REFERENCES public.requirements(project_id, id) ON DELETE CASCADE
);

-- ============================================================================
-- 3. Indexes & Partial Unique Indexes
-- ============================================================================

CREATE INDEX idx_projects_user_updated
    ON public.projects (user_id, updated_at DESC);
CREATE INDEX idx_projects_status
    ON public.projects (status);
CREATE INDEX idx_projects_claim_expires
    ON public.projects (claim_expires_at) WHERE user_id IS NULL;

CREATE UNIQUE INDEX uq_analysis_runs_current_per_project
    ON public.analysis_runs (project_id) WHERE is_current = TRUE;

CREATE INDEX idx_requirements_run_order
    ON public.requirements (project_id, analysis_run_id, display_order);
CREATE INDEX idx_requirements_run_status
    ON public.requirements (analysis_run_id, status);

CREATE INDEX idx_clarifications_run_priority_order
    ON public.clarification_questions (analysis_run_id, priority, display_order);
CREATE INDEX idx_clarifications_project_answered
    ON public.clarification_questions (project_id, answered);
CREATE INDEX idx_clarification_links_requirement
    ON public.clarification_requirement_links (requirement_id);

CREATE UNIQUE INDEX uq_project_briefs_current_per_project
    ON public.project_briefs (project_id) WHERE is_current = TRUE;

CREATE UNIQUE INDEX uq_deliverables_active_code_per_project
    ON public.deliverables (project_id, deliverable_code) WHERE is_active = TRUE;
CREATE INDEX idx_deliverables_project_active_order
    ON public.deliverables (project_id, is_active, display_order);
CREATE INDEX idx_deliverables_brief
    ON public.deliverables (project_brief_id);
CREATE INDEX idx_deliverable_links_requirement
    ON public.deliverable_requirement_links (requirement_id);

-- ============================================================================
-- 4. Triggers (Alphabetically ordered before *_02_set_updated_at)
-- ============================================================================

CREATE TRIGGER trg_users_set_updated_at
    BEFORE UPDATE ON public.users
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_projects_set_updated_at
    BEFORE UPDATE ON public.projects
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_analysis_runs_set_updated_at
    BEFORE UPDATE ON public.analysis_runs
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_requirements_set_updated_at
    BEFORE UPDATE ON public.requirements
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_clarification_questions_01_sync_timestamps
    BEFORE INSERT OR UPDATE ON public.clarification_questions
    FOR EACH ROW EXECUTE FUNCTION public.sync_clarification_timestamps();

CREATE TRIGGER trg_clarification_questions_02_set_updated_at
    BEFORE UPDATE ON public.clarification_questions
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_project_briefs_set_updated_at
    BEFORE UPDATE ON public.project_briefs
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TRIGGER trg_deliverables_01_sync_timestamps
    BEFORE INSERT OR UPDATE ON public.deliverables
    FOR EACH ROW EXECUTE FUNCTION public.sync_deliverable_timestamps();

CREATE TRIGGER trg_deliverables_02_set_updated_at
    BEFORE UPDATE ON public.deliverables
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

COMMIT;

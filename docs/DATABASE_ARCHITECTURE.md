# BriefReady — Phase 4 Database Architecture (Supabase PostgreSQL)

**Status:** Approved (Task 4.1 Closure)  
**Target Platform:** Supabase PostgreSQL (PostgreSQL 15+)  
**Driver & Migration Strategy:** `asyncpg` connection pool + parameterized SQL queries (`$1`, `$2`, ...) + Supabase CLI SQL migrations (`supabase/migrations/`), with a dedicated repository layer (`backend/app/repositories/`). No ORM / SQLAlchemy in initial implementation.

---

## 1. Design Decisions

- **Hybrid Relational + Targeted `JSONB`:**
  - `projects`, `analysis_runs`, `requirements`, `clarification_questions`, `project_briefs`, `deliverables`, and the two link tables (`clarification_requirement_links`, `deliverable_requirement_links`) are normalized relational tables supporting atomic row-level updates (`answered`, `answer`, `completed`), strict foreign-key referential integrity, and future Row Level Security (RLS).
  - `analysis_runs.response_snapshot` (`JSONB`) preserves an immutable audit snapshot of each validated `AnalysisResponse`.
  - `project_briefs.{objectives, scope_in, scope_out, target_users, constraints, assumptions}` (`JSONB` arrays) store the 6 ordered `list[ListItemStr]` fields of `ProjectBrief` cleanly alongside typed relational versioning columns (`version`, `is_current`, `source_type`).
- **Enum Representation:** Uses `VARCHAR(...)` + explicit `CHECK` constraints rather than PostgreSQL `CREATE TYPE ... AS ENUM` for frictionless forward-only migrations.
- **UUID Primary Keys & Audit Timestamps:** Every entity uses `UUID` primary keys (`gen_random_uuid()`, except `public.users.id` which mirrors `auth.users.id`) and `TIMESTAMPTZ` `created_at` / `updated_at` columns.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    AUTH_USERS ||--o| USERS : "mirrors id"
    USERS ||--o{ PROJECTS : "owns"
    PROJECTS ||--o{ ANALYSIS_RUNS : "versions"
    PROJECTS ||--o{ REQUIREMENTS : "scopes"
    ANALYSIS_RUNS ||--o{ REQUIREMENTS : "extracts via (project_id, id)"
    PROJECTS ||--o{ CLARIFICATION_QUESTIONS : "scopes"
    ANALYSIS_RUNS ||--o{ CLARIFICATION_QUESTIONS : "generates via (project_id, id)"
    CLARIFICATION_QUESTIONS ||--|{ CLARIFICATION_REQUIREMENT_LINKS : "via (project_id, analysis_run_id, id)"
    REQUIREMENTS ||--o{ CLARIFICATION_REQUIREMENT_LINKS : "via (project_id, analysis_run_id, id)"
    PROJECTS ||--o{ PROJECT_BRIEFS : "versions"
    ANALYSIS_RUNS ||--o{ PROJECT_BRIEFS : "informs via (project_id, id)"
    PROJECTS ||--o{ DELIVERABLES : "scopes"
    PROJECT_BRIEFS ||--o{ DELIVERABLES : "aligns via (project_id, id)"
    DELIVERABLES ||--|{ DELIVERABLE_REQUIREMENT_LINKS : "via (project_id, id)"
    REQUIREMENTS ||--o{ DELIVERABLE_REQUIREMENT_LINKS : "via (project_id, id)"

    AUTH_USERS {
        uuid id PK
    }
    USERS {
        uuid id PK,FK
        varchar email UK
        varchar full_name
        timestamptz created_at
        timestamptz updated_at
    }
    PROJECTS {
        uuid id PK
        uuid user_id FK
        varchar claim_token_hash
        timestamptz claim_expires_at
        varchar title
        text original_text
        text project_context
        varchar status
        timestamptz created_at
        timestamptz updated_at
    }
    ANALYSIS_RUNS {
        uuid id PK
        uuid project_id FK
        int version
        varchar model_name
        int total_requirements
        int confirmed_count
        int unclear_count
        int missing_count
        jsonb response_snapshot
        boolean is_current
        timestamptz created_at
        timestamptz updated_at
    }
    REQUIREMENTS {
        uuid id PK
        uuid project_id FK
        uuid analysis_run_id FK
        varchar req_code
        varchar title
        varchar description
        varchar status
        varchar source_text
        boolean clarification_needed
        int display_order
        timestamptz created_at
        timestamptz updated_at
    }
    CLARIFICATION_QUESTIONS {
        uuid id PK
        uuid project_id FK
        uuid analysis_run_id FK
        varchar question_code
        varchar question
        varchar priority
        varchar reason
        boolean answered
        varchar answer
        timestamptz answered_at
        int display_order
        timestamptz created_at
        timestamptz updated_at
    }
    CLARIFICATION_REQUIREMENT_LINKS {
        uuid clarification_id PK,FK
        uuid requirement_id PK,FK
        uuid project_id FK
        uuid analysis_run_id FK
        timestamptz created_at
    }
    PROJECT_BRIEFS {
        uuid id PK
        uuid project_id FK
        uuid analysis_run_id FK
        int version
        boolean is_current
        varchar source_type
        varchar title
        varchar summary
        jsonb objectives
        jsonb scope_in
        jsonb scope_out
        jsonb target_users
        jsonb constraints
        jsonb assumptions
        timestamptz created_at
        timestamptz updated_at
    }
    DELIVERABLES {
        uuid id PK
        uuid project_id FK
        uuid project_brief_id FK
        varchar deliverable_code
        varchar title
        varchar description
        varchar category
        boolean completed
        timestamptz completed_at
        boolean is_active
        int display_order
        timestamptz created_at
        timestamptz updated_at
    }
    DELIVERABLE_REQUIREMENT_LINKS {
        uuid deliverable_id PK,FK
        uuid requirement_id PK,FK
        uuid project_id FK
        timestamptz created_at
    }
```

---

## 3. Complete PostgreSQL Schema (9 Tables, Constraints, Indexes & Triggers)

### 3.1 Trigger Functions

```sql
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
```

### 3.2 Tables & Constraints

```sql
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

-- 7. Project Briefs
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

-- 8. Deliverables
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
```

### 3.3 Indexes & Triggers

```sql
-- Partial unique & lookup indexes
CREATE INDEX idx_projects_user_updated ON public.projects (user_id, updated_at DESC);
CREATE INDEX idx_projects_status ON public.projects (status);
CREATE INDEX idx_projects_claim_expires ON public.projects (claim_expires_at) WHERE user_id IS NULL;

CREATE UNIQUE INDEX uq_analysis_runs_current_per_project
    ON public.analysis_runs (project_id) WHERE is_current = TRUE;

CREATE INDEX idx_requirements_run_order ON public.requirements (project_id, analysis_run_id, display_order);
CREATE INDEX idx_requirements_run_status ON public.requirements (analysis_run_id, status);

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

-- Triggers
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
```

---

## 4. Schema-to-Database Mapping

| Pydantic Schema / Field | PostgreSQL Table / Column(s) | Notes |
| --- | --- | --- |
| `ClientRequest.original_text` | `projects.original_text` | `LongTextStr` (1–20,000 chars) |
| `ClientRequest.project_context` | `projects.project_context` | `OptionalContextStr` (<= 5,000 chars) |
| `AnalysisResponse` (counts + snapshot) | `analysis_runs` | `response_snapshot JSONB` + verified count `CHECK` |
| `Requirement` | `requirements` | `req_code` (`REQ-001`), grounding & clarification `CHECK`s |
| `ClarificationQuestion` | `clarification_questions` + `clarification_requirement_links` | `question_code` (`CLR-001`), server-controlled `answered_at` |
| `ProjectBrief` | `project_briefs` | Versioned (`version`, `is_current`, `source_type`) + 6 `JSONB` arrays |
| `DeliverableItem` | `deliverables` + `deliverable_requirement_links` | `deliverable_code` (`DEL-001`), server-controlled `completed_at` |
| `BriefReadyPipelineResponse` | Atomic transaction across project + child tables | Single DB transaction via `asyncpg` |

---

## 5. Anonymous Ownership Lifecycle & Auth Migration Plan

1. **Pre-Auth Server-Side Ownership (`user_id IS NULL`):**
   - FastAPI accesses PostgreSQL exclusively server-side via `asyncpg` (`DATABASE_URL`). No public/anon PostgREST access is permitted.
   - Creating an anonymous project generates a random claim token (`secrets.token_urlsafe(32)`), returns it once to the caller, and stores `claim_token_hash` (SHA-256 hex) + `claim_expires_at` (`now() + interval '7 days'`), enforced by `chk_projects_ownership_claim_state`.
2. **Claiming on Sign-In:**
   - An authenticated claim endpoint validates `claim_token_hash` (constant-time comparison) and `claim_expires_at > now()`, then atomically sets `user_id = auth_user_id`, `claim_token_hash = NULL`, `claim_expires_at = NULL`.
3. **RLS & Cleanup Rollout (`YYYYMMDDHHMMSS_auth_profile_sync_and_rls.sql`):**
   - Enables RLS (`ALTER TABLE ... ENABLE ROW LEVEL SECURITY`) with strict `auth.uid()` ownership policies (`user_id = auth.uid()`). Unclaimed `user_id IS NULL` rows fail closed and are inaccessible to `anon` and `authenticated` clients; expired unclaimed rows can be pruned on schedule.

---

## 6. Migration Plan

1. `supabase/migrations/20261205185300_initial_schema.sql`: Trigger functions, 9 tables, `chk_projects_ownership_claim_state`, composite FKs, indexes, and triggers.
2. `supabase/migrations/YYYYMMDDHHMMSS_auth_profile_sync_and_rls.sql` (Deferred to Auth/RLS phase; see `docs/DATABASE_SECURITY.md`): `auth.users` → `public.users` sync trigger, privilege revocations/`ALTER DEFAULT PRIVILEGES`, and fail-closed RLS policies.

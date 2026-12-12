-- BriefReady Round 3 — Client Document Intelligence (Task 4)
-- Depends on: 20261205185300_initial_schema.sql, 20261205220000_auth_profile_sync_and_rls.sql,
--             20261212151000_round3_features.sql, 20261212160000_brief_version_history.sql
-- Target platform: Supabase PostgreSQL (PostgreSQL 15+ / 17.12)
-- Executed strictly as role `postgres` (never `supabase_admin`).

BEGIN;

-- ============================================================================
-- 1. Expand public.project_documents for private storage, extraction state & attribution
-- ============================================================================

-- Replace only the exact Task 1 inline extraction_status check constraint
ALTER TABLE public.project_documents
    DROP CONSTRAINT project_documents_extraction_status_check;

ALTER TABLE public.project_documents
    ADD COLUMN IF NOT EXISTS storage_key VARCHAR(255) NULL,
    ADD COLUMN IF NOT EXISTS content_sha256 CHAR(64) NULL,
    ADD COLUMN IF NOT EXISTS extracted_text TEXT NULL,
    ADD COLUMN IF NOT EXISTS page_segments JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS error_code VARCHAR(64) NULL,
    ADD COLUMN IF NOT EXISTS error_message VARCHAR(500) NULL,
    ADD COLUMN IF NOT EXISTS processed_at TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

ALTER TABLE public.project_documents
    ADD CONSTRAINT uq_project_documents_project_id
        UNIQUE (project_id, id),
    ADD CONSTRAINT chk_project_documents_extraction_status
        CHECK (
            extraction_status IN (
                'PENDING',
                'PROCESSING',
                'COMPLETED',
                'FAILED',
                'OCR_REQUIRED',
                'UNSUPPORTED'
            )
        ),
    ADD CONSTRAINT chk_project_documents_storage_key
        CHECK (
            storage_key IS NULL
            OR (
                char_length(btrim(storage_key)) BETWEEN 1 AND 255
                AND storage_key ~ '^[A-Za-z0-9/_.-]+$'
                AND storage_key NOT LIKE '%..%'
                AND storage_key NOT LIKE '/%'
            )
        ),
    ADD CONSTRAINT chk_project_documents_content_sha256
        CHECK (content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$'),
    ADD CONSTRAINT chk_project_documents_page_segments
        CHECK (jsonb_typeof(page_segments) = 'array'),
    ADD CONSTRAINT chk_project_documents_error_code
        CHECK (error_code IS NULL OR char_length(btrim(error_code)) BETWEEN 1 AND 64),
    ADD CONSTRAINT chk_project_documents_error_message
        CHECK (error_message IS NULL OR char_length(btrim(error_message)) BETWEEN 1 AND 500),
    ADD CONSTRAINT chk_project_documents_error_consistency
        CHECK (
            (extraction_status IN ('FAILED', 'OCR_REQUIRED', 'UNSUPPORTED'))
            OR (error_code IS NULL AND error_message IS NULL)
        );

-- Deduplicate identical document uploads per project without blocking cross-project uploads
CREATE UNIQUE INDEX uq_project_documents_project_sha256
    ON public.project_documents (project_id, content_sha256)
    WHERE content_sha256 IS NOT NULL;

CREATE TRIGGER trg_project_documents_updated_at
    BEFORE UPDATE ON public.project_documents
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- ============================================================================
-- 2. Extend public.requirements with composite tenant-safe document attribution
-- ============================================================================

ALTER TABLE public.requirements
    ADD COLUMN IF NOT EXISTS source_document_id UUID NULL,
    ADD COLUMN IF NOT EXISTS is_inferred BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE public.requirements
    ADD CONSTRAINT fk_requirements_source_document
        FOREIGN KEY (project_id, source_document_id)
        REFERENCES public.project_documents(project_id, id)
        ON DELETE SET NULL (source_document_id),
    ADD CONSTRAINT chk_requirements_missing_no_source_doc
        CHECK ((status <> 'MISSING') OR (source_document_id IS NULL));

CREATE INDEX idx_requirements_source_document
    ON public.requirements (source_document_id)
    WHERE source_document_id IS NOT NULL;

-- ============================================================================
-- 3. Least-privilege runtime grants for briefready_app (RLS preserved untouched)
-- ============================================================================

GRANT UPDATE (
    analysis_run_id,
    page_count,
    extracted_char_count,
    extraction_status,
    storage_key,
    content_sha256,
    extracted_text,
    page_segments,
    error_code,
    error_message,
    processed_at,
    updated_at
) ON public.project_documents TO briefready_app;

COMMIT;

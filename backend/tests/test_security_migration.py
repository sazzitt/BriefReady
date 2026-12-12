"""Offline static validation tests for Task 4.8.5 security hardening migration."""

import asyncio
import hashlib
import json
import re
import shutil
import socket
import subprocess
import tempfile
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import asyncpg
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"
INITIAL_MIGRATION = MIGRATIONS_DIR / "20261205185300_initial_schema.sql"
SECURITY_MIGRATION = MIGRATIONS_DIR / "20261205220000_auth_profile_sync_and_rls.sql"
ROUND3_MIGRATION = MIGRATIONS_DIR / "20261212151000_round3_features.sql"

NINE_TABLES = [
    "users",
    "projects",
    "analysis_runs",
    "requirements",
    "clarification_questions",
    "clarification_requirement_links",
    "project_briefs",
    "deliverables",
    "deliverable_requirement_links",
]


def _load_sql() -> str:
    assert SECURITY_MIGRATION.is_file(), f"Missing security migration: {SECURITY_MIGRATION}"
    return SECURITY_MIGRATION.read_text(encoding="utf-8")


def _load_round3_sql() -> str:
    assert ROUND3_MIGRATION.is_file(), f"Missing Round 3 migration: {ROUND3_MIGRATION}"
    return ROUND3_MIGRATION.read_text(encoding="utf-8")


def _strip_sql_comments(sql: str) -> str:
    return "\n".join(
        line for line in sql.splitlines() if not line.lstrip().startswith("--")
    )


def _strip_comments_and_bodies(sql: str) -> str:
    no_comments = _strip_sql_comments(sql)
    no_dollars = re.sub(r"\$\$.*?\$\$", "", no_comments, flags=re.DOTALL)
    return re.sub(r"'[^']*'", "", no_dollars)


class TestSecurityMigrationOffline:
    """Validate SQL structure, privileges, helpers, claim transition, and RLS offline."""

    def test_filename_ordering_and_transaction_envelope(self) -> None:
        assert re.fullmatch(r"\d{14}_auth_profile_sync_and_rls\.sql", SECURITY_MIGRATION.name)
        initial_ts = int(INITIAL_MIGRATION.name.split("_", 1)[0])
        security_ts = int(SECURITY_MIGRATION.name.split("_", 1)[0])
        assert security_ts > initial_ts

        sql = _strip_sql_comments(_load_sql())
        assert "BEGIN;" in sql
        assert "COMMIT;" in sql
        assert sql.index("BEGIN;") < sql.index("COMMIT;")

    def test_balanced_parentheses_and_dollar_blocks(self) -> None:
        raw_no_comments = _strip_sql_comments(_load_sql())
        assert raw_no_comments.count("$$") % 2 == 0
        stripped = _strip_comments_and_bodies(_load_sql())
        assert stripped.count("(") == stripped.count(")")

    def test_runtime_role_attributes_and_safe_postgres_grant(self) -> None:
        sql = " ".join(_strip_sql_comments(_load_sql()).split())
        for attr in (
            "NOLOGIN",
            "NOINHERIT",
            "NOBYPASSRLS",
            "NOCREATEDB",
            "NOCREATEROLE",
            "NOREPLICATION",
        ):
            assert attr in sql, f"Missing {attr} on briefready_app"

        assert "GRANT briefready_app TO postgres WITH INHERIT FALSE, SET TRUE;" in sql
        assert "BYPASSRLS;" not in sql

    def test_existing_global_and_public_default_acl_revocations(self) -> None:
        sql = " ".join(_strip_sql_comments(_load_sql()).split())

        for target in ("TABLES", "SEQUENCES", "FUNCTIONS"):
            assert (
                f"REVOKE ALL ON ALL {target} IN SCHEMA public FROM PUBLIC, anon, authenticated;"
                in sql
            )
            assert (
                f"ALTER DEFAULT PRIVILEGES FOR ROLE postgres REVOKE ALL ON {target} FROM PUBLIC, anon, authenticated;"
                in sql
            )
            assert (
                f"ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public REVOKE ALL ON {target} FROM PUBLIC, anon, authenticated;"
                in sql
            )

        assert "FOR ROLE supabase_admin" not in sql
        assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC, anon, authenticated, briefready_app;" in sql

    def test_least_privilege_table_and_column_grants(self) -> None:
        sql = " ".join(_strip_sql_comments(_load_sql()).split())

        assert "GRANT USAGE ON SCHEMA public TO briefready_app;" in sql
        assert "GRANT SELECT, INSERT, UPDATE ON public.users TO briefready_app;" in sql
        assert "GRANT SELECT, INSERT, DELETE ON public.projects TO briefready_app;" in sql
        assert (
            "GRANT UPDATE (title, original_text, project_context, status) ON public.projects TO briefready_app;"
            in sql
        )
        assert (
            "GRANT SELECT, INSERT, DELETE ON public.clarification_requirement_links, public.deliverable_requirement_links TO briefready_app;"
            in sql
        )

        # Ensure table-wide UPDATE is never granted on projects or join tables
        assert "GRANT SELECT, INSERT, UPDATE, DELETE ON public.projects" not in sql
        for forbidden_priv in ("TRUNCATE", "REFERENCES", "TRIGGER", "MAINTAIN"):
            assert f"GRANT {forbidden_priv}" not in sql
            assert f", {forbidden_priv}" not in sql

    def test_five_functions_security_context_search_path_and_execute_grants(self) -> None:
        sql = _strip_sql_comments(_load_sql())
        normalized = " ".join(sql.split())

        expected_functions = [
            "public.actor_uid()",
            "public.actor_claim_hash()",
            "public.projects_actor_owns(",
            "public.claim_anonymous_project(p_project_id UUID)",
            "public.handle_new_auth_user()",
        ]
        for fn in expected_functions:
            assert f"CREATE OR REPLACE FUNCTION {fn}" in normalized, f"Missing function: {fn}"

        assert normalized.count("SET search_path = ''") >= 5
        assert normalized.count("SECURITY INVOKER") == 3
        assert normalized.count("SECURITY DEFINER") == 2

        for sig in (
            "public.actor_uid()",
            "public.actor_claim_hash()",
            "public.projects_actor_owns(UUID, VARCHAR, TIMESTAMPTZ)",
            "public.claim_anonymous_project(UUID)",
            "public.handle_new_auth_user()",
        ):
            assert f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC, anon, authenticated;" in normalized

        for sig in (
            "public.actor_uid()",
            "public.actor_claim_hash()",
            "public.projects_actor_owns(UUID, VARCHAR, TIMESTAMPTZ)",
            "public.claim_anonymous_project(UUID)",
        ):
            assert f"GRANT EXECUTE ON FUNCTION {sig} TO briefready_app;" in normalized

        assert "GRANT EXECUTE ON FUNCTION public.handle_new_auth_user() TO briefready_app" not in normalized

    def test_claim_and_auth_sync_logic_and_trigger(self) -> None:
        sql = _strip_sql_comments(_load_sql())
        normalized = " ".join(sql.split())

        # Claim function checks
        assert "v_claim_hash !~ '^[0-9a-f]{64}$'" in normalized
        assert "FROM public.users u WHERE u.id = v_actor_uid" in normalized
        assert "SET user_id = v_actor_uid, claim_token_hash = NULL, claim_expires_at = NULL" in normalized
        assert "AND claim_expires_at > pg_catalog.now()" in normalized

        # Auth trigger & backfill safety checks (conditional trigger preservation & creation)
        assert "IF v_email IS NULL THEN RETURN NEW; END IF;" in normalized
        assert "NEW.raw_user_meta_data ->> 'name'" in normalized
        assert "200" in normalized
        assert "ON CONFLICT (id) DO UPDATE" in normalized
        assert "WHERE public.users.email IS DISTINCT FROM EXCLUDED.email" in normalized
        assert "ON CONFLICT (email)" not in normalized

        # Compatible existing trigger preservation & incompatible trigger detection
        assert (
            "t.tgname = 'on_auth_user_created_or_updated' "
            "AND t.tgrelid = pg_catalog.to_regclass('auth.users') "
            "AND t.tgfoid = pg_catalog.to_regprocedure('public.handle_new_auth_user()') "
            "AND t.tgtype = 21 "
            "AND t.tgenabled = 'O' "
            "AND NOT t.tgisinternal"
        ) in normalized
        assert "RAISE NOTICE 'Existing auth trigger is correct; preserving it.';" in normalized
        assert (
            "ELSIF EXISTS ( SELECT 1 FROM pg_catalog.pg_trigger AS t "
            "WHERE t.tgname = 'on_auth_user_created_or_updated' "
            "AND t.tgrelid = pg_catalog.to_regclass('auth.users') "
            "AND NOT t.tgisinternal )"
        ) in normalized
        assert "RAISE EXCEPTION 'Existing auth trigger conflicts with expected definition.';" in normalized

        # Dynamic CREATE TRIGGER fallback with exact events and handler
        assert (
            "EXECUTE 'CREATE TRIGGER on_auth_user_created_or_updated "
            "AFTER INSERT OR UPDATE OF email, raw_user_meta_data ON auth.users "
            "FOR EACH ROW "
            "EXECUTE FUNCTION public.handle_new_auth_user()';"
        ) in normalized

    def test_all_nine_tables_have_rls_enabled_and_44_explicit_policies(self) -> None:
        sql = _strip_sql_comments(_load_sql())
        normalized = " ".join(sql.split())

        for table in NINE_TABLES:
            assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;" in normalized

        policy_matches = re.findall(r"(?m)^CREATE POLICY\s+(\w+)\s+", sql)
        assert len(policy_matches) == 44, f"Expected 44 policies, got {len(policy_matches)}"
        assert len(set(policy_matches)) == 44, "Duplicate policy names found"

        # 9 defense-in-depth `TO authenticated` policies + 35 `TO briefready_app` policies
        auth_policies = re.findall(r"CREATE POLICY\s+(\w+)\s+ON\s+public\.\w+\s+FOR\s+SELECT\s+TO\s+authenticated\b", normalized)
        backend_policies = re.findall(r"CREATE POLICY\s+(\w+)\s+ON\s+public\.\w+\s+FOR\s+\w+\s+TO\s+briefready_app\b", normalized)
        assert len(auth_policies) == 9
        assert len(backend_policies) == 35

        # Split non-transition project policies present
        for name in (
            "projects_select_backend_own",
            "projects_insert_backend_authenticated_own",
            "projects_insert_backend_anonymous_own",
            "projects_update_backend_authenticated_own",
            "projects_update_backend_anonymous_own",
            "projects_delete_backend_own",
        ):
            assert name in policy_matches

        # Join tables have no UPDATE policy
        assert "clarification_requirement_links_update_backend_own" not in policy_matches
        assert "deliverable_requirement_links_update_backend_own" not in policy_matches

        # Strictly reject anon policies or unconditional policies
        assert "TO anon" not in normalized
        assert "USING (true)" not in normalized.lower()
        assert "WITH CHECK (true)" not in normalized.lower()

    def test_no_destructive_statements_or_secret_leaks(self) -> None:
        upper = _load_sql().upper()
        for forbidden in (
            "DROP ",
            "TRUNCATE ",
            "DELETE FROM",
            "POSTGRESQL://",
            "GSK_",
            "GRANT ALL ON PUBLIC",
            "TO ANON;",
        ):
            assert forbidden not in upper, f"Forbidden SQL pattern found: {forbidden}"


ROUND3_TABLES = [
    "project_documents",
    "project_share_links",
    "project_brief_reviews",
]


class TestRound3MigrationOffline:
    """Validate Round 3 forward-only migration schema, constraints, immutability, and RLS."""

    def test_filename_ordering_and_transaction_envelope(self) -> None:
        assert re.fullmatch(r"\d{14}_round3_features\.sql", ROUND3_MIGRATION.name)
        security_ts = int(SECURITY_MIGRATION.name.split("_", 1)[0])
        round3_ts = int(ROUND3_MIGRATION.name.split("_", 1)[0])
        assert round3_ts > security_ts

        sql = _strip_sql_comments(_load_round3_sql())
        assert "BEGIN;" in sql
        assert "COMMIT;" in sql
        assert sql.index("BEGIN;") < sql.index("COMMIT;")

    def test_balanced_parentheses_and_dollar_blocks(self) -> None:
        raw_no_comments = _strip_sql_comments(_load_round3_sql())
        assert raw_no_comments.count("$$") % 2 == 0
        stripped = _strip_comments_and_bodies(_load_round3_sql())
        assert stripped.count("(") == stripped.count(")")

    def test_document_intelligence_columns_table_constraints_and_indexes(self) -> None:
        sql = _strip_sql_comments(_load_round3_sql())
        normalized = " ".join(sql.split())

        assert "ADD COLUMN IF NOT EXISTS source_page INTEGER NULL" in normalized
        assert "ADD COLUMN IF NOT EXISTS source_label VARCHAR(120) NULL" in normalized
        assert "ADD CONSTRAINT chk_requirements_source_page CHECK (source_page IS NULL OR source_page >= 1)" in normalized
        assert "ADD CONSTRAINT chk_requirements_source_label CHECK (source_label IS NULL OR char_length(btrim(source_label)) BETWEEN 1 AND 120)" in normalized
        assert "ADD CONSTRAINT chk_requirements_missing_no_source_page CHECK ((status <> 'MISSING') OR (source_page IS NULL))" in normalized

        assert "CREATE TABLE public.project_documents (" in normalized
        for fragment in (
            "project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE",
            "file_format VARCHAR(16) NOT NULL CHECK (file_format IN ('PDF', 'DOCX'))",
            "file_size_bytes INTEGER NOT NULL CHECK (file_size_bytes > 0 AND file_size_bytes <= 26214400)",
            "page_count INTEGER NULL CHECK (page_count IS NULL OR page_count >= 1)",
            "extracted_char_count INTEGER NOT NULL DEFAULT 0 CHECK (extracted_char_count >= 0)",
            "extraction_status VARCHAR(24) NOT NULL DEFAULT 'PENDING' CHECK (extraction_status IN ('PENDING', 'COMPLETED', 'FAILED'))",
            "FOREIGN KEY (project_id, analysis_run_id) REFERENCES public.analysis_runs(project_id, id) ON DELETE SET NULL (analysis_run_id)",
            "CREATE INDEX idx_project_documents_project_created ON public.project_documents (project_id, created_at DESC);",
            "CREATE INDEX idx_project_documents_analysis_run ON public.project_documents (analysis_run_id) WHERE analysis_run_id IS NOT NULL;",
        ):
            assert fragment in normalized, f"Missing document intelligence fragment: {fragment}"

        assert "storage.buckets" not in normalized.lower()
        assert "storage.objects" not in normalized.lower()

    def test_brief_version_metadata_constraints_and_immutability(self) -> None:
        sql = _strip_sql_comments(_load_round3_sql())
        normalized = " ".join(sql.split())

        source_match = re.search(
            r"ADD CONSTRAINT chk_project_briefs_source_type CHECK\s*\(([^)]+)\)",
            normalized,
        )
        assert source_match is not None, "Missing chk_project_briefs_source_type"
        allowed_sources = set(re.findall(r"'([^']+)'", source_match.group(1)))
        assert allowed_sources == {"AI_GENERATED", "USER_EDITED", "CLARIFICATION_SYNC", "RESTORED"}
        assert "INVALID" not in allowed_sources

        for fragment in (
            "ALTER TABLE public.project_briefs DROP CONSTRAINT project_briefs_source_type_check;",
            "ADD COLUMN IF NOT EXISTS revision_note VARCHAR(300) NULL",
            "ADD COLUMN IF NOT EXISTS restored_from_version INTEGER NULL",
            "ADD CONSTRAINT chk_project_briefs_revision_note CHECK (revision_note IS NULL OR char_length(btrim(revision_note)) BETWEEN 1 AND 300)",
            "ADD CONSTRAINT chk_project_briefs_restored_from_version CHECK (restored_from_version IS NULL OR restored_from_version >= 1)",
            "ADD CONSTRAINT uq_project_briefs_project_id_version UNIQUE (project_id, id, version)",
            "CREATE INDEX idx_project_briefs_project_version ON public.project_briefs (project_id, version DESC);",
            "REVOKE UPDATE, DELETE ON public.project_briefs FROM briefready_app;",
            "GRANT UPDATE (is_current) ON public.project_briefs TO briefready_app;",
            "DROP POLICY IF EXISTS project_briefs_delete_backend_own ON public.project_briefs;",
            "CREATE OR REPLACE FUNCTION public.prevent_project_brief_content_overwrite()",
            "CREATE TRIGGER trg_project_briefs_01_immutable_history BEFORE UPDATE ON public.project_briefs",
        ):
            assert fragment in normalized, f"Missing brief versioning fragment: {fragment}"

        assert "LIKE '%source_type%'" not in normalized

    def test_client_review_approval_schema_constraints_and_indexes(self) -> None:
        sql = _strip_sql_comments(_load_round3_sql())
        normalized = " ".join(sql.split())

        assert "ADD COLUMN IF NOT EXISTS approval_status VARCHAR(24) NOT NULL DEFAULT 'NONE'" in normalized
        approval_match = re.search(
            r"ADD CONSTRAINT chk_projects_approval_status CHECK\s*\(([^)]+)\)",
            normalized,
        )
        assert approval_match is not None, "Missing chk_projects_approval_status"
        allowed_approvals = set(re.findall(r"'([^']+)'", approval_match.group(1)))
        assert allowed_approvals == {"NONE", "PENDING_REVIEW", "APPROVED", "CHANGES_REQUESTED"}
        assert "ARCHIVED" not in allowed_approvals
        assert "CREATE INDEX idx_projects_approval_status ON public.projects (approval_status);" in normalized

        for fragment in (
            "CREATE TABLE public.project_share_links (",
            "token_hash VARCHAR(64) NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$')",
            "allow_clarifications BOOLEAN NOT NULL DEFAULT TRUE",
            "is_active BOOLEAN NOT NULL DEFAULT TRUE",
            "expires_at TIMESTAMPTZ NOT NULL",
            "revoked_at TIMESTAMPTZ NULL",
            "CREATE INDEX idx_project_share_links_project_active ON public.project_share_links (project_id, is_active, expires_at DESC);",
            "CREATE TRIGGER trg_project_share_links_set_updated_at BEFORE UPDATE ON public.project_share_links",
            "CREATE TABLE public.project_brief_reviews (",
            "decision VARCHAR(24) NOT NULL CHECK (decision IN ('APPROVED', 'CHANGES_REQUESTED'))",
            "feedback TEXT NULL CHECK (feedback IS NULL OR char_length(btrim(feedback)) BETWEEN 1 AND 5000)",
            "FOREIGN KEY (project_id, project_brief_id, brief_version) REFERENCES public.project_briefs(project_id, id, version) ON DELETE NO ACTION",
            "FOREIGN KEY (project_id, share_link_id) REFERENCES public.project_share_links(project_id, id) ON DELETE SET NULL (share_link_id)",
            "CREATE INDEX idx_project_brief_reviews_project_created ON public.project_brief_reviews (project_id, created_at DESC);",
            "CREATE INDEX idx_project_brief_reviews_brief ON public.project_brief_reviews (project_brief_id, created_at DESC);",
            "CREATE INDEX idx_project_brief_reviews_share_link ON public.project_brief_reviews (share_link_id) WHERE share_link_id IS NOT NULL;",
        ):
            assert fragment in normalized, f"Missing client review fragment: {fragment}"

    def test_new_tables_have_rls_enabled_and_least_privilege_grants(self) -> None:
        sql = _strip_sql_comments(_load_round3_sql())
        normalized = " ".join(sql.split())

        for table in ROUND3_TABLES:
            assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;" in normalized
            assert f"REVOKE ALL ON TABLE public.{table} FROM PUBLIC, anon, authenticated;" in normalized

        # Minimum required privileges for briefready_app
        assert "GRANT SELECT, INSERT, DELETE ON public.project_documents TO briefready_app;" in normalized
        assert "GRANT UPDATE (page_count, extracted_char_count, extraction_status) ON public.project_documents TO briefready_app;" in normalized
        assert "GRANT UPDATE (approval_status) ON public.projects TO briefready_app;" in normalized
        assert "GRANT SELECT, INSERT, DELETE ON public.project_share_links TO briefready_app;" in normalized
        assert (
            "GRANT UPDATE (label, allow_clarifications, is_active, revoked_at, expires_at) ON public.project_share_links TO briefready_app;"
            in normalized
        )
        assert "GRANT SELECT ON public.project_brief_reviews TO briefready_app;" in normalized

        # Ensure forbidden broad grants never appear
        assert "GRANT SELECT, INSERT, UPDATE, DELETE ON public.project_share_links" not in normalized
        assert "GRANT SELECT, INSERT, UPDATE, DELETE ON public.project_brief_reviews" not in normalized
        assert "GRANT INSERT ON public.project_brief_reviews" not in normalized
        assert "GRANT UPDATE ON public.projects" not in normalized
        assert "BYPASSRLS" not in normalized
        for forbidden_priv in ("TRUNCATE", "REFERENCES", "TRIGGER", "MAINTAIN"):
            assert f"GRANT {forbidden_priv}" not in normalized
            assert f", {forbidden_priv}" not in normalized

    def test_rls_policies_enforce_owner_isolation_and_fail_closed_share_scope(self) -> None:
        sql = _strip_sql_comments(_load_round3_sql())
        normalized = " ".join(sql.split())

        policy_matches = re.findall(r"(?m)^CREATE POLICY\s+(\w+)\s+", sql)
        assert len(policy_matches) == 12, f"Expected 12 policies, got {len(policy_matches)}"
        assert len(set(policy_matches)) == 12

        # Owner policies must enforce projects_actor_owns or auth.uid(); never broad anonymous access
        auth_policies = re.findall(
            r"CREATE POLICY\s+(\w+)\s+ON\s+public\.\w+\s+FOR\s+SELECT\s+TO\s+authenticated\b",
            normalized,
        )
        backend_policies = re.findall(
            r"CREATE POLICY\s+(\w+)\s+ON\s+public\.\w+\s+FOR\s+\w+\s+TO\s+briefready_app\b",
            normalized,
        )
        assert len(auth_policies) == 3
        assert len(backend_policies) == 9
        assert normalized.count("public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at)") == 11
        assert "FOR UPDATE TO briefready_app USING" in normalized
        assert "WITH CHECK ( EXISTS ( SELECT 1 FROM public.projects p WHERE p.id = project_share_links.project_id AND public.projects_actor_owns(" in normalized

        # Share-token hash must NOT appear in table RLS policies (preventing column leaks like original_text or cross-table queries)
        policy_section = normalized[normalized.index("CREATE POLICY") : normalized.index("CREATE OR REPLACE FUNCTION public.actor_share_hash()")]
        assert "actor_share_hash" not in policy_section

        assert "TO anon" not in normalized
        assert "USING (true)" not in normalized.lower()
        assert "WITH CHECK (true)" not in normalized.lower()

    def test_share_token_functions_isolated_from_claim_tokens_and_private_fields(self) -> None:
        sql = _strip_sql_comments(_load_round3_sql())
        normalized = " ".join(sql.split())

        share_section = normalized[normalized.index("CREATE OR REPLACE FUNCTION public.actor_share_hash()") :]
        assert "claim_token_hash" not in share_section
        assert "actor_claim_hash" not in share_section
        assert "original_text" not in share_section
        assert "p.project_context" not in share_section
        assert "project_context TEXT" not in share_section
        assert "deliverables" not in share_section
        assert "public.users" not in share_section
        assert "AND r.share_link_id = sl.id" in share_section

        expected_share_fns = [
            ("public.actor_share_hash()", "public.actor_share_hash()"),
            ("public.get_shared_project_context()", "public.get_shared_project_context()"),
            ("public.get_shared_current_brief()", "public.get_shared_current_brief()"),
            ("public.list_shared_clarifications()", "public.list_shared_clarifications()"),
            ("public.list_shared_brief_reviews()", "public.list_shared_brief_reviews()"),
            (
                "public.answer_shared_clarification(",
                "public.answer_shared_clarification(UUID, BOOLEAN, VARCHAR)",
            ),
            (
                "public.submit_shared_brief_review(",
                "public.submit_shared_brief_review(VARCHAR, VARCHAR, VARCHAR, TEXT)",
            ),
        ]
        for decl, sig in expected_share_fns:
            assert f"CREATE OR REPLACE FUNCTION {decl}" in share_section
            assert f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC, anon, authenticated;" in share_section
            assert f"GRANT EXECUTE ON FUNCTION {sig} TO briefready_app;" in share_section

        assert share_section.count("SET search_path = ''") == 7
        assert share_section.count("SECURITY DEFINER") == 6
        assert share_section.count("SECURITY INVOKER") == 1
        assert "app.share_token_hash" in share_section
        assert "reviewer_email" not in share_section[share_section.index("list_shared_brief_reviews") : share_section.index("answer_shared_clarification")]

    def test_no_destructive_table_drops_or_secrets(self) -> None:
        upper = _load_round3_sql().upper()
        for forbidden in (
            "DROP TABLE",
            "DROP SCHEMA",
            "DROP FUNCTION",
            "TRUNCATE ",
            "DELETE FROM",
            "POSTGRESQL://",
            "GSK_",
            "GRANT ALL ON PUBLIC",
            "TO ANON;",
        ):
            assert forbidden not in upper, f"Forbidden SQL pattern found: {forbidden}"

        drop_policy_matches = re.findall(
            r"DROP POLICY IF EXISTS (\w+) ON (public\.\w+)",
            _load_round3_sql(),
        )
        assert drop_policy_matches == [
            ("project_briefs_delete_backend_own", "public.project_briefs")
        ]


def _find_local_postgres_bin() -> Path | None:
    """Locate local PostgreSQL binaries for disposable integration tests."""
    initdb = shutil.which("initdb")
    if initdb:
        return Path(initdb).parent
    pg_root = Path(r"C:\Program Files\PostgreSQL")
    if pg_root.is_dir():
        for version_dir in sorted(pg_root.iterdir(), reverse=True):
            candidate = version_dir / "bin"
            if (candidate / "initdb.exe").is_file() and (candidate / "pg_ctl.exe").is_file():
                return candidate
    return None


@pytest.fixture(scope="module")
def ephemeral_pg_port() -> Iterator[int]:
    """Start an isolated temporary local PostgreSQL cluster with all 3 migrations applied."""
    pg_bin = _find_local_postgres_bin()
    if pg_bin is None:
        pytest.skip("Local PostgreSQL binaries not available for integration tests.")

    initdb_bin = str(pg_bin / ("initdb.exe" if (pg_bin / "initdb.exe").is_file() else "initdb"))
    pg_ctl_bin = str(pg_bin / ("pg_ctl.exe" if (pg_bin / "pg_ctl.exe").is_file() else "pg_ctl"))

    with tempfile.TemporaryDirectory(prefix="briefready_pg_") as tmp_dir:
        data_dir = Path(tmp_dir) / "data"
        log_file = Path(tmp_dir) / "postgres.log"
        subprocess.run(
            [initdb_bin, "-D", str(data_dir), "-U", "postgres", "-A", "trust", "--encoding=UTF8", "--no-locale"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])

        subprocess.run(
            [pg_ctl_bin, "-D", str(data_dir), "-l", str(log_file), "-o", f"-h 127.0.0.1 -p {port}", "start"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            async def _bootstrap() -> None:
                conn = await asyncpg.connect(
                    host="127.0.0.1", port=port, user="postgres", database="postgres"
                )
                try:
                    await conn.execute(
                        """
                        DO $$
                        BEGIN
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                                CREATE ROLE anon NOLOGIN;
                            END IF;
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                                CREATE ROLE authenticated NOLOGIN;
                            END IF;
                        END $$;
                        CREATE SCHEMA IF NOT EXISTS auth;
                        CREATE TABLE IF NOT EXISTS auth.users (
                            id UUID PRIMARY KEY,
                            email VARCHAR(320),
                            raw_user_meta_data JSONB DEFAULT '{}'::jsonb
                        );
                        CREATE OR REPLACE FUNCTION auth.uid()
                        RETURNS UUID LANGUAGE sql STABLE AS $$ SELECT NULL::uuid; $$;
                        """
                    )
                    for mig_path in (INITIAL_MIGRATION, SECURITY_MIGRATION, ROUND3_MIGRATION):
                        await conn.execute(mig_path.read_text(encoding="utf-8"))
                finally:
                    await conn.close()

            asyncio.run(_bootstrap())
            yield port
        finally:
            subprocess.run(
                [pg_ctl_bin, "-D", str(data_dir), "-m", "immediate", "stop"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


async def _set_backend_context(
    conn: asyncpg.Connection,
    *,
    actor_user_id: uuid.UUID | None = None,
    claim_token_hash: str | None = None,
    share_token_hash: str | None = None,
) -> None:
    await conn.execute("SET LOCAL ROLE briefready_app")
    await conn.execute(
        "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
        "pg_catalog.set_config('app.claim_token_hash', $2, true), "
        "pg_catalog.set_config('app.share_token_hash', $3, true)",
        str(actor_user_id) if actor_user_id else "",
        claim_token_hash or "",
        share_token_hash or "",
    )


async def _seed_user_project_and_brief(
    conn: asyncpg.Connection,
    *,
    email_suffix: str,
    title: str = "Demo Project",
    original_text: str = "Confidential raw email request text.",
    project_context: str = "PRIVATE_INTERNAL_AGENCY_CONTEXT",
    with_clarification: bool = True,
) -> dict[str, object]:
    user_id = uuid.uuid4()
    await conn.execute(
        "INSERT INTO auth.users (id, email, raw_user_meta_data) VALUES ($1, $2, $3::jsonb)",
        user_id,
        f"owner-{email_suffix}@example.com",
        json.dumps({"full_name": f"Owner {email_suffix}"}),
    )

    async with conn.transaction():
        await _set_backend_context(conn, actor_user_id=user_id)
        project_id = await conn.fetchval(
            "INSERT INTO public.projects (user_id, title, original_text, project_context, status) "
            "VALUES ($1, $2, $3, $4, 'IN_CLARIFICATION') RETURNING id",
            user_id,
            title,
            original_text,
            project_context,
        )
        run1_id = await conn.fetchval(
            "INSERT INTO public.analysis_runs "
            "(project_id, version, model_name, total_requirements, confirmed_count, unclear_count, missing_count, response_snapshot, is_current) "
            "VALUES ($1, 1, 'groq-test', 1, 1, 0, 0, '{}'::jsonb, FALSE) RETURNING id",
            project_id,
        )
        run2_id = await conn.fetchval(
            "INSERT INTO public.analysis_runs "
            "(project_id, version, model_name, total_requirements, confirmed_count, unclear_count, missing_count, response_snapshot, is_current) "
            "VALUES ($1, 2, 'groq-test', 1, 0, 1, 0, '{}'::jsonb, TRUE) RETURNING id",
            project_id,
        )
        old_clr_id = await conn.fetchval(
            "INSERT INTO public.clarification_questions "
            "(project_id, analysis_run_id, question_code, question, priority, reason) "
            "VALUES ($1, $2, 'Q-OLD', 'Old run question?', 'LOW', 'Historical run') RETURNING id",
            project_id,
            run1_id,
        )
        curr_clr_id = None
        if with_clarification:
            curr_clr_id = await conn.fetchval(
                "INSERT INTO public.clarification_questions "
                "(project_id, analysis_run_id, question_code, question, priority, reason) "
                "VALUES ($1, $2, 'Q-CURR', 'What is target launch date?', 'HIGH', 'Timeline unclear') RETURNING id",
                project_id,
                run2_id,
            )
        brief_v1_id = await conn.fetchval(
            "INSERT INTO public.project_briefs "
            "(project_id, analysis_run_id, version, is_current, source_type, title, summary) "
            "VALUES ($1, $2, 1, FALSE, 'AI_GENERATED', 'Brief v1', 'Initial summary v1') RETURNING id",
            project_id,
            run1_id,
        )
        brief_v2_id = await conn.fetchval(
            "INSERT INTO public.project_briefs "
            "(project_id, analysis_run_id, version, is_current, source_type, title, summary, revision_note) "
            "VALUES ($1, $2, 2, TRUE, 'USER_EDITED', 'Brief v2', 'Updated summary v2', 'Client scope update') RETURNING id",
            project_id,
            run2_id,
        )

    return {
        "user_id": user_id,
        "project_id": project_id,
        "run1_id": run1_id,
        "run2_id": run2_id,
        "old_clr_id": old_clr_id,
        "curr_clr_id": curr_clr_id,
        "brief_v1_id": brief_v1_id,
        "brief_v2_id": brief_v2_id,
    }


class TestRound3PostgresIntegration:
    """Real PostgreSQL integration tests verifying RLS, triggers, FKs, and RPC isolation."""

    def test_rls_enabled_on_all_twelve_tables_in_postgres_catalog(
        self, ephemeral_pg_port: int
    ) -> None:
        async def _run() -> None:
            conn = await asyncpg.connect(
                host="127.0.0.1", port=ephemeral_pg_port, user="postgres", database="postgres"
            )
            try:
                rows = await conn.fetch(
                    "SELECT tablename, rowsecurity FROM pg_catalog.pg_tables "
                    "WHERE schemaname = 'public'"
                )
                rls_map = {r["tablename"]: r["rowsecurity"] for r in rows}
                expected_tables = set(NINE_TABLES) | set(ROUND3_TABLES)
                assert expected_tables.issubset(rls_map.keys())
                for tbl in expected_tables:
                    assert rls_map[tbl] is True, f"RLS disabled on {tbl}"
            finally:
                await conn.close()

        asyncio.run(_run())

    def test_document_defaults_to_pending_and_column_update_bounds(
        self, ephemeral_pg_port: int
    ) -> None:
        async def _run() -> None:
            conn = await asyncpg.connect(
                host="127.0.0.1", port=ephemeral_pg_port, user="postgres", database="postgres"
            )
            try:
                seed = await _seed_user_project_and_brief(conn, email_suffix="doc")
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    doc_row = await conn.fetchrow(
                        "INSERT INTO public.project_documents "
                        "(project_id, analysis_run_id, filename, mime_type, file_format, file_size_bytes) "
                        "VALUES ($1, $2, 'scope.pdf', 'application/pdf', 'PDF', 2048) "
                        "RETURNING id, extraction_status, page_count, extracted_char_count",
                        seed["project_id"],
                        seed["run2_id"],
                    )
                    assert doc_row is not None
                    assert doc_row["extraction_status"] == "PENDING"
                    assert doc_row["page_count"] is None
                    assert doc_row["extracted_char_count"] == 0

                    updated = await conn.fetchrow(
                        "UPDATE public.project_documents "
                        "SET extraction_status = 'COMPLETED', page_count = 4, extracted_char_count = 1500 "
                        "WHERE id = $1 RETURNING extraction_status, page_count, extracted_char_count",
                        doc_row["id"],
                    )
                    assert updated["extraction_status"] == "COMPLETED"
                    assert updated["page_count"] == 4
                    assert updated["extracted_char_count"] == 1500

                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    with pytest.raises(asyncpg.InsufficientPrivilegeError):
                        await conn.execute(
                            "UPDATE public.project_documents SET filename = 'tampered.pdf' WHERE id = $1",
                            doc_row["id"],
                        )

                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    with pytest.raises(asyncpg.CheckViolationError):
                        await conn.execute(
                            "INSERT INTO public.project_documents "
                            "(project_id, filename, mime_type, file_format, file_size_bytes) "
                            "VALUES ($1, 'bad.txt', 'text/plain', 'TXT', 100)",
                            seed["project_id"],
                        )

                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    with pytest.raises(asyncpg.CheckViolationError):
                        await conn.execute(
                            "INSERT INTO public.requirements "
                            "(project_id, analysis_run_id, req_code, title, description, status, source_text, source_page, clarification_needed) "
                            "VALUES ($1, $2, 'REQ-BAD1', 'Bad Page', 'Desc', 'CONFIRMED', 'Excerpt', 0, FALSE)",
                            seed["project_id"],
                            seed["run2_id"],
                        )
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    with pytest.raises(asyncpg.CheckViolationError):
                        await conn.execute(
                            "INSERT INTO public.requirements "
                            "(project_id, analysis_run_id, req_code, title, description, status, source_text, source_page, clarification_needed) "
                            "VALUES ($1, $2, 'REQ-BAD2', 'Missing Page', 'Desc', 'MISSING', NULL, 2, TRUE)",
                            seed["project_id"],
                            seed["run2_id"],
                        )
            finally:
                await conn.close()

        asyncio.run(_run())

    def test_brief_immutability_fk_on_delete_set_null_and_revoked_delete(
        self, ephemeral_pg_port: int
    ) -> None:
        async def _run() -> None:
            conn = await asyncpg.connect(
                host="127.0.0.1", port=ephemeral_pg_port, user="postgres", database="postgres"
            )
            try:
                seed = await _seed_user_project_and_brief(conn, email_suffix="immut")

                # Current-version rotation (TRUE -> FALSE) succeeds for owner
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    await conn.execute(
                        "UPDATE public.project_briefs SET is_current = FALSE WHERE id = $1",
                        seed["brief_v2_id"],
                    )
                    await conn.execute(
                        "INSERT INTO public.project_briefs "
                        "(project_id, analysis_run_id, version, is_current, source_type, title, summary, restored_from_version, revision_note) "
                        "VALUES ($1, $2, 3, TRUE, 'RESTORED', 'Brief v1', 'Initial summary v1', 1, 'Restored v1')",
                        seed["project_id"],
                        seed["run2_id"],
                    )

                # Historical reactivation (FALSE -> TRUE) rejected by immutability trigger
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    with pytest.raises(asyncpg.RaiseError, match="immutable"):
                        await conn.execute(
                            "UPDATE public.project_briefs SET is_current = TRUE WHERE id = $1",
                            seed["brief_v1_id"],
                        )

                # Brief content update blocked by privilege for briefready_app and by trigger for postgres
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    with pytest.raises(asyncpg.InsufficientPrivilegeError):
                        await conn.execute(
                            "UPDATE public.project_briefs SET title = 'Hacked' WHERE id = $1",
                            seed["brief_v1_id"],
                        )
                with pytest.raises(asyncpg.RaiseError, match="immutable"):
                    await conn.execute(
                        "UPDATE public.project_briefs SET objectives = '[\"Tampered\"]'::jsonb WHERE id = $1",
                        seed["brief_v1_id"],
                    )

                # Invalid source_type and invalid approval_status rejected by CHECK constraints
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    with pytest.raises(asyncpg.CheckViolationError):
                        await conn.execute(
                            "INSERT INTO public.project_briefs "
                            "(project_id, version, is_current, source_type, title, summary) "
                            "VALUES ($1, 4, FALSE, 'INVALID_SOURCE', 'X', 'Y')",
                            seed["project_id"],
                        )
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    with pytest.raises(asyncpg.CheckViolationError):
                        await conn.execute(
                            "UPDATE public.projects SET approval_status = 'INVALID_STATE' WHERE id = $1",
                            seed["project_id"],
                        )

                # Direct brief deletion by briefready_app blocked by revoked DELETE privilege
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    with pytest.raises(asyncpg.InsufficientPrivilegeError):
                        await conn.execute(
                            "DELETE FROM public.project_briefs WHERE id = $1",
                            seed["brief_v1_id"],
                        )

                # Existing FK ON DELETE SET NULL (analysis_run_id) works cleanly without breaking immutability
                await conn.execute(
                    "DELETE FROM public.analysis_runs WHERE id = $1",
                    seed["run1_id"],
                )
                cleared_run = await conn.fetchval(
                    "SELECT analysis_run_id FROM public.project_briefs WHERE id = $1",
                    seed["brief_v1_id"],
                )
                assert cleared_run is None
            finally:
                await conn.close()

        asyncio.run(_run())

    def test_review_audit_history_preserved_on_brief_delete_and_cascades_on_project_delete(
        self, ephemeral_pg_port: int
    ) -> None:
        async def _run() -> None:
            conn = await asyncpg.connect(
                host="127.0.0.1", port=ephemeral_pg_port, user="postgres", database="postgres"
            )
            try:
                seed = await _seed_user_project_and_brief(conn, email_suffix="revdel")
                share_hash = hashlib.sha256(b"review-delete-token").hexdigest()
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    await conn.execute(
                        "INSERT INTO public.project_share_links (project_id, token_hash, expires_at) "
                        "VALUES ($1, $2, $3)",
                        seed["project_id"],
                        share_hash,
                        datetime.now(timezone.utc) + timedelta(days=3),
                    )
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=share_hash)
                    row = await conn.fetchrow(
                        "SELECT * FROM public.submit_shared_brief_review($1, $2, $3, $4)",
                        "APPROVED",
                        "Client Reviewer",
                        "client@example.com",
                        "Looks solid.",
                    )
                    assert row is not None

                # Direct brief deletion even as postgres fails because review references it
                with pytest.raises(asyncpg.ForeignKeyViolationError):
                    await conn.execute(
                        "DELETE FROM public.project_briefs WHERE id = $1",
                        seed["brief_v2_id"],
                    )
                assert (
                    await conn.fetchval(
                        "SELECT COUNT(*) FROM public.project_brief_reviews WHERE project_id = $1",
                        seed["project_id"],
                    )
                    == 1
                )

                # Deleting the owning project as briefready_app cascades cleanly across briefs and reviews
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    deleted_id = await conn.fetchval(
                        "DELETE FROM public.projects WHERE id = $1 RETURNING id",
                        seed["project_id"],
                    )
                    assert deleted_id == seed["project_id"]

                assert (
                    await conn.fetchval(
                        "SELECT COUNT(*) FROM public.project_briefs WHERE project_id = $1",
                        seed["project_id"],
                    )
                    == 0
                )
                assert (
                    await conn.fetchval(
                        "SELECT COUNT(*) FROM public.project_brief_reviews WHERE project_id = $1",
                        seed["project_id"],
                    )
                    == 0
                )
            finally:
                await conn.close()

        asyncio.run(_run())

    def test_share_token_rpcs_isolation_expiry_revocation_and_repeated_reviews(
        self, ephemeral_pg_port: int
    ) -> None:
        async def _run() -> None:
            conn = await asyncpg.connect(
                host="127.0.0.1", port=ephemeral_pg_port, user="postgres", database="postgres"
            )
            try:
                seed_a = await _seed_user_project_and_brief(
                    conn,
                    email_suffix="a",
                    title="Project A",
                    original_text="SECRET_A_RAW_EMAIL",
                    project_context="PRIVATE_INTERNAL_AGENCY_CONTEXT_A",
                )
                seed_b = await _seed_user_project_and_brief(
                    conn,
                    email_suffix="b",
                    title="Project B",
                    original_text="SECRET_B_RAW_EMAIL",
                    project_context="PRIVATE_INTERNAL_AGENCY_CONTEXT_B",
                )

                tok_a_active = hashlib.sha256(b"share-a-active").hexdigest()
                tok_a_expired = hashlib.sha256(b"share-a-expired").hexdigest()
                tok_a_revoked = hashlib.sha256(b"share-a-revoked").hexdigest()
                tok_a_no_clr = hashlib.sha256(b"share-a-noclr").hexdigest()
                anon_claim_hash = hashlib.sha256(b"anon-claim-only").hexdigest()

                now = datetime.now(timezone.utc)
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed_a["user_id"])  # type: ignore[arg-type]
                    await conn.execute(
                        "INSERT INTO public.project_share_links (project_id, token_hash, allow_clarifications, is_active, expires_at) "
                        "VALUES ($1, $2, TRUE, TRUE, $3)",
                        seed_a["project_id"],
                        tok_a_active,
                        now + timedelta(days=5),
                    )
                    await conn.execute(
                        "INSERT INTO public.project_share_links (project_id, token_hash, allow_clarifications, is_active, created_at, expires_at) "
                        "VALUES ($1, $2, TRUE, TRUE, $3, $4)",
                        seed_a["project_id"],
                        tok_a_expired,
                        now - timedelta(hours=2),
                        now - timedelta(minutes=5),
                    )
                    await conn.execute(
                        "INSERT INTO public.project_share_links (project_id, token_hash, allow_clarifications, is_active, expires_at) "
                        "VALUES ($1, $2, TRUE, TRUE, $3)",
                        seed_a["project_id"],
                        tok_a_revoked,
                        now + timedelta(days=5),
                    )
                    await conn.execute(
                        "UPDATE public.project_share_links "
                        "SET is_active = FALSE, revoked_at = pg_catalog.clock_timestamp() "
                        "WHERE token_hash = $1",
                        tok_a_revoked,
                    )
                    await conn.execute(
                        "INSERT INTO public.project_share_links (project_id, token_hash, allow_clarifications, is_active, expires_at) "
                        "VALUES ($1, $2, FALSE, TRUE, $3)",
                        seed_a["project_id"],
                        tok_a_no_clr,
                        now + timedelta(days=5),
                    )

                # Invalid, expired, revoked, and claim-only tokens all fail closed on share RPCs
                for bad_hash in (
                    hashlib.sha256(b"nonexistent").hexdigest(),
                    tok_a_expired,
                    tok_a_revoked,
                    anon_claim_hash,
                ):
                    async with conn.transaction():
                        await _set_backend_context(conn, share_token_hash=bad_hash)
                        assert await conn.fetch("SELECT * FROM public.get_shared_project_context()") == []
                        assert await conn.fetch("SELECT * FROM public.get_shared_current_brief()") == []
                        assert await conn.fetch("SELECT * FROM public.list_shared_clarifications()") == []
                        assert (
                            await conn.fetch(
                                "SELECT * FROM public.answer_shared_clarification($1, TRUE, 'Nope')",
                                seed_a["curr_clr_id"],
                            )
                            == []
                        )
                        assert (
                            await conn.fetch(
                                "SELECT * FROM public.submit_shared_brief_review('APPROVED', 'Tester', NULL, NULL)"
                            )
                            == []
                        )

                # Active share token A has zero direct table access under RLS (fail-closed)
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=tok_a_active)
                    assert await conn.fetch("SELECT * FROM public.projects") == []
                    assert await conn.fetch("SELECT * FROM public.project_briefs") == []
                    assert await conn.fetch("SELECT * FROM public.deliverables") == []
                    assert await conn.fetch("SELECT * FROM public.users") == []

                    # Context + brief RPCs return only sanitized Project A data (never project_context or original_text)
                    ctx = await conn.fetchrow("SELECT * FROM public.get_shared_project_context()")
                    assert ctx is not None
                    assert set(ctx.keys()) == {
                        "project_id",
                        "title",
                        "approval_status",
                        "allow_clarifications",
                        "expires_at",
                    }
                    assert ctx["project_id"] == seed_a["project_id"]
                    assert ctx["title"] == "Project A"
                    assert "project_context" not in ctx.keys()
                    assert "original_text" not in ctx.keys()
                    assert "PRIVATE_INTERNAL_AGENCY_CONTEXT_A" not in [str(v) for v in ctx.values()]

                    brief = await conn.fetchrow("SELECT * FROM public.get_shared_current_brief()")
                    assert brief is not None
                    assert brief["id"] == seed_a["brief_v2_id"]
                    assert brief["version"] == 2
                    assert "PRIVATE_INTERNAL_AGENCY_CONTEXT_A" not in [str(v) for v in brief.values()]

                    # Clarifications scoped to Project A current run only; Project B & old run rejected
                    clrs = await conn.fetch("SELECT * FROM public.list_shared_clarifications()")
                    assert [r["id"] for r in clrs] == [seed_a["curr_clr_id"]]
                    assert (
                        await conn.fetch(
                            "SELECT * FROM public.answer_shared_clarification($1, TRUE, 'Target B')",
                            seed_b["curr_clr_id"],
                        )
                        == []
                    )
                    assert (
                        await conn.fetch(
                            "SELECT * FROM public.answer_shared_clarification($1, TRUE, 'Old run')",
                            seed_a["old_clr_id"],
                        )
                        == []
                    )
                    answered = await conn.fetchrow(
                        "SELECT * FROM public.answer_shared_clarification($1, TRUE, 'Next Friday')",
                        seed_a["curr_clr_id"],
                    )
                    assert answered is not None
                    assert answered["answered"] is True
                    assert answered["answer"] == "Next Friday"

                    # Repeated reviews append audit rows on current version & update latest approval_status
                    rev1 = await conn.fetchrow(
                        "SELECT * FROM public.submit_shared_brief_review('CHANGES_REQUESTED', 'Alice', 'alice@client.test', 'Need timeline detail')"
                    )
                    rev2 = await conn.fetchrow(
                        "SELECT * FROM public.submit_shared_brief_review('APPROVED', 'Alice', 'alice@client.test', 'Approved now')"
                    )
                    assert rev1["brief_version"] == 2
                    assert rev2["brief_version"] == 2
                    assert "reviewer_email" not in rev2.keys()

                    reviews = await conn.fetch("SELECT * FROM public.list_shared_brief_reviews()")
                    assert len(reviews) == 2
                    assert "reviewer_email" not in reviews[0].keys()
                    assert (
                        await conn.fetchrow("SELECT approval_status FROM public.get_shared_project_context()")
                    )["approval_status"] == "APPROVED"

                    # Share token cannot invoke claim_anonymous_project
                    assert (
                        await conn.fetchval(
                            "SELECT public.claim_anonymous_project($1)", seed_a["project_id"]
                        )
                        is None
                    )

                # Oversized inputs fail loudly instead of silent truncation
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=tok_a_active)
                    with pytest.raises(asyncpg.RaiseError, match="2000"):
                        await conn.fetch(
                            "SELECT * FROM public.answer_shared_clarification($1, TRUE, $2)",
                            seed_a["curr_clr_id"],
                            "x" * 2001,
                        )
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=tok_a_active)
                    with pytest.raises(asyncpg.RaiseError, match="5000"):
                        await conn.fetch(
                            "SELECT * FROM public.submit_shared_brief_review('APPROVED', 'Alice', NULL, $1)",
                            "y" * 5001,
                        )

                # Share link with allow_clarifications=FALSE blocks listing and answering clarifications
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=tok_a_no_clr)
                    assert await conn.fetch("SELECT * FROM public.list_shared_clarifications()") == []
                    assert (
                        await conn.fetch(
                            "SELECT * FROM public.answer_shared_clarification($1, TRUE, 'Blocked')",
                            seed_a["curr_clr_id"],
                        )
                        == []
                    )

                # Claim token context cannot read or mutate Project A's share links
                async with conn.transaction():
                    await _set_backend_context(conn, claim_token_hash=anon_claim_hash)
                    assert await conn.fetch("SELECT * FROM public.project_share_links") == []
                    assert await conn.fetch("SELECT * FROM public.project_brief_reviews") == []
                    assert await conn.fetch("SELECT * FROM public.get_shared_project_context()") == []
            finally:
                await conn.close()

        asyncio.run(_run())

    def test_share_link_isolates_reviews_across_sibling_links_and_null_links(
        self, ephemeral_pg_port: int
    ) -> None:
        async def _run() -> None:
            conn = await asyncpg.connect(
                host="127.0.0.1", port=ephemeral_pg_port, user="postgres", database="postgres"
            )
            try:
                seed = await _seed_user_project_and_brief(
                    conn, email_suffix="siblings", title="Shared Isolation Project"
                )
                tok_1 = hashlib.sha256(b"sibling-share-link-1").hexdigest()
                tok_2 = hashlib.sha256(b"sibling-share-link-2").hexdigest()
                tok_3 = hashlib.sha256(b"sibling-share-link-3").hexdigest()
                expires = datetime.now(timezone.utc) + timedelta(days=5)

                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    link1_id = await conn.fetchval(
                        "INSERT INTO public.project_share_links (project_id, token_hash, label, expires_at) "
                        "VALUES ($1, $2, 'Stakeholder 1', $3) RETURNING id",
                        seed["project_id"],
                        tok_1,
                        expires,
                    )
                    link2_id = await conn.fetchval(
                        "INSERT INTO public.project_share_links (project_id, token_hash, label, expires_at) "
                        "VALUES ($1, $2, 'Stakeholder 2', $3) RETURNING id",
                        seed["project_id"],
                        tok_2,
                        expires,
                    )
                    link3_id = await conn.fetchval(
                        "INSERT INTO public.project_share_links (project_id, token_hash, label, expires_at) "
                        "VALUES ($1, $2, 'Deleted Link 3', $3) RETURNING id",
                        seed["project_id"],
                        tok_3,
                        expires,
                    )

                # Submit one review through each link
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=tok_1)
                    await conn.fetchrow(
                        "SELECT * FROM public.submit_shared_brief_review('CHANGES_REQUESTED', 'Reviewer One', NULL, 'Link 1 private feedback')"
                    )
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=tok_2)
                    await conn.fetchrow(
                        "SELECT * FROM public.submit_shared_brief_review('APPROVED', 'Reviewer Two', NULL, 'Link 2 private feedback')"
                    )
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=tok_3)
                    await conn.fetchrow(
                        "SELECT * FROM public.submit_shared_brief_review('CHANGES_REQUESTED', 'Reviewer Three', NULL, 'Orphaned feedback')"
                    )

                # Owner deletes link 3 -> ON DELETE SET NULL (share_link_id) leaves review 3 with share_link_id IS NULL
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    await conn.execute(
                        "DELETE FROM public.project_share_links WHERE id = $1",
                        link3_id,
                    )

                # Link 1 only sees Link 1's review (never Link 2 or NULL share_link_id review)
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=tok_1)
                    rows_1 = await conn.fetch("SELECT * FROM public.list_shared_brief_reviews()")
                    assert len(rows_1) == 1
                    assert rows_1[0]["reviewer_name"] == "Reviewer One"
                    assert rows_1[0]["feedback"] == "Link 1 private feedback"

                # Link 2 only sees Link 2's review (never Link 1 or NULL share_link_id review)
                async with conn.transaction():
                    await _set_backend_context(conn, share_token_hash=tok_2)
                    rows_2 = await conn.fetch("SELECT * FROM public.list_shared_brief_reviews()")
                    assert len(rows_2) == 1
                    assert rows_2[0]["reviewer_name"] == "Reviewer Two"
                    assert rows_2[0]["feedback"] == "Link 2 private feedback"

                # Project owner still sees all 3 reviews in audit history
                async with conn.transaction():
                    await _set_backend_context(conn, actor_user_id=seed["user_id"])  # type: ignore[arg-type]
                    owner_rows = await conn.fetch(
                        "SELECT reviewer_name, share_link_id FROM public.project_brief_reviews "
                        "WHERE project_id = $1 ORDER BY created_at ASC",
                        seed["project_id"],
                    )
                    assert len(owner_rows) == 3
                    assert owner_rows[0]["share_link_id"] == link1_id
                    assert owner_rows[1]["share_link_id"] == link2_id
                    assert owner_rows[2]["share_link_id"] is None
            finally:
                await conn.close()

        asyncio.run(_run())

    def test_round3_preserves_unrelated_project_brief_constraints(
        self, ephemeral_pg_port: int
    ) -> None:
        async def _run() -> None:
            conn = await asyncpg.connect(
                host="127.0.0.1", port=ephemeral_pg_port, user="postgres", database="postgres"
            )
            try:
                pg_version = await conn.fetchval("SELECT version()")
                assert "PostgreSQL" in pg_version

                # Verify unrelated original CHECK constraints remain on project_briefs
                check_rows = await conn.fetch(
                    "SELECT conname, pg_catalog.pg_get_constraintdef(oid) AS def "
                    "FROM pg_catalog.pg_constraint "
                    "WHERE conrelid = 'public.project_briefs'::regclass AND contype = 'c'"
                )
                defs_by_name = {r["conname"]: r["def"] for r in check_rows}
                assert "project_briefs_source_type_check" not in defs_by_name
                assert "chk_project_briefs_source_type" in defs_by_name
                for expected_original in (
                    "project_briefs_version_check",
                    "project_briefs_title_check",
                    "project_briefs_summary_check",
                    "project_briefs_objectives_check",
                    "project_briefs_scope_in_check",
                    "project_briefs_scope_out_check",
                    "project_briefs_target_users_check",
                    "project_briefs_constraints_check",
                    "project_briefs_assumptions_check",
                ):
                    assert expected_original in defs_by_name, f"Missing preserved CHECK {expected_original}"

                # Verify in a clean isolated database that an unrelated CHECK mentioning `source_type` survives Round 3
                await conn.execute("CREATE DATABASE test_narrow_check")
            finally:
                await conn.close()

            isolated = await asyncpg.connect(
                host="127.0.0.1", port=ephemeral_pg_port, user="postgres", database="test_narrow_check"
            )
            try:
                await isolated.execute(
                    """
                    CREATE SCHEMA IF NOT EXISTS auth;
                    CREATE TABLE IF NOT EXISTS auth.users (
                        id UUID PRIMARY KEY,
                        email VARCHAR(320),
                        raw_user_meta_data JSONB DEFAULT '{}'::jsonb
                    );
                    CREATE OR REPLACE FUNCTION auth.uid()
                    RETURNS UUID LANGUAGE sql STABLE AS $$ SELECT NULL::uuid; $$;
                    """
                )
                await isolated.execute(INITIAL_MIGRATION.read_text(encoding="utf-8"))
                await isolated.execute(SECURITY_MIGRATION.read_text(encoding="utf-8"))
                await isolated.execute(
                    "ALTER TABLE public.project_briefs "
                    "ADD CONSTRAINT chk_unrelated_source_type_note "
                    "CHECK (source_type IS NOT NULL AND version >= 1)"
                )
                await isolated.execute(ROUND3_MIGRATION.read_text(encoding="utf-8"))

                names = {
                    r["conname"]
                    for r in await isolated.fetch(
                        "SELECT conname FROM pg_catalog.pg_constraint "
                        "WHERE conrelid = 'public.project_briefs'::regclass AND contype = 'c'"
                    )
                }
                assert "chk_unrelated_source_type_note" in names
                assert "chk_project_briefs_source_type" in names
                assert "project_briefs_source_type_check" not in names
            finally:
                await isolated.close()
                cleanup_conn = await asyncpg.connect(
                    host="127.0.0.1", port=ephemeral_pg_port, user="postgres", database="postgres"
                )
                try:
                    await cleanup_conn.execute("DROP DATABASE IF EXISTS test_narrow_check")
                finally:
                    await cleanup_conn.close()

        asyncio.run(_run())

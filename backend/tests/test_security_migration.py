"""Offline static validation tests for Task 4.8.5 security hardening migration."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"
INITIAL_MIGRATION = MIGRATIONS_DIR / "20261205185300_initial_schema.sql"
SECURITY_MIGRATION = MIGRATIONS_DIR / "20261205220000_auth_profile_sync_and_rls.sql"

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

"""Offline structural validation tests for Task 4.3 initial SQL migration."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"
MIGRATION_FILE = MIGRATIONS_DIR / "20261205185300_initial_schema.sql"


def _load_migration_sql() -> str:
    assert MIGRATION_FILE.is_file(), f"Missing migration file: {MIGRATION_FILE}"
    return MIGRATION_FILE.read_text(encoding="utf-8")


def _strip_sql_comments(sql: str) -> str:
    lines = [line for line in sql.splitlines() if not line.lstrip().startswith("--")]
    return "\n".join(lines)


class TestInitialSchemaMigrationOffline:
    """Verify migration structure, ordering, constraints, triggers, and safety offline."""

    def test_migration_filename_and_transaction_envelope(self) -> None:
        assert re.fullmatch(r"\d{14}_initial_schema\.sql", MIGRATION_FILE.name)
        sql = _load_migration_sql()
        assert "BEGIN;" in sql
        assert "COMMIT;" in sql
        assert sql.index("BEGIN;") < sql.index("COMMIT;")

    def test_balanced_parentheses_quotes_and_dollar_blocks(self) -> None:
        sql = _strip_sql_comments(_load_migration_sql())
        assert sql.count("$$") % 2 == 0
        # Remove $$...$$ function bodies and '...' string literals before checking parens
        without_dollar_blocks = re.sub(r"\$\$.*?\$\$", "", sql, flags=re.DOTALL)
        without_strings = re.sub(r"'[^']*'", "", without_dollar_blocks)
        assert without_strings.count("(") == without_strings.count(")")

    def test_all_nine_tables_created_in_dependency_order(self) -> None:
        sql = _load_migration_sql()
        expected_tables = [
            "public.users",
            "public.projects",
            "public.analysis_runs",
            "public.requirements",
            "public.clarification_questions",
            "public.clarification_requirement_links",
            "public.project_briefs",
            "public.deliverables",
            "public.deliverable_requirement_links",
        ]
        positions = []
        for table in expected_tables:
            match = re.search(rf"CREATE TABLE {re.escape(table)}\s*\(", sql)
            assert match is not None, f"Missing CREATE TABLE {table}"
            positions.append(match.start())
        assert positions == sorted(positions), "Tables are not ordered by FK dependencies"

    def test_strict_ownership_xor_constraint_on_projects(self) -> None:
        sql = _load_migration_sql()
        match = re.search(
            r"CONSTRAINT chk_projects_ownership_claim_state CHECK\s*\((.*?)\)\s*\);",
            sql,
            flags=re.DOTALL,
        )
        assert match is not None, "Missing chk_projects_ownership_claim_state"
        body = " ".join(match.group(1).split())
        assert "user_id IS NULL AND claim_token_hash IS NOT NULL AND claim_expires_at IS NOT NULL" in body
        assert "user_id IS NOT NULL AND claim_token_hash IS NULL AND claim_expires_at IS NULL" in body

    def test_composite_foreign_keys_and_column_level_set_null(self) -> None:
        sql = _load_migration_sql()
        normalized = " ".join(sql.split())

        required_clauses = [
            "FOREIGN KEY (project_id, analysis_run_id) REFERENCES public.analysis_runs(project_id, id) ON DELETE CASCADE",
            "FOREIGN KEY (project_id, analysis_run_id, clarification_id) REFERENCES public.clarification_questions(project_id, analysis_run_id, id) ON DELETE CASCADE",
            "FOREIGN KEY (project_id, analysis_run_id, requirement_id) REFERENCES public.requirements(project_id, analysis_run_id, id) ON DELETE CASCADE",
            "FOREIGN KEY (project_id, analysis_run_id) REFERENCES public.analysis_runs(project_id, id) ON DELETE SET NULL (analysis_run_id)",
            "FOREIGN KEY (project_id, project_brief_id) REFERENCES public.project_briefs(project_id, id) ON DELETE SET NULL (project_brief_id)",
            "FOREIGN KEY (project_id, deliverable_id) REFERENCES public.deliverables(project_id, id) ON DELETE CASCADE",
            "FOREIGN KEY (project_id, requirement_id) REFERENCES public.requirements(project_id, id) ON DELETE CASCADE",
        ]
        for clause in required_clauses:
            assert clause in normalized, f"Missing FK clause: {clause}"

    def test_all_fourteen_indexes_present(self) -> None:
        sql = _load_migration_sql()
        expected_indexes = [
            "idx_projects_user_updated",
            "idx_projects_status",
            "idx_projects_claim_expires",
            "uq_analysis_runs_current_per_project",
            "idx_requirements_run_order",
            "idx_requirements_run_status",
            "idx_clarifications_run_priority_order",
            "idx_clarifications_project_answered",
            "idx_clarification_links_requirement",
            "uq_project_briefs_current_per_project",
            "uq_deliverables_active_code_per_project",
            "idx_deliverables_project_active_order",
            "idx_deliverables_brief",
            "idx_deliverable_links_requirement",
        ]
        for index_name in expected_indexes:
            assert re.search(
                rf"CREATE\s+(?:UNIQUE\s+)?INDEX\s+{re.escape(index_name)}\b",
                sql,
            ), f"Missing index: {index_name}"

    def test_functions_defined_before_triggers_and_tg_op_logic_present(self) -> None:
        sql = _load_migration_sql()
        fn_names = [
            "public.set_updated_at",
            "public.sync_clarification_timestamps",
            "public.sync_deliverable_timestamps",
        ]
        last_fn_pos = max(sql.index(f"CREATE OR REPLACE FUNCTION {fn}") for fn in fn_names)

        expected_triggers = [
            "trg_users_set_updated_at",
            "trg_projects_set_updated_at",
            "trg_analysis_runs_set_updated_at",
            "trg_requirements_set_updated_at",
            "trg_clarification_questions_01_sync_timestamps",
            "trg_clarification_questions_02_set_updated_at",
            "trg_project_briefs_set_updated_at",
            "trg_deliverables_01_sync_timestamps",
            "trg_deliverables_02_set_updated_at",
        ]
        for trg in expected_triggers:
            pos = sql.index(f"CREATE TRIGGER {trg}")
            assert pos > last_fn_pos, f"Trigger {trg} appears before functions"

        assert sql.index("trg_clarification_questions_01_sync_timestamps") < sql.index(
            "trg_clarification_questions_02_set_updated_at"
        )
        assert sql.index("trg_deliverables_01_sync_timestamps") < sql.index(
            "trg_deliverables_02_set_updated_at"
        )
        assert "TG_OP = 'INSERT'" in sql
        assert "TG_OP = 'UPDATE'" in sql
        assert "OLD.answered = FALSE" in sql
        assert "OLD.answered_at" in sql
        assert "OLD.completed = FALSE" in sql
        assert "OLD.completed_at" in sql

    def test_no_destructive_sql_rls_grants_seed_data_or_secrets(self) -> None:
        sql = _load_migration_sql()
        upper = sql.upper()
        forbidden_patterns = [
            "DROP TABLE",
            "DROP SCHEMA",
            "TRUNCATE ",
            "DELETE FROM",
            "GRANT ALL",
            "TO ANON",
            "TO PUBLIC",
            "CREATE POLICY",
            "ENABLE ROW LEVEL SECURITY",
            "INSERT INTO",
            "POSTGRESQL://",
            "GSK_",
        ]
        for pattern in forbidden_patterns:
            assert pattern not in upper, f"Forbidden SQL pattern found: {pattern}"

# BriefReady Supabase Migrations & Recovery Runbook

Versioned PostgreSQL migrations for BriefReady's database layer, following [DATABASE_ARCHITECTURE.md](../docs/DATABASE_ARCHITECTURE.md) and [DATABASE_SECURITY.md](../docs/DATABASE_SECURITY.md).

---

## 1. Migration Inventory

1. [20261205185300_initial_schema.sql](./migrations/20261205185300_initial_schema.sql) — Creates the 3 trigger functions, 9 base tables, `chk_projects_ownership_claim_state` XOR constraint, composite foreign keys, 14 indexes, and 9 triggers in `public`. Requires PostgreSQL 15+ (target is PostgreSQL `17.12`).
2. [20261205220000_auth_profile_sync_and_rls.sql](./migrations/20261205220000_auth_profile_sync_and_rls.sql) — Revokes inherited `pg_default_acl` grants, configures `ALTER DEFAULT PRIVILEGES`, enables fail-closed Strategy B RLS (`briefready_app`), and sets up `auth.users` -> `public.users` synchronization and `claim_anonymous_project(UUID)`.
3. [20261212151000_round3_features.sql](./migrations/20261212151000_round3_features.sql) *(Pending live deploy)* — Adds Round 3 schema (`project_documents`, `requirements` source attribution, `project_briefs.source_type` expansion, `projects.approval_status`, `project_share_links`, `project_brief_reviews`), least-privilege grants/RLS, `actor_share_hash()`, and 6 `SECURITY DEFINER` share-review RPCs.
4. [20261212160000_brief_version_history.sql](./migrations/20261212160000_brief_version_history.sql) *(Pending live deploy)* — Adds append-only `public.project_brief_versions` immutable snapshots, unique indexing, and mutation-blocking triggers.
5. [20261212170000_document_intelligence.sql](./migrations/20261212170000_document_intelligence.sql) *(Pending live deploy)* — Extends `project_documents` storage/extraction metadata & status constraints (`OCR_REQUIRED`, `UNSUPPORTED`, etc.) and adds `requirements.source_document_id` + `is_inferred`.

For the full Round 3 execution checklist and deployment workflow, see [docs/DEPLOYMENT_AND_MIGRATION_RUNBOOK.md](../docs/DEPLOYMENT_AND_MIGRATION_RUNBOOK.md).

---

## 2. Pre-Execution Operational Gate

> [!IMPORTANT]
> Historical preflight checks (such as Task 4.4) **do not** count as current confirmation. Run a fresh read-only preflight immediately before authorizing or executing any migration.

Before executing any migration against Supabase:

1. **Confirm exact target & file:** Verify exact Supabase project ref (e.g., `iywiziqtcikszcmjxeui`) and exact migration filename (`20261205185300_initial_schema.sql`).
2. **Fresh read-only PostgreSQL preflight:**
   - Verify server version is PostgreSQL 15+ (expected `17.12`, required for column-level `ON DELETE SET NULL`).
   - Verify current `public` schema state (must be empty prior to `20261205185300_initial_schema.sql`; inspect for conflicting objects and row counts before any later migration).
   - Verify migration tracking state (`supabase_migrations.schema_migrations` existence and applied rows).
   - Verify `auth.users` existence and required privileges (`REFERENCES` on `auth.users` for initial schema; `has_table_privilege('postgres', 'auth.users', 'TRIGGER')` prior to authoring/running `YYYYMMDDHHMMSS_auth_profile_sync_and_rls.sql`).
3. **Verify Supabase Data API Exposed Schemas:** Confirm `public` is **removed from Supabase Dashboard → API Settings → Exposed Schemas** before applying `20261205185300_initial_schema.sql` unless `YYYYMMDDHHMMSS_auth_profile_sync_and_rls.sql` will be applied immediately back-to-back in the same maintenance window. (On this project, `pg_default_acl` grants `anon` and `authenticated` table privileges in `public` by default.)
4. **Verify connection method & pooler mode:** Use **Session Pooler (`:5432`)** or a **Direct database connection (`:5432`)** (or Supabase CLI linked over `:5432`/API) for DDL migrations where appropriate. **Do not assume Transaction Pooler port `6543` is suitable for DDL runners or Supabase CLI.**

---

## 3. Initial Migration Failure (`20261205185300_initial_schema.sql`)

- `20261205185300_initial_schema.sql` is wrapped in explicit `BEGIN;` ... `COMMIT;` statements.
- When executed atomically in a single PostgreSQL transaction (for example, one Simple Query script or `psql` transaction block), any statement error rolls back the entire transaction cleanly, leaving zero new objects committed.
- **Do not assume every execution tool preserves transaction boundaries.** Certain SQL Editor workflows, multi-statement splitters, or manually highlighted partial selections can commit earlier statements outside the outer `BEGIN; ... COMMIT;` envelope.
- **Never blindly re-run the migration after a failure.** Always perform a read-only inspection first (`pg_tables`, `pg_proc`, `pg_indexes`, `information_schema.triggers`, and `supabase_migrations.schema_migrations` if present) to confirm whether everything rolled back cleanly or partial objects were committed.

---

## 4. Partial or Non-Transactional Execution Recovery

Use this decision process if a migration runner executed only part of the SQL, selected statements were run manually, `public` contains only a subset of the 9 tables/3 functions/14 indexes/9 triggers, or tracking state disagrees with the schema:

1. **Freeze writes & verify API isolation:** Stop further migration attempts or application traffic, and confirm `public` is not exposed in Supabase Data API Exposed Schemas.
2. **Inspect schema read-only:** Query PostgreSQL system catalogs (`pg_tables`, `pg_constraint`, `pg_indexes`, `pg_proc`, `information_schema.triggers`) to obtain an exact inventory of which objects from `20261205185300_initial_schema.sql` exist and which are absent.
3. **Inspect data presence read-only:** Verify whether any tables already hold rows (`count(*)` / `reltuples`). Never propose destructive cleanup if user/production data exists.
4. **Plan reviewed recovery separately:**
   - *Case A — Clean empty rollback (`0` of `9` tables created):* Resolve the root cause (privilege, connection mode `:5432`, syntax/environment), re-run the pre-execution gate, and obtain authorization to apply cleanly.
   - *Case B — Partial creation with zero data:* Draft an explicit, reviewed, minimal remediation plan (either targeted completion of missing objects or targeted reverse-dependency removal of only the incomplete application objects) and require **separate explicit human authorization** before running any corrective DDL.
   - *Case C — Partial state with existing data:* Only forward-fix additive/idempotent corrective migrations are permitted.

> [!CAUTION]
> This runbook intentionally provides **no blanket destructive cleanup command**. Never copy-paste unreviewed `DROP` scripts during an incident.

---

## 5. Migration Tracking Drift (`supabase_migrations.schema_migrations`)

Three sources of truth must agree:
1. Remote tracking table: `supabase_migrations.schema_migrations`
2. Actual PostgreSQL objects in `public`
3. Committed migration files in `supabase/migrations/`

### CLI vs Direct Execution Behavior

- **Supabase CLI (`supabase db push`):** Automatically creates/updates `supabase_migrations.schema_migrations` when applying `supabase/migrations/*.sql`.
- **Direct SQL Editor or `asyncpg` execution:** Executes SQL DDL in PostgreSQL **without creating or updating `supabase_migrations.schema_migrations`**. If the CLI is adopted later, it will treat `20261205185300` as unapplied unless reconciled.

### Migration Repair Commands & Strict Guardrails

```powershell
# Tracking-metadata commands ONLY (require explicit authorization before running):
supabase migration repair --status applied <version>
supabase migration repair --status reverted <version>
```

> [!WARNING]
> **Critical rules for `supabase migration repair`:**
> - **Metadata only:** `supabase migration repair` updates `supabase_migrations.schema_migrations` only; it **does not** execute, apply, or undo any SQL DDL/DML against `public`.
> - **Never mark `--status applied`** merely to silence a CLI/tracking error when the actual schema objects have not been verified present and complete.
> - **Never mark `--status reverted`** unless you have inspected the live database read-only and verified the migration's schema changes are absent (or separately reverted).
> - Always verify the linked Supabase project ref (`iywiziqtcikszcmjxeui`) and exact migration version (`20261205185300`) before running repair.
> - Require **explicit human authorization** prior to running any `supabase migration repair` command.

---

## 6. Security-Hardening Migration Failure (`YYYYMMDDHHMMSS_auth_profile_sync_and_rls.sql`)

When deploying the deferred hardening migration specified in [DATABASE_SECURITY.md](../docs/DATABASE_SECURITY.md):

1. **Transactional execution:** Wrap `YYYYMMDDHHMMSS_auth_profile_sync_and_rls.sql` in `BEGIN;` ... `COMMIT;` wherever all statements support transactional execution so failures roll back atomically.
2. **Keep `public` unexposed on any failure:** Keep `public` removed from Supabase Data API Exposed Schemas throughout deployment. **Do not restore frontend access or PostgREST exposure after a failed or partially verified hardening migration**, and never use an automatic fallback that leaves `public` tables exposed without verified `REVOKE` + RLS.
3. **`auth.users` trigger permission failure:** Because `auth.users` is owned by `supabase_auth_admin`, if attaching `handle_new_auth_user()` to `auth.users` fails or lacks `TRIGGER` privilege on `postgres`, **stop** and follow the documented fallback in [DATABASE_SECURITY.md Section 6](../docs/DATABASE_SECURITY.md#L224-L233) (privileged attachment path, Supabase Auth Hook, or backend defensive upsert). Never weaken table `REVOKE`s, `ALTER DEFAULT PRIVILEGES`, or RLS policies to bypass the error.
4. **Mandatory verification before restoring exposure:** Before enabling frontend authentication or restoring any Data API exposure, re-verify table/sequence/function privileges, `ALTER DEFAULT PRIVILEGES`, RLS policies on all 9 tables, `auth.users` synchronization, and all **15 scenarios** in [DATABASE_SECURITY.md Section 8](../docs/DATABASE_SECURITY.md#L286-L319).

---

## 7. Destructive Recovery Prohibitions

The following actions are **strictly prohibited**:

- `DROP SCHEMA public CASCADE` (destroys Supabase-managed `public` grants, default ACLs, and extensions/shared state).
- `supabase db reset` against any live/shared Supabase project.
- Broad table, function, or sequence deletions without a reviewed dependency plan and explicit approval.
- Running destructive cleanup merely to make `supabase_migrations.schema_migrations` appear consistent with local files.

Targeted reverse-dependency cleanup (dropping only specific newly created application objects in strict dependency order) may only be considered when **zero production or user data exists**, strictly after read-only inspection and **separate explicit human authorization**. Once valuable or production data exists, recover exclusively through forward-fix migrations.

---

## 8. Recovery Decision Checklist

- [ ] **Halt writes** and confirm `public` is removed from Supabase Data API **Exposed Schemas**.
- [ ] **Verify identity** (`project_ref`, connection host/port `:5432`, exact migration version/filename).
- [ ] **Inspect read-only** (`pg_tables`, `pg_proc`, `pg_indexes`, `pg_constraint`, `information_schema.triggers`, row counts, and `supabase_migrations.schema_migrations`).
- [ ] **Classify incident** (clean rollback vs partial unpopulated state vs tracking drift vs failed hardening migration).
- [ ] **Document exact remediation plan** (forward-fix, authorized metadata `repair`, or zero-data targeted reverse-dependency cleanup — never `DROP SCHEMA public CASCADE` or `supabase db reset`).
- [ ] **Obtain explicit human authorization** before running any corrective SQL or `supabase migration repair`.
- [ ] **Re-verify post-recovery state** (including [DATABASE_SECURITY.md Section 8](../docs/DATABASE_SECURITY.md#L286-L319) security checks if hardening is involved) before resuming traffic or frontend integration.

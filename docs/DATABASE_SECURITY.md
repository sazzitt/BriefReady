# BriefReady — Database Security, RLS & Permission Design

**Status:** Phase 4 — Task 4.8.5 (Synchronized Security Architecture & Authored Migration [20261205220000_auth_profile_sync_and_rls.sql](file:///c:/Users/SAJIT%20THAKUR/OneDrive/Pictures/Desktop/briefready/BriefReady/supabase/migrations/20261205220000_auth_profile_sync_and_rls.sql); live database objects verified; exact migration revision reconciliation pending)
**Target Database:** Supabase PostgreSQL `17.12` (Project ref: `iywiziqtcikszcmjxeui`)
**Schema Reference:** [DATABASE_ARCHITECTURE.md](file:///c:/Users/SAJIT%20THAKUR/OneDrive/Pictures/Desktop/briefready/BriefReady/docs/DATABASE_ARCHITECTURE.md) and [20261205185300_initial_schema.sql](file:///c:/Users/SAJIT%20THAKUR/OneDrive/Pictures/Desktop/briefready/BriefReady/supabase/migrations/20261205185300_initial_schema.sql)
**Prerequisite State:** Neither `20261205185300_initial_schema.sql` nor `20261205220000_auth_profile_sync_and_rls.sql` has been applied yet (`public` schema is currently empty).

---

## 1. Security Posture, Default ACL Scope & Zero-Window Rollout

Preflight inspection of the target Supabase PostgreSQL `17.12` instance established the following baseline:

1. **Observed `pg_default_acl` entries & scopes (`defaclnamespace = 0` vs `public`):**
   - **Global defaults (`defaclnamespace = 0`):** `0` rows exist currently for `postgres` or `supabase_admin`. However, in PostgreSQL, global and schema-specific default ACLs combine additively (`merge_acl`), and a schema-specific `REVOKE` on `IN SCHEMA public` never cancels a global `GRANT`. Additionally, PostgreSQL's built-in `acldefault('f', owner)` grants `PUBLIC` (`0::oid`) `EXECUTE` on functions unless revoked.
   - **Schema-specific defaults (`defaclnamespace = 'public'::regnamespace`):** Separate entries exist for both **`postgres`** (`rolsuper = false`) and **`supabase_admin`** (`rolsuper = true`). Both currently grant `anon`, `authenticated`, and `service_role` table `arwdDxtm` (including PostgreSQL 17 `MAINTAIN`), sequence `rwU`, and function `X` (`EXECUTE`) privileges.
   - Because `postgres` is neither a superuser nor a member of `supabase_admin`, **`postgres` cannot alter `supabase_admin`'s default privileges**. All application migrations must execute strictly as `postgres`, and existing/future `public` object ACLs must be verified independently of creator role.
2. **Data API exposure (`public` vs `graphql_public`):**
   - `public` has been confirmed **not exposed** in Supabase Data API Exposed Schemas; `graphql_public` remains exposed by default.
   - **Mandatory `public` protection:** `REVOKE ALL` on tables/sequences/functions + global and `public` `ALTER DEFAULT PRIVILEGES FOR ROLE postgres` + fail-closed RLS blocks `anon` and `authenticated` access through both PostgREST and `pg_graphql` (`graphql_public`).
   - **Separate GraphQL recommendation:** Because BriefReady does not use GraphQL, remove `graphql_public` from **Supabase Dashboard → Project Settings → Data API → Exposed Schemas** as an independent platform hardening step.
3. **RLS bypass attributes:** Both `postgres` and `service_role` have `rolbypassrls = true` (`BYPASSRLS`).

### Zero-Window Rollout Sequence

1. **Fresh Pre-Migration Preflight (`:5432`):** Re-verify project ref `iywiziqtcikszcmjxeui`, PostgreSQL `17.12`, empty `public` schema, `auth.users` (`REFERENCES` and `TRIGGER` privileges for `postgres`), and confirm `public` remains removed from Supabase Data API **Exposed Schemas**.
2. **Apply Initial Schema:** Execute [20261205185300_initial_schema.sql](file:///c:/Users/SAJIT%20THAKUR/OneDrive/Pictures/Desktop/briefready/BriefReady/supabase/migrations/20261205185300_initial_schema.sql) over Session Pooler/Direct `:5432` inside `BEGIN; ... COMMIT;`.
3. **Apply Security Hardening & Auth Sync Migration:** Immediately apply [20261205220000_auth_profile_sync_and_rls.sql](file:///c:/Users/SAJIT%20THAKUR/OneDrive/Pictures/Desktop/briefready/BriefReady/supabase/migrations/20261205220000_auth_profile_sync_and_rls.sql) over `:5432` inside `BEGIN; ... COMMIT;`.
4. **Verification Gate:** Run the PostgreSQL 17 `pg_catalog.aclexplode`, `pg_roles`/`pg_auth_members`, `pg_policies`, and Section 8 verification checks before enabling backend repositories or frontend authentication.

---

## 2. Entity Ownership Graph (All 9 Tables)

| # | Table | Ownership Anchor | Link to `auth.users(id)` | Cross-Tenant Guardrail |
|---|---|---|---|---|
| 1 | `public.users` | `id` | Direct `REFERENCES auth.users(id) ON DELETE CASCADE` | `id = public.actor_uid()` / `auth.uid()` |
| 2 | `public.projects` | `user_id` (auth) or `claim_token_hash` (anon) | `user_id REFERENCES public.users(id) ON DELETE CASCADE` | `chk_projects_ownership_claim_state` XOR + column-locked `UPDATE` + `claim_anonymous_project(UUID)` |
| 3 | `public.analysis_runs` | `project_id` | Indirect via `public.projects(id)` | `project_id` FK (`ON DELETE CASCADE`) + `UNIQUE (project_id, id)` |
| 4 | `public.requirements` | `project_id`, `analysis_run_id` | Indirect via `public.projects(id)` | Composite FK `(project_id, analysis_run_id) -> analysis_runs(project_id, id)` |
| 5 | `public.clarification_questions` | `project_id`, `analysis_run_id` | Indirect via `public.projects(id)` | Composite FK `(project_id, analysis_run_id) -> analysis_runs(project_id, id)` |
| 6 | `public.clarification_requirement_links` | `project_id`, `analysis_run_id` | Indirect via `public.projects(id)` | Composite FKs to both `clarification_questions` and `requirements` sharing `(project_id, analysis_run_id)` |
| 7 | `public.project_briefs` | `project_id` | Indirect via `public.projects(id)` | Composite FK `(project_id, analysis_run_id) -> analysis_runs(project_id, id) ON DELETE SET NULL (analysis_run_id)` |
| 8 | `public.deliverables` | `project_id` | Indirect via `public.projects(id)` | Composite FK `(project_id, project_brief_id) -> project_briefs(project_id, id) ON DELETE SET NULL (project_brief_id)` |
| 9 | `public.deliverable_requirement_links` | `project_id` | Indirect via `public.projects(id)` | Composite FKs `(project_id, deliverable_id)` and `(project_id, requirement_id)` |

---

## 3. Approved Runtime Role, Default ACLs & GUC Security Model

### Role & Permission Matrix

| Role | Schema Privileges | Table & Sequence Grants | Function `EXECUTE` | RLS Enforcement | Intended Use |
|---|---|---|---|---|---|
| `PUBLIC` (`0::oid`) | No `CREATE` on `public` | **NONE** (`REVOKE ALL`) | **NONE** (`REVOKE ALL`) | Fail-closed | Zero implicit grants |
| `anon` | No `CREATE` on `public` | **NONE** (`REVOKE ALL`) | **NONE** (`REVOKE ALL`) | Enabled (0 policies) | Direct SQL/API access prohibited |
| `authenticated` *(Baseline)* | No `CREATE` on `public` | **NONE** (`REVOKE ALL`; 0 grants) | **NONE** (`REVOKE ALL`) | Enabled (9 defense-in-depth `SELECT` policies) | All reads/writes routed through FastAPI |
| `service_role` | Supabase-managed | Supabase-managed | Supabase-managed | Bypassed (`rolbypassrls = true`) | Never exposed to browser or FastAPI runtime |
| `briefready_app` **(Approved Runtime Role)** | `USAGE` on `public` only (no `CREATE`; no `auth`/`storage`/`vault`) | DML on the 9 tables only (`projects` column-level `UPDATE`; join tables no `UPDATE`; zero `TRUNCATE`, `REFERENCES`, `TRIGGER`, `MAINTAIN`) | Only `actor_uid()`, `actor_claim_hash()`, `projects_actor_owns(...)`, `claim_anonymous_project(UUID)` | **`NOBYPASSRLS`** (enforces all 35 `briefready_app` policies) | Transaction-scoped FastAPI runtime execution role |
| `postgres` **(Migration / Maintenance Role)** | `USAGE, CREATE` on `public` | Table owner | Owner of 8 `public` functions | Bypassed (`rolbypassrls = true`) | DDL migrations (`:5432`) & scheduled expired anon cleanup only |

### `briefready_app` Attributes, Membership Rules & Supavisor `:6543` Design

- **Attributes:** `NOLOGIN NOINHERIT NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION`.
- **Ownership & role memberships:** `briefready_app` owns **zero** database objects and holds **zero** memberships in any privileged or built-in role (`pg_auth_members` where `member = briefready_app` must always be `0` rows). `NOINHERIT` alone does not prevent `SET ROLE` escalation if memberships existed, so zero upward memberships are mandatory.
- **Supavisor `:6543` activation:** `GRANT briefready_app TO postgres WITH INHERIT FALSE, SET TRUE;` allows the pooled `postgres` connection (`rolsuper = false`) on Supavisor port `6543` to switch into `briefready_app` per transaction via `SET LOCAL ROLE briefready_app;` without needing custom Supavisor login provisioning.
- **Residual `RESET ROLE` consideration & future upgrade:** Because `session_user` remains `postgres` under `NOLOGIN` + `SET LOCAL ROLE`, strict `$1, $2` SQL parameterization (never raw interpolation or stacked statements) is mandatory so no caller can inject `RESET ROLE;`. Once Supavisor custom-role auth is tested if desired, `briefready_app` can be upgraded to a dedicated `LOGIN` role without altering any helper functions or RLS policies.

### GUC Trust Boundary

PostgreSQL does **not** verify JWT signatures or raw claim tokens inside GUCs; `app.actor_user_id` and `app.claim_token_hash` are backend-asserted context variables:
1. FastAPI must validate the Supabase JWT (`sub`, signature, issuer/audience, expiration) and run the `public.users` upsert **before** setting `app.actor_user_id`.
2. FastAPI must validate the caller's raw `X-Claim-Token` / `HttpOnly` cookie and compute its lowercase 64-char SHA-256 hex digest server-side **before** setting `app.claim_token_hash` (never trusting client-supplied hashes).
3. Inside `async with conn.transaction():`, FastAPI executes:
   ```sql
   SET LOCAL ROLE briefready_app;
   SELECT pg_catalog.set_config('app.actor_user_id', $1, true),
          pg_catalog.set_config('app.claim_token_hash', $2, true);
   ```
   passing `''` for any inactive identity dimension. **Never** use session-level `SET` (`is_local = false`), never allow SQL interpolation, and always stay inside an explicit `conn.transaction()` block for `:6543` transaction-pooler safety.

### Exact Default ACL & Verification Commands

[20261205220000_auth_profile_sync_and_rls.sql](file:///c:/Users/SAJIT%20THAKUR/OneDrive/Pictures/Desktop/briefready/BriefReady/supabase/migrations/20261205220000_auth_profile_sync_and_rls.sql) revokes existing grants in `public` and executes `ALTER DEFAULT PRIVILEGES FOR ROLE postgres` in **both** global (`defaclnamespace = 0`) and `IN SCHEMA public` scopes for `TABLES`, `SEQUENCES`, and `FUNCTIONS` from `PUBLIC`, `anon`, and `authenticated`. Verify post-migration state using `pg_catalog.aclexplode`:

```sql
-- 1. pg_default_acl check (both postgres and supabase_admin; global=0 and public)
SELECT pg_catalog.pg_get_userbyid(d.defaclrole) AS grantor,
       COALESCE(n.nspname, '<global>') AS schema_name,
       d.defaclobjtype::text AS obj_type,
       CASE WHEN a.grantee = 0::oid THEN 'PUBLIC' ELSE a.grantee::regrole::text END AS grantee_name,
       a.grantee AS grantee_oid,
       a.privilege_type
FROM pg_catalog.pg_default_acl d
LEFT JOIN pg_catalog.pg_namespace n ON n.oid = d.defaclnamespace
CROSS JOIN LATERAL pg_catalog.aclexplode(d.defaclacl) AS a
WHERE (n.nspname IS NULL OR n.nspname = 'public')
  AND a.grantee IN (
      0::oid,
      pg_catalog.to_regrole('anon')::oid,
      pg_catalog.to_regrole('authenticated')::oid,
      pg_catalog.to_regrole('briefready_app')::oid
  )
ORDER BY schema_name, grantor, obj_type, grantee_name, a.privilege_type;

-- 2. Existing public tables, views, matviews, and sequences (covers MAINTAIN & acldefault)
SELECT c.relname AS object_name,
       c.relkind::text AS relkind,
       CASE WHEN a.grantee = 0::oid THEN 'PUBLIC' ELSE a.grantee::regrole::text END AS grantee_name,
       a.privilege_type
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL pg_catalog.aclexplode(
    COALESCE(
        c.relacl,
        pg_catalog.acldefault(CASE WHEN c.relkind = 'S' THEN 'S'::"char" ELSE 'r'::"char" END, c.relowner)
    )
) AS a
WHERE n.nspname = 'public'
  AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
  AND a.grantee IN (
      0::oid,
      pg_catalog.to_regrole('anon')::oid,
      pg_catalog.to_regrole('authenticated')::oid,
      pg_catalog.to_regrole('briefready_app')::oid
  )
ORDER BY c.relkind, c.relname, grantee_name, a.privilege_type;

-- 3. Existing public functions EXECUTE check (catches proacl IS NULL -> PUBLIC=X)
SELECT p.proname AS function_name,
       CASE WHEN a.grantee = 0::oid THEN 'PUBLIC' ELSE a.grantee::regrole::text END AS grantee_name,
       a.privilege_type
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
CROSS JOIN LATERAL pg_catalog.aclexplode(
    COALESCE(p.proacl, pg_catalog.acldefault('f'::"char", p.proowner))
) AS a
WHERE n.nspname = 'public'
  AND a.grantee IN (
      0::oid,
      pg_catalog.to_regrole('anon')::oid,
      pg_catalog.to_regrole('authenticated')::oid,
      pg_catalog.to_regrole('briefready_app')::oid
  )
ORDER BY p.proname, grantee_name, a.privilege_type;

-- 4. Role attributes & upward pg_auth_members escalation check
SELECT rolname, rolsuper, rolinherit, rolcreaterole, rolcreatedb,
       rolcanlogin, rolreplication, rolbypassrls
FROM pg_catalog.pg_roles WHERE rolname = 'briefready_app';

SELECT r.rolname AS granted_role, m.admin_option, m.inherit_option, m.set_option
FROM pg_catalog.pg_auth_members m
JOIN pg_catalog.pg_roles r ON r.oid = m.roleid
JOIN pg_catalog.pg_roles mem ON mem.oid = m.member
WHERE mem.rolname = 'briefready_app';
```

---

## 4. Security Functions & Table-by-Table RLS Matrix (44 Policies Total)

### Five Functions Defined in `20261205220000_auth_profile_sync_and_rls.sql`

1. `public.actor_uid() RETURNS UUID` (`SQL`, `STABLE`, `SECURITY INVOKER`, `SET search_path = ''`) — parses `app.actor_user_id`; blank/unset → `NULL`; malformed UUID → fails closed (`22P02`). `EXECUTE` granted only to `briefready_app`.
2. `public.actor_claim_hash() RETURNS TEXT` (`SQL`, `STABLE`, `SECURITY INVOKER`, `SET search_path = ''`) — reads `app.claim_token_hash`; returns `TEXT` without silent `varchar(64)` truncation only if trimmed length `= 64`, else `NULL`. `EXECUTE` granted only to `briefready_app`.
3. `public.projects_actor_owns(p_user_id UUID, p_claim_token_hash VARCHAR, p_claim_expires_at TIMESTAMPTZ) RETURNS BOOLEAN` (`SQL`, `STABLE`, `SECURITY INVOKER`, `SET search_path = ''`) — single canonical signature matching either authenticated `p_user_id = actor_uid()` or active unexpired `p_claim_token_hash = actor_claim_hash()`. `EXECUTE` granted only to `briefready_app`.
4. `public.claim_anonymous_project(p_project_id UUID) RETURNS UUID` (`PLPGSQL`, `SECURITY DEFINER`, `SET search_path = ''`, owned by `postgres`) — validates `p_project_id`, `actor_uid()`, `actor_claim_hash() ~ '^[0-9a-f]{64}$'`, and `public.users` existence, then atomically sets `user_id = v_actor_uid, claim_token_hash = NULL, claim_expires_at = NULL` where `user_id IS NULL AND claim_token_hash = v_claim_hash AND claim_expires_at > now()`, returning `id` or `NULL` (mapped uniformly by FastAPI to HTTP `404`). `EXECUTE` granted only to `briefready_app`.
5. `public.handle_new_auth_user() RETURNS TRIGGER` (`PLPGSQL`, `SECURITY DEFINER`, `SET search_path = ''`, owned by `postgres`) — skips `NULL`/blank emails safely, extracts/truncates `full_name`/`name` to 200 chars, upserts `public.users` with `WHERE ... IS DISTINCT FROM ...`, and fails closed on cross-user `23505` email conflicts. `EXECUTE` revoked from `PUBLIC, anon, authenticated`.

### Policy Matrix (9 `authenticated` `SELECT` + 35 `briefready_app` Policies; Zero Unconditional Policies)

- **`authenticated` (9 policies):** Defense-in-depth `SELECT` only (`users`: `id = (SELECT auth.uid())`; `projects`: `user_id IS NOT NULL AND user_id = (SELECT auth.uid())`; 7 child/link tables: `EXISTS (SELECT 1 FROM public.projects p WHERE p.id = <table>.project_id AND p.user_id IS NOT NULL AND p.user_id = (SELECT auth.uid()))`).
- **`briefready_app` (35 policies, `NOBYPASSRLS`):**
  - `public.users` (3): `SELECT`, `INSERT`, `UPDATE` scoped to `id = public.actor_uid()`.
  - `public.projects` (6): `SELECT` (`projects_actor_owns(...)`), split non-transition `INSERT` (authenticated OR active anonymous), split non-transition `UPDATE` (authenticated stays authenticated; anonymous stays active anonymous—**plus column-level `UPDATE (title, original_text, project_context, status)` blocking `user_id`/`claim_token_hash`/`claim_expires_at` mutation**), and `DELETE` (`projects_actor_owns(...)`).
  - `analysis_runs`, `requirements`, `clarification_questions`, `project_briefs`, `deliverables` (20 = 5 × 4): `SELECT`, `INSERT`, `UPDATE` (`USING` & `WITH CHECK`), `DELETE` scoped to parent `EXISTS (SELECT 1 FROM public.projects p WHERE p.id = <table>.project_id AND public.projects_actor_owns(p.user_id, p.claim_token_hash, p.claim_expires_at))`.
  - `clarification_requirement_links`, `deliverable_requirement_links` (6 = 2 × 3): `SELECT`, `INSERT`, `DELETE` scoped to parent `public.projects` `EXISTS` (no `UPDATE` privilege or policy).

---

## 5. Anonymous Project & Claim-Token Security Model

1. **Zero client SQL visibility:** `user_id IS NULL` rows are blocked from `PUBLIC`, `anon`, and `authenticated` via `REVOKE ALL` and `user_id IS NOT NULL` RLS predicates. `claim_token_hash` is never serialized in API DTOs.
2. **Cryptographic issuance & transport:** FastAPI issues `secrets.token_urlsafe(32)` once over HTTPS (`X-Claim-Token` or `HttpOnly; SameSite=Lax; Secure` cookie), sets `claim_expires_at = now() + interval '7 days'`, and persists only lowercase 64-char SHA-256 hex `claim_token_hash`.
3. **Uniform HTTP `404` & `claim_anonymous_project(UUID)`:** Pre-auth FastAPI lookups verify `hmac.compare_digest`; invalid token, expired token, already-claimed project, claim replay, and nonexistent `project_id` all return identical HTTP `404 Not Found` (`{"detail": "Project not found."}`). Sign-in claiming verifies JWT + claim hash, runs the defensive `public.users` upsert, binds both GUCs inside `conn.transaction()`, and invokes `SELECT public.claim_anonymous_project($1)`.
4. **Rate limiting & scheduled cleanup:** Enforce per-IP and per-project rate limits on anonymous endpoints; run scheduled expired-row purge (`DELETE FROM public.projects WHERE user_id IS NULL AND claim_expires_at < now()`) strictly under `postgres`/maintenance tooling, never `briefready_app`.

---

## 6. `public.users` Synchronization with `auth.users`

- **Trigger privilege preflight:** Task 4.7 verified `postgres` holds `REFERENCES = true` and `TRIGGER = true` on `supabase_auth_admin`-owned `auth.users`.
- **Safe trigger & aligned backend defensive upsert:** Both `public.handle_new_auth_user()` (with idempotent backfill) and FastAPI's defensive pre-claim upsert normalize email/name (`left(..., 320)`, `left(NULLIF(btrim(...), ''), 200)` supporting OAuth `name`), skip `NULL`/blank email in the trigger without breaking non-email signups, and use identical `ON CONFLICT (id) DO UPDATE ... WHERE ... IS DISTINCT FROM ...` semantics.
- **Duplicate-email (`23505`) fail-closed policy:** Cross-user `public.users_email_key` (`23505`) collisions fail explicitly and roll back rather than merging or overwriting profiles (`ON CONFLICT (email)` is forbidden). Keep unique-email enforcement active in Supabase Auth and monitor `23505` / Auth-DB drift alerts.

---

## 7. Backend-Only Operations Boundary

1. **Tenant context transaction wrapper (future `backend/app/db/`):** Every repository operation must run inside `async with conn.transaction():` after `SET LOCAL ROLE briefready_app;` + parameterized `set_config(..., true)`.
2. **Anonymous lifecycle & claiming:** Token generation, constant-time validation, `claim_anonymous_project(UUID)` execution, and expired purge.
3. **AI pipeline persistence & state transitions:** `POST /api/v1/generate`, `version`/`is_current` rotation, `projects.status` transitions, `public.users` upserts, and soft-archiving `deliverables`.

---

## 8. Security Verification & Test Scenarios

After applying `20261205185300_initial_schema.sql` and `20261205220000_auth_profile_sync_and_rls.sql`, verify all 19 scenarios (against safe test transactions/staging):

1. **Anonymous role SQL denial (`anon`)** and **PostgREST / `graphql_public` HTTP/RPC denial** (`42501`/`401`/`403`/`404`).
2. **PG 17 `pg_catalog.aclexplode` audit (`PUBLIC 0::oid`, `anon`, `authenticated`, `briefready_app`, `MAINTAIN`, sequences, functions)** and **`postgres` global/`public` `ALTER DEFAULT PRIVILEGES` temp-table regression**.
3. **Role & membership audit (`pg_roles` + `pg_auth_members`)** confirming `briefready_app` holds 0 parent roles and only `postgres` holds `briefready_app` (`inherit_option=false`, `set_option=true`).
4. **Cross-user `projects` & child/link isolation** (authenticated User A vs User B).
5. **Valid authenticated owner & valid anonymous claim-token CRUD** under `SET LOCAL ROLE briefready_app` + `set_config(..., true)`.
6. **`NULL` / blank / malformed GUC fail-closed checks** (`NULL` `actor_uid()` / `auth.uid()`, malformed non-UUID `22P02`, >64-char `actor_claim_hash()` → `NULL`, empty GUCs see `0` rows).
7. **Authenticated project ownership downgrade attempt** (`UPDATE public.projects SET user_id = NULL, ...` as `briefready_app` → blocked `42501` by column grants + `projects_update_authenticated_own`).
8. **Anonymous claim-token replacement & expiry extension attempt** (`UPDATE public.projects SET claim_token_hash = ..., claim_expires_at = '2099-01-01'` → blocked `42501` by column grants + `projects_update_anonymous_own`).
9. **Unauthorized ownership transfer attempt** (`UPDATE SET user_id = <other>` or `claim_anonymous_project` with wrong/missing GUCs → blocked `42501` / returns `NULL`).
10. **Claim replay & concurrent claim attempts** via `public.claim_anonymous_project(UUID)` (winner claims `p_project_id`; replay & concurrent losers return `NULL` → `404`).
11. **Token brute-force & uniform HTTP `404` oracle verification**.
12. **Cross-project / cross-run link insertion rejection** (`23503` composite FKs + RLS).
13. **Detached `ON DELETE SET NULL` brief/deliverable isolation**.
14. **`RESET ROLE` / privileged role escalation check** (`SET ROLE postgres|service_role|supabase_admin` fails for `briefready_app`; parameterization rejects stacked statements).
15. **Transaction-pooler `:6543` GUC & role reset across `COMMIT`/`ROLLBACK`**.
16. **`NULL`/blank `auth.users.email` resilience** (`handle_new_auth_user()` skips without `23502`).
17. **`full_name` whitespace/`name` fallback/`>200`-char truncation** (`22001` avoided) and **`IS DISTINCT FROM` no-op update preservation**.
18. **Cross-user `23505` duplicate-email fail-closed check** (no profile hijack/merge).
19. **Server-controlled timestamps & `auth.users` cascade delete integrity**.

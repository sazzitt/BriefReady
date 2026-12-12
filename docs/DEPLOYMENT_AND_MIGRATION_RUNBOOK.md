# BriefReady — Database Migration & Production Deployment Runbook

> [!IMPORTANT]
> **Production Safety Gate:** No live Supabase migrations, Render redeploys, Vercel deploys, or GitHub pushes have been performed automatically in Tasks 1–8. Applying DDL migrations to the live Supabase project requires **explicit owner authorization**, a fresh backup, and a live read-only preflight check first.

---

## 1. Database Migration Inventory & Execution Order

All migrations under `supabase/migrations/` are strictly timestamp-ordered and forward-only:

| Order | Filename | Scope & Key Changes | Live DB Status |
| --- | --- | --- | --- |
| `1` | [20261205185300_initial_schema.sql](../supabase/migrations/20261205185300_initial_schema.sql) | Core 9 tables, triggers, constraints, composite FKs, 14 indexes | Applied (Base) |
| `2` | [20261205220000_auth_profile_sync_and_rls.sql](../supabase/migrations/20261205220000_auth_profile_sync_and_rls.sql) | `briefready_app` (`NOLOGIN NOBYPASSRLS`), `ALTER DEFAULT PRIVILEGES`, Strategy B RLS & `claim_anonymous_project` | Applied (Base) |
| `3` | [20261212151000_round3_features.sql](../supabase/migrations/20261212151000_round3_features.sql) | `project_documents` base table, `requirements.source_page`/`source_label`, brief `source_type` expansion, `projects.approval_status`, `project_share_links`, `project_brief_reviews`, `actor_share_hash()`, and 6 `SECURITY DEFINER` share RPCs | **Pending** |
| `4` | [20261212160000_brief_version_history.sql](../supabase/migrations/20261212160000_brief_version_history.sql) | Immutable `public.project_brief_versions` snapshots table, unique version index, append-only immutability triggers, owner RLS & `briefready_app` grants | **Pending** |
| `5` | [20261212170000_document_intelligence.sql](../supabase/migrations/20261212170000_document_intelligence.sql) | Adds storage/extraction columns on `project_documents`, updates extraction status check constraints (`PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`, `OCR_REQUIRED`, `UNSUPPORTED`), and links `requirements.source_document_id` + `is_inferred` (`ON DELETE SET NULL`) | **Pending** |

### Why Exact Order Matters
- Migration `3` (`20261212151000`) creates `project_documents` and defines `projects_actor_owns(...)` policies needed before later additions.
- Migration `4` (`20261212160000`) references `public.projects` and `public.project_briefs` composite FKs established in `1` and `source_type` values expanded in `3`.
- Migration `5` (`20261212170000`) alters `public.project_documents` and `public.requirements` columns created in `1` and `3`.

### PostgreSQL Compatibility
- Targets PostgreSQL **15+** (tested on **Supabase PostgreSQL 17.12** and **local PostgreSQL 18.x**), required for column-specific `ON DELETE SET NULL (<col>)` foreign keys.

---

## 2. Database Migration Execution Procedure (When Owner Authorizes)

### Step A — Pre-Migration Backup & Preflight (Read-Only)
1. **Create Backup:** Capture a Supabase manual snapshot / logical backup (`pg_dump`) via Supabase Dashboard before running any DDL.
2. **Use Session Pooler / Direct (`:5432`) as `postgres`:** Never run DDL through Transaction Pooler `:6543` and never execute piecemeal highlighted selections.
3. **Read-only inspection before applying:**
   - Confirm `SELECT version();` shows PostgreSQL 15+.
   - Confirm which tables and versions already exist in `supabase_migrations.schema_migrations` vs `pg_tables WHERE schemaname = 'public'`.
   - Verify `public` remains excluded from **Supabase Dashboard → API Settings → Exposed Schemas**.

### Step B — Apply Pending Round 3 Migrations (`3 -> 4 -> 5`)
Run each pending SQL file sequentially inside a single transaction (`BEGIN; ... COMMIT;` — already present in the files) via `supabase db push` or single-transaction `psql` over `:5432`:
1. `20261212151000_round3_features.sql`
2. `20261212160000_brief_version_history.sql`
3. `20261212170000_document_intelligence.sql`

### Step C — Post-Migration Catalog, RLS & Grant Verification (Read-Only)
Run read-only catalog checks verifying:
- `pg_class.relrowsecurity = true` on all `public` tables (`users`, `projects`, `analysis_runs`, `requirements`, `clarification_questions`, `clarification_requirement_links`, `project_briefs`, `deliverables`, `deliverable_requirement_links`, `project_documents`, `project_share_links`, `project_brief_reviews`, `project_brief_versions`).
- `briefready_app` remains `NOLOGIN NOBYPASSRLS` (`rolbypassrls = false`), holds `EXECUTE` on the 6 `shared_*` RPCs, and lacks `INSERT`/`UPDATE`/`DELETE` on `project_brief_reviews` and lacks `UPDATE`/`DELETE` on `project_brief_versions`.
- `anon` and `authenticated` cannot bypass table grants.

### Step D — Rollback Limitations & Recovery Strategy
- These migrations are **forward-only**. Automated `DROP TABLE` / `DROP COLUMN` rollbacks after traffic starts would erase uploaded document metadata, version snapshots, or client review audit records.
- If a migration fails inside its `BEGIN; ... COMMIT;` block cleanly, PostgreSQL rolls back atomically. Inspect catalog tables first before retrying.
- If partial objects remain after a non-transactional runner error, **freeze app traffic**, inspect existing row counts cleanly, and restore from the pre-migration Supabase backup or craft a forward corrective migration. Never run unreviewed destructive `DROP` scripts.

---

## 3. Production Deployment Architecture

| Component | Hosting | Responsibility |
| --- | --- | --- |
| **Frontend** | **Vercel** (`frontend/`) | React + Vite static SPA (`dist/`) with `/review` SPA fallback via [frontend/vercel.json](../frontend/vercel.json) |
| **Backend** | **Render** (`backend/`) | FastAPI Web Service exposing `/health` and `/api/v1/*` |
| **Database & Auth** | **Supabase** | PostgreSQL (`:6543` Transaction Pooler for app traffic; `:5432` for migrations) & Auth JWKS |
| **AI Inference** | **Groq API** | Structured requirement/brief/deliverable synthesis |

---

## 4. Production Environment Variables (Names Only)

### Render (Backend Web Service — Root Directory: `backend`)
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/health`

Required variables:
- `ENVIRONMENT=production`
- `DEBUG=false`
- `CORS_ALLOWED_ORIGINS` — Exact comma-separated Vercel production URL(s), no wildcard `*`, no trailing slash
- `CORS_ALLOW_CREDENTIALS=false`
- `DATABASE_URL` — Supabase Transaction Pooler (`:6543`) URI with `?sslmode=require` and URL-encoded password (`DB_CONNECTION_MODE=auto`)
- `SUPABASE_URL` — `https://<project-ref>.supabase.co`
- `SUPABASE_JWT_AUDIENCE=authenticated`
- `GROQ_API_KEY` — Server-side Groq API secret
- `GROQ_MODEL=openai/gpt-oss-120b`

Optional Round 3 tuning variables (safe defaults built in `backend/app/core/config.py`):
- `DOCUMENT_STORAGE_DIR` (recommended if attaching a Render persistent disk)
- `DOCUMENT_MAX_FILE_SIZE_BYTES`, `DOCUMENT_MAX_EXTRACTED_CHARS`, `DOCUMENT_MAX_AI_CONTEXT_CHARS`, `DOCUMENT_MAX_PAGES`, `DOCUMENT_MAX_PER_PROJECT`, `DOCUMENT_UPLOAD_RATE_LIMIT_COUNT`, `DOCUMENT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS`
- `SHARE_LINK_DEFAULT_TTL_DAYS`, `SHARE_LINK_MAX_TTL_DAYS`, `SHARE_LINK_MAX_PER_PROJECT`, `PUBLIC_REVIEW_RATE_LIMIT_COUNT`, `PUBLIC_REVIEW_RATE_LIMIT_WINDOW_SECONDS`

### Vercel (Frontend — Root Directory: `frontend`)
- **Framework Preset:** `Vite`
- **Build Command:** `npm run build`
- **Output Directory:** `dist`
- **SPA Routing:** Enabled by [frontend/vercel.json](../frontend/vercel.json) (`"/(.*)" -> "/index.html"`) so direct client visits to `/review#<share_token>` render `PublicClientReviewPage` instead of returning a `404`.

Required variables:
- `VITE_API_BASE_URL` — Exact Render HTTPS backend URL (must **not** remain `http://127.0.0.1:8000` in Vercel production)
- `VITE_SUPABASE_URL` — Matching Supabase project URL
- `VITE_SUPABASE_ANON_KEY` — Public Supabase anon/publishable key (never put `service_role`, `DATABASE_URL`, or `GROQ_API_KEY` in `VITE_*` variables)

### Supabase Dashboard Settings
- Add exact Vercel production origin(s) under **Authentication → URL Configuration → Site URL & Redirect URLs**.

---

## 5. Deployment Sequence & Post-Deploy Smoke Checklist

1. **Apply & Verify Migrations** on live Supabase (after explicit owner sign-off and backup).
2. **Deploy Backend on Render** first; verify `GET https://<render-host>/health` returns HTTP `200` (`"status": "ok"`, `"database": "ok"`).
3. **Update/Deploy Frontend on Vercel** with `VITE_API_BASE_URL=https://<render-host>` cleanly set (redeploy after editing any `VITE_*` env variable, because Vite bakes env vars at build time).
4. **Update Render `CORS_ALLOWED_ORIGINS`** to match exact final Vercel domain(s) (Render automatically allows `Authorization`, `X-Claim-Token`, `X-Share-Token`).
5. **Post-Deploy Smoke Checklist:**
   - [ ] `GET https://<render-host>/health` succeeds without DB errors.
   - [ ] Owner flow: create project + upload small PDF -> generate brief -> verify document badge & `Version History` v1 -> save edit -> verify v2 & `Compare` diff.
   - [ ] Share link flow: mint share link -> open `https://<vercel-host>/review#<token>` in a clean incognito tab -> verify `#token` scrubs immediately from URL -> answer clarification -> submit Request Changes / Approve -> verify owner review history updates and Revoke returns `404` for the client.

---

## 6. Common Deployment Failures

- **`Failed to fetch` on Vercel:** Usually caused by missing `VITE_API_BASE_URL` (falling back to `127.0.0.1:8000`), forgetting to redeploy Vercel after changing `VITE_*` vars, or missing exact Vercel URL in Render `CORS_ALLOWED_ORIGINS`.
- **`404 NOT_FOUND` on direct `/review` navigation:** Ensure `frontend/vercel.json` is deployed with `"source": "/(.*)", "destination": "/index.html"`.
- **`Runtime/Startup Validation Error` in Render:** Check `ENVIRONMENT=production` does not contain `*` in `CORS_ALLOWED_ORIGINS` (`Settings.validate_settings_consistency()` explicitly blocks `*` in production).
- **`InvalidPasswordError` or prepared statement errors on Supabase:** Verify `DATABASE_URL` points to `:6543` with URL-encoded password characters and `DB_CONNECTION_MODE=auto` / `DB_STATEMENT_CACHE_SIZE=0`.

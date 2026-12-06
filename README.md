# BriefReady

**BriefReady** is an AI-powered workspace that turns unstructured client emails, chat threads, and discovery notes into structured project briefs, classified requirement breakdowns, prioritized clarification questions, and actionable deliverable checklists backed by PostgreSQL persistence and Row-Level Security (RLS).

---

## 1. Purpose

Agencies, freelancers, and product leads frequently receive vague or fragmented client requests. BriefReady bridges the gap between raw discovery messages and delivery execution by:

- Extracting and classifying requirements as **`CONFIRMED`**, **`UNCLEAR`**, or **`MISSING`** with source-text grounding.
- Generating prioritized follow-up **`Clarification Questions`** tied directly to unresolved requirements.
- Synthesizing an editable, versioned **`Project Brief`** (`AI_GENERATED` / `USER_EDITED`) that updates cleanly as client answers are recorded.
- Producing a tracked **`Deliverables Checklist`** anchored to confirmed scope, persisted across browser sessions.

---

## 2. Key Features

- **End-to-End AI Pipeline & Atomic Persistence:** Single-step generation (`POST /api/v1/projects/generate`) extracts requirements, generates clarifications and a `ProjectBrief` concurrently, builds deliverables, validates cross-artifact integrity, and persists snapshots inside one PostgreSQL transaction.
- **Anonymous Workspace + Account Claim Flow:** Immediate frictionless usage via cryptographic `X-Claim-Token` (stored hashed as SHA-256 server-side) with atomic ownership transfer (`claim_anonymous_project`) upon Supabase sign-in.
- **Interactive Clarification Loop:** Filterable pending/resolved questions, inline answer persistence, and brief regeneration incorporating confirmed client answers.
- **Versioned Project Brief Reader & Editor:** Sticky outline navigation, inline multi-section editing creating immutable versions, one-click Markdown clipboard copy, and `.md` export.
- **Deliverables Progress Tracking:** Completion toggling synced with database timestamps, visual progress bar, and Markdown checklist export.
- **Supabase Authentication:** Frontend session handling via `@supabase/supabase-js` with automatic token refresh and backend `ES256`/`RS256` JWKS JWT verification (with optional legacy `HS256` support).

---

## 3. Technology Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | React 19, TypeScript, Vite 8, Tailwind CSS v4, `shadcn/ui`, `lucide-react`, `@supabase/supabase-js` |
| **Backend** | Python, FastAPI, Pydantic v2, `pydantic-settings`, `asyncpg`, `PyJWT[crypto]`, `httpx` |
| **AI Provider** | Groq (`groq` SDK, default `openai/gpt-oss-120b`) |
| **Database & Auth** | Supabase PostgreSQL 17, Supabase Auth (JWKS `ES256` / `RS256`), Strategy B RLS (`briefready_app`) |
| **Tooling & Testing** | `pytest`, `oxlint`, Node `node:test`, `tsc -b` |

---

## 4. Application Architecture

```mermaid
flowchart LR
    UI["React + Vite Frontend\n(Luxury Black & Cream UI)"]
    SupaAuth["Supabase Auth\n(JWKS + Sessions)"]
    API["FastAPI Backend\n(/api/v1/*)"]
    Groq["Groq AI API\n(Structured Extraction)"]
    DB[("Supabase PostgreSQL\n:6543 Transaction Pooler\nRole: briefready_app + RLS")]

    UI -- "Bearer JWT / X-Claim-Token" --> API
    UI <-- "Sign In / Session" --> SupaAuth
    API -- "JWKS Key Discovery" --> SupaAuth
    API <-- "Analyze / Clarify / Brief / Deliverables" --> Groq
    API <-- "SET LOCAL ROLE briefready_app\nset_config GUCs" --> DB
```

- **Database Security Model:** Pooled PostgreSQL connections enter explicit transactions (`async with conn.transaction():`), switch to least-privilege `NOLOGIN NOBYPASSRLS` role `briefready_app`, and bind transaction-local `app.actor_user_id` and `app.claim_token_hash` GUCs for RLS enforcement across all 9 tables.
- **Design System Reference:** The approved Google Stitch UI specifications and static HTML references are preserved internally in `frontend/.design-reference/` (not imported into application code or emitted into `frontend/dist/`).

---

## 5. Directory Structure

```text
BriefReady/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── dependencies.py        # JWT + X-Claim-Token actor resolution & user sync
│   │   │   ├── routes/                # /health, stateless AI routes, and /projects CRUD routes
│   │   │   └── v1/router.py
│   │   ├── core/
│   │   │   ├── auth.py                # Supabase JWKS / legacy HS256 JWT verifier
│   │   │   ├── config.py              # Pydantic Settings & CORS/pool/auth configuration
│   │   │   └── exceptions.py          # Unified ErrorResponse exception hierarchy
│   │   ├── db/
│   │   │   ├── context.py             # tenant_transaction() & SHA-256 claim-token helpers
│   │   │   └── pool.py                # asyncpg connection pool lifecycle
│   │   ├── repositories/              # Strategy B RLS repositories for all 9 public tables
│   │   ├── schemas/                   # Pydantic DTOs (pipeline + persistence contracts)
│   │   └── services/                  # Groq AI pipeline & ProjectPersistenceService
│   ├── tests/                         # Offline pytest suite (mocked DB/AI/JWKS)
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── .design-reference/             # Archived Stitch reference HTML & design system spec
│   ├── public/
│   ├── src/
│   │   ├── components/
│   │   │   ├── shared/                # AppSidebar, AppHeader, BrandMark, AuthModal, AuthProvider, notices
│   │   │   └── ui/                    # shadcn/ui primitives
│   │   ├── features/
│   │   │   ├── request-input/
│   │   │   ├── results-dashboard/
│   │   │   ├── project-brief/
│   │   │   ├── deliverables-checklist/
│   │   │   └── clarification-questions/
│   │   ├── hooks/                     # useAuth, useBriefReadyApi, useProjectWorkspace
│   │   ├── layouts/                   # AppLayout
│   │   ├── lib/                       # env, supabase, claim-token, workspace-helpers, utils
│   │   ├── services/                  # Typed API client honoring ErrorResponse
│   │   └── types/                     # TypeScript contracts synced with FastAPI DTOs
│   ├── tests/                         # Node unit tests for API client, auth, and workspace state
│   ├── .env.example
│   └── package.json
├── supabase/
│   ├── migrations/                    # Initial schema + auth sync & RLS migrations
│   └── README.md
└── docs/
    ├── API_CONTRACT.md
    ├── DATABASE_ARCHITECTURE.md
    └── DATABASE_SECURITY.md
```

---

## 6. Local Development Setup

### Prerequisites
- Python 3.12+ (developed on Python 3.14)
- Node.js 20+ / 24+ and npm
- A Supabase project with migrations applied (`supabase/migrations/`)
- A Groq API key

### Environment Variables

Never commit `.env` or `.env.local` files or paste secret values into source control. Copy templates from `backend/.env.example` and `frontend/.env.example`.

#### Backend (`backend/.env`)

| Variable | Required | Description |
| --- | --- | --- |
| `ENVIRONMENT` | No | Runtime environment (`development` or `production`). |
| `DEBUG` | No | FastAPI debug flag (`true` locally, `false` in production). |
| `HOST` / `PORT` | No | Server bind host/port (defaults `127.0.0.1` / `8000`). |
| `CORS_ALLOWED_ORIGINS` | Yes (prod) | Comma-separated or JSON array of exact frontend origins. Wildcard `*` is disallowed in production. |
| `CORS_ALLOW_CREDENTIALS` | No | Keep `false` (API uses Bearer `Authorization` and `X-Claim-Token` headers). |
| `GROQ_API_KEY` | Yes (for AI) | Secret Groq API key. |
| `GROQ_MODEL` | No | Groq model ID (default `openai/gpt-oss-120b`). |
| `GROQ_TIMEOUT_SECONDS` | No | Upstream AI request timeout in seconds (default `30.0`). |
| `DATABASE_URL` | Yes (persistence) | Supabase PostgreSQL Transaction Pooler URI (`:6543`) with `?sslmode=require` and URL-encoded password. |
| `DB_CONNECTION_MODE` | No | `auto`, `transaction_pooler`, `session_pooler`, or `direct` (`auto` disables statement cache on `:6543`). |
| `DB_POOL_MIN_SIZE` / `DB_POOL_MAX_SIZE` | No | `asyncpg` pool bounds (defaults `1` / `10`). |
| `DB_COMMAND_TIMEOUT` | No | Query timeout in seconds (default `30.0`). |
| `SUPABASE_URL` | Yes (auth) | Supabase project base URL (`https://<project-ref>.supabase.co`) used for JWKS discovery and `iss` validation. |
| `SUPABASE_JWT_AUDIENCE` | No | Expected JWT `aud` claim (default `authenticated`). |
| `SUPABASE_JWT_SECRET` | Optional | Legacy HS256 secret (only needed if asymmetric JWKS is not used). |

#### Frontend (`frontend/.env.local`)

| Variable | Required | Description |
| --- | --- | --- |
| `VITE_API_BASE_URL` | Yes (prod) | Backend API base URL (defaults locally to `http://127.0.0.1:8000`). |
| `VITE_SUPABASE_URL` | Yes (auth) | Public Supabase project URL matching backend `SUPABASE_URL`. |
| `VITE_SUPABASE_ANON_KEY` | Yes (auth) | Public Supabase anon/publishable key safe for browser builds. |

---

## 7. Running Locally

### Start Backend (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Start Frontend (Vite + React)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

---

## 8. Testing & Verification Commands

### Backend Tests (Offline / Mocked)

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

Automated backend unit tests mock the database pool, JWKS network fetches, and Groq API calls via `backend/tests/conftest.py` so they remain isolated from local `.env` files.

### Frontend Tests, Lint & Build

```powershell
cd frontend
npm test
npm run lint
npm run build
```

---

## 9. Deployment Overview

BriefReady deploys cleanly as two separate services:

1. **Backend on Render (Deploy first):**
   - Root Directory: `backend`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Health Check Path: `/health`
   - Set `ENVIRONMENT=production`, `DEBUG=false`, `DATABASE_URL`, `SUPABASE_URL`, `GROQ_API_KEY`, and `CORS_ALLOWED_ORIGINS` (set to your Vercel URL once deployed).
2. **Frontend on Vercel:**
   - Root Directory: `frontend`
   - Framework Preset: `Vite` (`npm run build`, output directory `dist`)
   - Set `VITE_API_BASE_URL` (Render HTTPS URL), `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY`.
3. **Supabase Auth Redirects:**
   - Add your live Vercel domain to **Supabase Dashboard → Authentication → URL Configuration → Site URL & Redirect URLs**.

---

## 10. API Documentation

- **Interactive OpenAPI / Swagger UI:** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`
- **Frontend Coordination Contract:** [docs/API_CONTRACT.md](docs/API_CONTRACT.md)
- **Database Schema & Security Design:** [docs/DATABASE_ARCHITECTURE.md](docs/DATABASE_ARCHITECTURE.md) and [docs/DATABASE_SECURITY.md](docs/DATABASE_SECURITY.md)

---

## 11. Security Considerations

- **Least-Privilege Runtime Role:** FastAPI queries never run as `postgres`; every query enters a transaction with `SET LOCAL ROLE briefready_app` (`NOBYPASSRLS`) and parameterized `pg_catalog.set_config(...)` GUCs.
- **Anonymous Claim Tokens:** Generated with `secrets.token_urlsafe(32)`, transmitted in `X-Claim-Token`, and stored solely as lowercase 64-char SHA-256 hashes; invalid, expired, or missing claim lookups return uniform HTTP `404` responses.
- **Asymmetric JWT Verification:** Validates `ES256`/`RS256` tokens via Supabase `.well-known/jwks.json` with refresh rate-limiting (`JWKS_REFRESH_COOLDOWN_SECONDS`) and rejects `alg=none` or unexpected issuers/audiences.
- **CORS & Credential Hygiene:** `CORS_ALLOW_CREDENTIALS=false`; `.env` and `.env.local` are excluded via `.gitignore` and never committed.

---

## 12. Current Implementation Status

- **Completed (Phases 1–6 + Stitch UI Integration):**
  - Supabase PostgreSQL schema, `briefready_app` role, triggers, and 44 RLS policies applied and verified.
  - Transaction-local DB context, Supabase JWT verifier, 7 domain repositories, and full `/api/v1/projects/*` persistence API.
  - Complete React + Vite Luxury Black & Cream Stitch UI across all 5 application screens wired to live backend endpoints and Supabase Auth hooks.
- **Verified Live vs. Offline:**
  - Offline unit/API tests, TypeScript checks, linting, production builds, live `:6543` DB pool connectivity, live JWKS `ES256` discovery, Groq AI pipeline, and browser end-to-end anonymous persistence/editing/reload/delete workflows have all been verified locally.
  - Interactive email/password sign-in + live project claiming in the browser (requires a confirmed email user in Supabase Auth when `mailer_autoconfirm` is disabled) and public Render/Vercel production deployment are ready for final execution once changes are committed and deployed.

# BriefReady

**BriefReady** is an AI-assisted project scoping and client alignment workspace built for agencies, freelancers, and product leads. It transforms raw client emails, chat threads, and uploaded PDF/DOCX specifications into source-attributed requirement classifications, prioritized clarification questions, immutable versioned project briefs, tracked deliverables checklists, and secure client approval links backed by PostgreSQL Row-Level Security (RLS).

---

## 1. Problem Statement & Purpose

Client discovery inputs routinely arrive fragmented across unstructured messages and long specification attachments. Turning them into reliable execution plans creates four recurring bottlenecks:

1. **Hidden Ambiguity:** Teams miss vague expectations or unspoken constraints until mid-sprint.
2. **Scattered Evidence:** Extracted requirements lose traceability back to exact client document pages.
3. **Uncontrolled Brief Edits:** Manual edits and clarification updates overwrite prior scope without auditability or comparison.
4. **Accountless Client Sign-Off:** Asking external stakeholders to create accounts slows down brief review and approval.

BriefReady solves this end-to-end inside one multi-tenant workspace:

- Extracts and classifies requirements into **`CONFIRMED`**, **`UNCLEAR`**, and **`MISSING`** with source quotes, document attribution, and page references.
- Surfaces prioritized **`Clarification Questions`** anchored to unresolved requirements.
- Maintains a full **immutable Brief Version History** (`AI_GENERATED`, `USER_EDITED`, `CLARIFICATION_SYNC`, `RESTORED`) with structured diffs and non-destructive rollback.
- Generates **time-limited Client Review share links** (`/review#<share_token>`) for read-only brief review, clarification replies, and recorded `APPROVED` / `CHANGES_REQUESTED` sign-off without requiring a client account.

---

## 2. Core Product Capabilities

- **End-to-End AI Scoping Pipeline (`POST /api/v1/projects/generate`):** Analyzes request text alongside completed PDF/DOCX project documents, extracts requirements, generates clarification questions and a structured `ProjectBrief`, builds a `Deliverables` checklist, and persists the full workspace atomically in PostgreSQL.
- **Anonymous Onboarding + Account Claim Flow:** Immediate frictionless project creation using a high-entropy `X-Claim-Token` stored strictly as a SHA-256 hash on the server, with atomic ownership transfer (`claim_anonymous_project`) upon Supabase sign-in.
- **Client Document Intelligence (Round 3):** Private server-side PDF/DOCX validation (`pypdf`, `python-docx`), page-level text extraction, OCR-required/corrupted/empty detection, document-attributed and AI-inferred labeling (`source_document_id`, `source_page`, `source_label`, `is_inferred`), reprocessing, and prompt-injection defense.
- **Brief Version History & Structured Comparison (Round 3):** Automatic transactionally coupled immutable snapshots in `project_brief_versions`, sequential numbering, section-by-section field/artifact diffs, and safe restore-as-new-version semantics.
- **Shareable Client Review & Approval (Round 3):** Owner-managed invitation links, memory-only `#<share_token>` extraction on `/review`, isolated `app.share_token_hash` database context backed by `SECURITY DEFINER` RPCs, clarification answering (`allow_clarifications`), and immutable approval audit logs.
- **Supabase Authentication:** `@supabase/supabase-js` frontend sessions paired with backend `ES256`/`RS256` JWKS JWT verification (plus optional `HS256` fallback).

---

## 3. End-to-End User Workflow

```mermaid
flowchart TD
    A["1. Intake Request + PDF/DOCX Docs"] --> B["2. AI Classification\n(CONFIRMED / UNCLEAR / MISSING)"]
    B --> C["3. Inspect Requirements & Sources\n(Results Dashboard & Document Modal)"]
    C --> D["4. Resolve Clarification Questions\n(Internal or Shared Client Link)"]
    D --> E["5. Edit / Regenerate / Compare Brief\n(Immutable Version History & Restore)"]
    E --> F["6. Mint Time-Limited Share Link\n(/review#<share_token>)"]
    F --> G["7. Client Approves or Requests Changes\n(Audit Trail & Updated Approval Status)"]
    G --> H["8. Track Execution Deliverables\n(Completion Toggles & Markdown Export)"]
```

1. **Create & Upload:** Enter the client request (`POST /api/v1/projects/generate` or draft project + `POST /api/v1/projects/{id}/documents`) with optional PDF/DOCX files.
2. **Analyze & Inspect:** Re-run or generate analysis incorporating `COMPLETED` documents (`POST /api/v1/projects/{id}/generate`), inspect classified requirements, and click page references (`p. N`) to open extracted segments.
3. **Clarify & Refine Brief:** Record clarification answers (`PATCH /api/v1/projects/{id}/clarifications/{cid}`), save manual brief edits (`PUT /api/v1/projects/{id}/brief`), or regenerate (`POST /api/v1/projects/{id}/brief/regenerate`).
4. **Compare & Restore Versions:** Open **Version History** inside the Project Brief view to inspect historical snapshots, compare any two versions (`GET .../brief/compare`), or restore an earlier version non-destructively (`POST .../brief/versions/{ref}/restore`).
5. **Share for Client Approval:** Under **Client Review & Approval**, create an expiring invitation link (`POST /api/v1/projects/{id}/share-links`), copy the one-time `/review#<token>` URL, track client clarification answers and decisions (`GET /api/v1/projects/{id}/reviews`), or revoke links immediately (`POST .../revoke`).
6. **Track Deliverables:** Check off deliverables (`PATCH /api/v1/projects/{id}/deliverables/{did}`) without creating spurious brief versions, or export clean Markdown checklists/briefs.

---

## 4. Technology Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | React 19, TypeScript, Vite 8, Tailwind CSS v4, `shadcn/ui`, `lucide-react`, `@supabase/supabase-js` |
| **Backend** | Python 3.12+ (developed on 3.14), FastAPI, Pydantic v2, `pydantic-settings`, `asyncpg`, `PyJWT[crypto]`, `httpx`, `pypdf`, `python-docx`, `python-multipart` |
| **AI Provider** | Groq (`groq` SDK, default model `openai/gpt-oss-120b`) |
| **Database & Auth** | Supabase PostgreSQL (15+/17/18 compatible), Supabase Auth (JWKS `ES256`/`RS256`), Strategy B RLS (`briefready_app` `NOBYPASSRLS`) |
| **Testing & Tooling** | `pytest`, Node native test runner (`node --test`), `oxlint`, `tsc -b`, `vite build` |

---

## 5. System Architecture

```mermaid
flowchart LR
    OwnerUI["Owner Workspace\nReact + Vite SPA"]
    ClientUI["Public Review Portal\n/review (Memory-Only Token)"]
    SupaAuth["Supabase Auth\n(Sessions + JWKS)"]
    API["FastAPI Backend\n(/api/v1/* + Rate Limiters)"]
    DocsStore["Private Document Store\n(Non-Public Local Storage)"]
    Groq["Groq AI API\n(Structured JSON Pipeline)"]
    DB[("Supabase PostgreSQL\n:6543 Transaction Pooler\nRole: briefready_app + RLS + RPCs")]

    OwnerUI -- "Bearer JWT / X-Claim-Token" --> API
    OwnerUI <-- "Sign In / Refresh" --> SupaAuth
    ClientUI -- "X-Share-Token Header Only" --> API
    API -- "JWKS Key Lookup" --> SupaAuth
    API <-- "Bounded Extracted Text\n(<untrusted_document_content>)" --> Groq
    API <-- "Read / Write Private Files" --> DocsStore
    API <-- "SET LOCAL ROLE briefready_app\nset_config GUCs" --> DB
```

### Component Responsibilities

- **Frontend (`frontend/`):** Separates authenticated/claim-token owner views (`useBriefReadyApi`) from the unauthenticated public portal (`/review` mounted directly in [main.tsx](frontend/src/main.tsx) using `createPublicClientReviewApi`, which never reads Supabase JWTs or claim tokens). Preserves the Stitch reference specifications internally under `frontend/.design-reference/` without importing or bundling them.
- **Backend (`backend/`):** Enforces payload validation, file signature/byte caps, sliding-window rate limits (document upload & public review), Groq prompt boundary sanitization, structured `ErrorResponse` handling, and Strategy B transactional database scoping.
- **Database (`supabase/migrations/`):** Enforces multi-tenant isolation using `SET LOCAL ROLE briefready_app` (`NOLOGIN NOBYPASSRLS`) and transaction-local GUCs (`app.actor_user_id`, `app.claim_token_hash`, `app.share_token_hash`) with `SECURITY DEFINER` RPCs for share links and claims.

---

## 6. Directory Structure

```text
BriefReady/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── dependencies.py             # Bearer JWT, X-Claim-Token, X-Share-Token extraction
│   │   │   ├── routes/
│   │   │   │   ├── health.py               # GET /health readiness check
│   │   │   │   ├── projects.py             # Owner workspace, versions, documents, share links, reviews
│   │   │   │   ├── client_review.py        # Public /api/v1/shared-review/* token-isolated routes
│   │   │   │   └── analysis.py / brief.py / clarifications.py / deliverables.py / pipeline.py
│   │   │   └── v1/router.py
│   │   ├── core/                           # auth.py (JWKS/JWT), config.py (Settings), exceptions.py
│   │   ├── db/                             # context.py (tenant_transaction/share_transaction), pool.py
│   │   ├── repositories/                   # Strategy B asyncpg repositories + ClientReviewRepository
│   │   ├── schemas/                        # Pydantic request/response contracts
│   │   └── services/                       # Groq AI, ProjectPersistence, BriefDiff, DocumentIntelligence, ClientReview
│   ├── tests/                              # Offline, API, parser, and local PostgreSQL integration suites
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── .design-reference/                  # Internal Stitch UI specs (excluded from app bundle)
│   ├── src/
│   │   ├── components/                     # Shared navigation, AuthModal, AuthProvider, shadcn/ui primitives
│   │   ├── features/
│   │   │   ├── request-input/              # Project request + initial PDF/DOCX staging
│   │   │   ├── results-dashboard/          # Requirement classification + document library & attribution
│   │   │   ├── project-brief/              # Brief editor, Version History drawer, Compare & Snapshot views
│   │   │   ├── client-review/              # Owner ProjectClientReviewSection + PublicClientReviewPage (/review)
│   │   │   ├── documents/                  # DocumentUploadDropzone, DocumentLibrarySection, DocumentContentModal
│   │   │   ├── clarification-questions/
│   │   │   └── deliverables-checklist/
│   │   ├── hooks/                          # useAuth, useBriefReadyApi, useProjectWorkspace, Round 3 hooks
│   │   ├── lib/                            # env, supabase, token helpers, diff/document/review helpers
│   │   ├── services/                       # apiClient.ts, projectsApi.ts, clientReviewApi.ts
│   │   └── types/                          # Synced TypeScript DTOs
│   ├── tests/                              # Node native test runner suites (tests/*.test.ts)
│   ├── vercel.json                         # SPA fallback rewrite enabling direct /review#<token> loads
│   ├── .env.example
│   └── package.json
├── supabase/
│   ├── migrations/
│   │   ├── 20261205185300_initial_schema.sql
│   │   ├── 20261205220000_auth_profile_sync_and_rls.sql
│   │   ├── 20261212151000_round3_features.sql
│   │   ├── 20261212160000_brief_version_history.sql
│   │   └── 20261212170000_document_intelligence.sql
│   └── README.md
└── docs/
    ├── API_CONTRACT.md
    ├── DATABASE_ARCHITECTURE.md
    ├── DATABASE_SECURITY.md
    ├── ROUND3_FEATURES_AND_API.md          # Detailed Round 3 workflows, endpoints & security boundaries
    └── DEPLOYMENT_AND_MIGRATION_RUNBOOK.md # Migration order, Render/Vercel deploy & smoke checks
```

---

## 7. Local Development Setup

### Prerequisites

- **Python:** 3.12+ (project developed and tested on Python 3.14)
- **Node.js & npm:** Node.js 22+ / 24+ (uses native `node --test` TypeScript execution) and npm
- **Database:** Supabase PostgreSQL project (with migrations applied) or local PostgreSQL 15+ (PostgreSQL 18 supported) for integration tests
- **AI Key:** Groq API key (`GROQ_API_KEY`) for live AI extraction endpoints

### Environment Variables (Names Only)

Copy [backend/.env.example](backend/.env.example) to `backend/.env` and [frontend/.env.example](frontend/.env.example) to `frontend/.env.local`. Never commit `.env` files or secrets.

- **Backend (`backend/.env`):**
  - Core/CORS: `APP_NAME`, `APP_VERSION`, `ENVIRONMENT`, `DEBUG`, `HOST`, `PORT`, `CORS_ALLOWED_ORIGINS`, `CORS_ALLOW_CREDENTIALS`
  - AI: `GROQ_API_KEY`, `GROQ_MODEL`, `GROQ_TIMEOUT_SECONDS`
  - Database: `DATABASE_URL`, `DB_POOL_MIN_SIZE`, `DB_POOL_MAX_SIZE`, `DB_COMMAND_TIMEOUT`, `DB_CONNECTION_MODE`, `DB_STATEMENT_CACHE_SIZE`
  - Supabase Auth: `SUPABASE_URL`, `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWKS_TTL_SECONDS`, `SUPABASE_JWKS_TIMEOUT_SECONDS`, `SUPABASE_JWT_SECRET`
  - Document Intelligence: `DOCUMENT_MAX_FILE_SIZE_BYTES`, `DOCUMENT_MAX_EXTRACTED_CHARS`, `DOCUMENT_MAX_AI_CONTEXT_CHARS`, `DOCUMENT_MAX_PAGES`, `DOCUMENT_MAX_PER_PROJECT`, `DOCUMENT_UPLOAD_RATE_LIMIT_COUNT`, `DOCUMENT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS`, `DOCUMENT_STORAGE_DIR`
  - Client Review: `SHARE_LINK_DEFAULT_TTL_DAYS`, `SHARE_LINK_MAX_TTL_DAYS`, `SHARE_LINK_MAX_PER_PROJECT`, `PUBLIC_REVIEW_RATE_LIMIT_COUNT`, `PUBLIC_REVIEW_RATE_LIMIT_WINDOW_SECONDS`
- **Frontend (`frontend/.env.local`):** `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`

### Backend Setup & Start (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

*(macOS/Linux: activate `.venv/bin/activate` and run `uvicorn app.main:app --host 127.0.0.1 --port 8000`.)*

### Frontend Setup & Start

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Public client invitation links resolve on `http://localhost:5173/review#<share_token>`.

### Common Setup Issues

- **PowerShell `&&` syntax errors:** Windows PowerShell 5.1 uses `;` rather than `&&` to chain commands.
- **PostgreSQL password auth failure:** URL-encode reserved URI characters (`@`, `:`, `/`, `?`, `#`, `%`) in the password portion of `DATABASE_URL`, and verify `:6543` transaction pooler keeps `DB_CONNECTION_MODE=auto` (or `DB_STATEMENT_CACHE_SIZE=0`).
- **CORS blocked preflight on custom headers:** Ensure `CORS_ALLOWED_ORIGINS` lists exact frontend URL(s) cleanly without trailing slashes (`X-Claim-Token` and `X-Share-Token` are permitted automatically in backend `Settings.cors_allowed_headers`).

---

## 8. Testing & Build Commands

### Backend (`backend/`)

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

Targeted suites:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_security_migration.py -v
.\.venv\Scripts\python.exe -m pytest tests/test_brief_version_history.py -v
.\.venv\Scripts\python.exe -m pytest tests/test_document_intelligence.py -v
.\.venv\Scripts\python.exe -m pytest tests/test_client_review.py -v
```

*(Note: PostgreSQL integration classes inside the suites above spin up disposable local PostgreSQL clusters using installed local binaries when present and fail explicitly if local Postgres binaries are absent.)*

### Frontend (`frontend/`)

```powershell
cd frontend
npm test
npm run lint
npx tsc -b
npm run build
```

---

## 9. Documentation Index

- **[docs/ROUND3_FEATURES_AND_API.md](docs/ROUND3_FEATURES_AND_API.md):** Complete architectural write-ups for Document Intelligence, Brief Version History, and Client Review & Approval, full implemented API reference, and security boundaries.
- **[docs/DEPLOYMENT_AND_MIGRATION_RUNBOOK.md](docs/DEPLOYMENT_AND_MIGRATION_RUNBOOK.md):** Ordered Supabase migration guide (pre-checks, RLS/grant audits, recovery posture) and Render + Vercel + Groq production deployment guide.
- **[docs/API_CONTRACT.md](docs/API_CONTRACT.md):** Foundational request/response contracts for Phase 3 core AI & project endpoints.
- **[docs/DATABASE_ARCHITECTURE.md](docs/DATABASE_ARCHITECTURE.md)** & **[docs/DATABASE_SECURITY.md](docs/DATABASE_SECURITY.md):** Core table graph, triggers, and Strategy B RLS security design.
- **[supabase/README.md](supabase/README.md):** Low-level initial schema and `supabase_migrations.schema_migrations` drift/recovery guardrails.

---

## 10. Current Status & Roadmap Summary

- **Implemented & Verified Locally (Tasks 1–7):**
  - Full backend (`272 passed` via `pytest -q`, including real local PostgreSQL 18 RLS/concurrency/FK integration suites for Round 3 features and security migrations).
  - Full frontend (`30 passed` via `npm test`, `0` `oxlint` errors, clean `tsc -b` & `vite build`), plus end-to-end browser verification at `1440×900` and `375×812` against a local Task 6 mock contract server.
- **Pending Production Actions (Task 9 / Owner Sign-Off):**
  - Applying the three Round 3 SQL migrations to the live Supabase database (`20261212151000`, `20261212160000`, `20261212170000`).
  - Pushing committed changes, redeploying Render & Vercel, and running end-to-end live smoke tests across production Supabase Auth, Groq, Render, and Vercel.
- **Known Limitations:** See [docs/ROUND3_FEATURES_AND_API.md](docs/ROUND3_FEATURES_AND_API.md#7-roadmap--known-limitations) (in-memory single-process rate limiters, scanned-PDF OCR detection without built-in OCR engine, Vite chunk-size warning ~705 kB minified JS).

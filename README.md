<div align="center">

<br />

<img src="frontend/public/favicon.svg" alt="BriefReady Mark" width="52" height="52" />

<p><sub>E D I T O R I A L &nbsp; S C O P I N G &nbsp; &amp; &nbsp; C L I E N T &nbsp; A L I G N M E N T</sub></p>

<h1>B R I E F R E A D Y</h1>

<p>
  <strong>Turn fragmented client discovery into evidence-backed project briefs and signed-off deliverables.</strong>
</p>

<p>
  BriefReady transforms unstructured client requests and uploaded PDF/DOCX specifications into source-cited requirement classifications, prioritized clarification questions, immutable versioned project briefs, and secure, accountless client approval portals.
</p>

<p>
  <a href="https://brief-ready-blush.vercel.app/"><img src="https://img.shields.io/badge/Live_Workspace-141413?style=for-the-badge&logo=vercel&logoColor=F5EFE6" alt="Live Workspace" /></a>
  <a href="https://brief-ready-blush.vercel.app/review"><img src="https://img.shields.io/badge/Client_Review_Portal-C8A96E?style=for-the-badge&logoColor=141413" alt="Public Review Portal" /></a>
  <a href="https://briefready-nw9u.onrender.com/health"><img src="https://img.shields.io/badge/API_Health-2B2926?style=for-the-badge&logo=fastapi&logoColor=F5EFE6" alt="Backend API" /></a>
  <a href="https://github.com/sazzitt/BriefReady"><img src="https://img.shields.io/badge/GitHub-sazzitt%2FBriefReady-1C1B19?style=for-the-badge&logo=github&logoColor=F5EFE6" alt="GitHub Repository" /></a>
</p>

<p>
  <img src="https://img.shields.io/badge/React-19-141413?style=flat-square&logo=react&logoColor=C8A96E" alt="React 19" />
  <img src="https://img.shields.io/badge/TypeScript-6-141413?style=flat-square&logo=typescript&logoColor=C8A96E" alt="TypeScript" />
  <img src="https://img.shields.io/badge/FastAPI-0.165-141413?style=flat-square&logo=fastapi&logoColor=C8A96E" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Supabase-PostgreSQL_RLS-141413?style=flat-square&logo=supabase&logoColor=C8A96E" alt="Supabase PostgreSQL RLS" />
  <img src="https://img.shields.io/badge/AI-Gemini_%7C_NVIDIA_NIM_%7C_Groq-141413?style=flat-square&logoColor=C8A96E" alt="AI Providers" />
</p>

<p>
  <a href="#why-briefready">Why BriefReady</a> &nbsp;·&nbsp;
  <a href="#feature-showcase">Features</a> &nbsp;·&nbsp;
  <a href="#architecture">Architecture</a> &nbsp;·&nbsp;
  <a href="#technology-stack">Tech Stack</a> &nbsp;·&nbsp;
  <a href="#developer-onboarding">Setup</a> &nbsp;·&nbsp;
  <a href="#api--security">API &amp; Security</a> &nbsp;·&nbsp;
  <a href="#project-quality">Quality</a>
</p>

<br />

</div>

---

<a id="why-briefready"></a>

## Why BriefReady

Client discovery rarely starts as a clean specification. It arrives scattered across emails, chat messages, and multi-page attachments. Turning those inputs into an execution-ready plan creates four recurring failure modes:

| Discovery Bottleneck | How BriefReady Solves It |
| --- | --- |
| **Hidden Ambiguity** | Classifies every requirement into `CONFIRMED`, `UNCLEAR`, or `MISSING`, separating explicit client scope from AI-inferred engineering gaps. |
| **Lost Evidence Trail** | Enforces strict verbatim quote grounding (`4–12` words) with document attribution and clickable PDF page citations (`p. N`). |
| **Uncontrolled Brief Edits** | Saves immutable snapshots on every AI generation, manual edit, clarification sync, and restore with field-level diff comparison. |
| **Accountless Sign-Off Friction** | Issues time-limited `/review#<share_token>` links so clients can review, comment, request clarifications, and approve without creating an account. |

### Product Journey

```mermaid
flowchart LR
    A["1. Document Upload\nPDF / DOCX + Client Request"] --> B["2. AI Document Intelligence\nSignature Check & Page Extraction"]
    B --> C["3. Requirement Extraction\nCONFIRMED · UNCLEAR · MISSING\n+ Verbatim PDF Citations"]
    C --> D["4. Project Brief Generation\nGrounded Brief, Clarifications\n& Mapped Deliverables"]
    D --> E["5. Version Control\nImmutable Snapshots,\nDiffs & Non-Destructive Restore"]
    E --> F["6. Client Collaboration\n/review Portal, Comments,\nClarifications & Sign-Off"]
```

---

<a id="feature-showcase"></a>

## Feature Showcase

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>1. AI-Powered Document Intelligence</h3>
      <p>Server-side validation and passive text extraction for <strong>PDF</strong> (<code>pypdf</code>) and <strong>DOCX</strong> (<code>python-docx</code>) files up to <code>10 MB</code>, <code>200</code> pages, and <code>100,000</code> extracted characters per document. Explicitly flags <code>OCR_REQUIRED</code>, <code>CORRUPTED</code>, and <code>EMPTY</code> files without fabricating text, and wraps extracted content in <code>&lt;UNTRUSTED_CLIENT_DOCUMENT&gt;</code> boundaries to block prompt injection.</p>
    </td>
    <td width="50%" valign="top">
      <h3>2. Structured Requirement Extraction</h3>
      <p>Consolidates typed client requests and uploaded documents into deduplicated requirements classified as <code>CONFIRMED</code>, <code>UNCLEAR</code>, or <code>MISSING</code>, tagged by origin (<code>USER_INPUT</code>, <code>DOCUMENT</code>, or <code>AI_INFERRED</code>). Contradictions between typed input and attached documents are surfaced as <code>Conflict</code> items.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>3. Evidence &amp; PDF Page Citations</h3>
      <p>Every explicit requirement must pass deterministic verbatim substring matching against the submitted prompt or extracted document text. Document-backed items store <code>source_document_id</code>, exact PDF <code>source_page</code>, and <code>source_label</code> (e.g., <code>filename (p. 1)</code>), opening an in-app <strong>Extracted Document Content</strong> modal on click.</p>
    </td>
    <td width="50%" valign="top">
      <h3>4. Project Brief Generation</h3>
      <p>Synthesizes a structured, editable <code>ProjectBrief</code> (summary, objectives, <code>scope_in</code>, <code>scope_out</code>, target users, constraints, and assumptions) alongside prioritized <code>Clarification Questions</code> and a mapped <code>Deliverables</code> checklist. Unresolved and AI-inferred items are strictly isolated into assumptions and never promoted into confirmed scope.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>5. Immutable Brief Version History</h3>
      <p>Every meaningful brief change creates an append-only snapshot in <code>project_brief_versions</code> with sequential version numbers, SHA-256 <code>content_hash</code> verification, timestamps, and change source (<code>AI_GENERATED</code>, <code>USER_EDITED</code>, <code>CLARIFICATION_SYNC</code>, <code>RESTORED</code>).</p>
    </td>
    <td width="50%" valign="top">
      <h3>6. Version Comparison &amp; Restoration</h3>
      <p>Inspect any historical snapshot or compare two versions side by side (<code>GET .../brief/compare</code>) across brief fields, requirements, clarifications, and deliverables. Restoring an older version creates a new forward version without overwriting history.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>7. Secure Client Review Portal</h3>
      <p>Owners mint time-limited invitation links resolving at <code>/review#&lt;share_token&gt;</code>. The browser reads the token from the URL fragment into memory only and sends it via <code>X-Share-Token</code>, keeping review sessions isolated from Supabase JWTs and claim tokens.</p>
    </td>
    <td width="50%" valign="top">
      <h3>8. Client Comments &amp; Owner Replies</h3>
      <p>Persistent, chronological two-way conversation threads between the external client (via <code>/review</code>) and the authenticated project owner inside the workspace, backed by PostgreSQL RLS and token-scoped RPCs.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>9. Clarification Requests &amp; Responses</h3>
      <p>Clients can answer owner-generated clarification questions (when <code>allow_clarifications</code> is enabled) and submit new <strong>client-initiated clarification requests</strong>, which owners can track and answer directly in the workspace.</p>
    </td>
    <td width="50%" valign="top">
      <h3>10. Client Approval &amp; Change Requests</h3>
      <p>Clients record formal <code>APPROVED</code> or <code>CHANGES_REQUESTED</code> decisions with feedback notes. Every decision is logged in <code>project_brief_reviews</code>, isolated per share link, and reflected in project approval status.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>11. Background AI Generation Jobs</h3>
      <p>Long-running multi-stage analyses run asynchronously via <code>POST /api/v1/projects/{id}/generate-jobs</code> (<code>202 Accepted</code>), preventing HTTP proxy timeouts, deduplicating concurrent runs per project, and reporting live backend stage transitions.</p>
    </td>
    <td width="50%" valign="top">
      <h3>12. Judge Demo Workflow</h3>
      <p>One-click <strong>Continue as Judge</strong> authenticates an isolated server-configured demo account without exposing credentials in frontend code, paired with an idempotent <strong>Load Sample Project</strong> action (<code>ShopEase_Project_Requirements.pdf</code>) and manual <strong>Analyse Sample Project</strong> execution.</p>
    </td>
  </tr>
</table>

> **Important Note on Scanned PDFs:** BriefReady does **not** include a built-in OCR engine. Uploaded scanned or image-only PDFs are intentionally detected and marked `OCR_REQUIRED` so users can provide a searchable PDF or DOCX instead of receiving fabricated extraction results.

---

<a id="architecture"></a>

## Architecture

BriefReady separates a React single-page workspace and an isolated `/review` portal from a FastAPI backend that enforces Strategy B PostgreSQL Row-Level Security (`briefready_app` `NOBYPASSRLS`) and orchestrates multi-provider structured AI generation.

```mermaid
flowchart TB
    subgraph Client["Frontend (Vercel SPA)"]
        OwnerUI["Owner Workspace\nReact 19 + Vite + Tailwind v4"]
        ReviewUI["Public Review Portal\n/review#&lt;share_token&gt;"]
    end

    subgraph Auth["Supabase Auth"]
        SupaAuth["GoTrue Auth + JWKS\n(ES256 / RS256)"]
    end

    subgraph API["Backend (FastAPI on Render)"]
        Routes["API v1 Routers\nRate Limiters · JWT / Token Guards"]
        Jobs["GenerationJobManager\nAsync Pipeline &amp; Stage Tracking"]
        DocsSvc["DocumentIntelligenceService\npypdf · python-docx · Grounding"]
        AIFactory["AI Provider Factory\nFailoverAIAnalyzer + Strict Schemas"]
    end

    subgraph AI["AI Providers"]
        Gemini["Google Gemini"]
        NVIDIA["NVIDIA NIM\n(/v1/chat/completions)"]
        Groq["Groq API"]
    end

    subgraph Data["Supabase Data Layer"]
        DB[("Supabase PostgreSQL\n:6543 Transaction Pooler\nbriefready_app + RLS + RPCs")]
        Storage["Private Object Storage\nbriefready-documents bucket\n(or local non-public dir)"]
    end

    OwnerUI -- "Bearer JWT / X-Claim-Token" --> Routes
    OwnerUI <-- "Session Auth" --> SupaAuth
    ReviewUI -- "X-Share-Token Only" --> Routes
    Routes -- "JWKS Discovery" --> SupaAuth
    Routes --> Jobs
    Routes --> DocsSvc
    Jobs --> AIFactory
    AIFactory --> Gemini
    AIFactory --> NVIDIA
    AIFactory --> Groq
    DocsSvc <-- "Service Role / Local IO" --> Storage
    Routes <-- "SET LOCAL ROLE briefready_app\nset_config GUCs" --> DB
    Jobs <-- "Atomic Snapshot TX" --> DB
```

### Key Architectural Decisions

- **Strict Multi-Tenant Database Isolation (Strategy B RLS):** Database connections execute `SET LOCAL ROLE briefready_app` (`NOLOGIN NOBYPASSRLS`) inside transaction-local wrappers (`tenant_transaction`, `share_transaction`) setting `app.actor_user_id`, `app.claim_token_hash`, or `app.share_token_hash`. Share-link operations use `SECURITY DEFINER` RPCs scoped to the specific share token.
- **Anonymous Onboarding with Atomic Claim:** Unauthenticated users can create and analyze projects immediately via a server-generated `X-Claim-Token` (stored exclusively as a SHA-256 hash) and transfer ownership atomically upon sign-in via `claim_anonymous_project`.
- **Multi-Provider AI with Non-Bypassable Validation:** `AI_PRIMARY_PROVIDER` selects `gemini`, `nvidia`, or `groq` with optional automatic failover (`AI_FALLBACK_ENABLED=true`) exclusively on provider transport, availability, or rate-limit failures. Schema validation (`Pydantic`), cross-artifact checks, and strict quote grounding are never bypassed on fallback.
- **Dual-Mode Private Document Storage:** Uploaded documents are stored in a private Supabase Storage bucket (`briefready-documents`, accessed via backend-only `SUPABASE_SERVICE_ROLE_KEY`) or a non-public local directory (`DOCUMENT_STORAGE_DIR`), with dual-read compatibility and zero public document URLs.

---

<a id="technology-stack"></a>

## Technology Stack

Verified directly against `frontend/package.json`, `backend/requirements.txt`, `backend/app/core/config.py`, and `supabase/migrations/`.

| Category | Stack |
| --- | --- |
| **Frontend** | React 19 (`19.3.1`), TypeScript (`~6.0.3`), Vite (`8.3.4`), Tailwind CSS v4 (`@tailwindcss/vite`), `radix-ui`, `lucide-react`, `class-variance-authority`, `@fontsource-variable/inter` |
| **Backend** | Python 3.12+, FastAPI (`0.165.1`), Uvicorn (`0.55.0`), Pydantic v2 (`2.14.4`), `pydantic-settings`, `asyncpg` (`0.32.0`), `httpx` (`0.29.0`), `pypdf` (`7.3.1`), `python-docx` (`1.2.0`), `python-multipart` |
| **Database & Storage** | Supabase PostgreSQL (Transaction Pooler `:6543`, Strategy B RLS, `SECURITY DEFINER` RPCs), Supabase Private Storage (`briefready-documents`) / private local storage |
| **AI Infrastructure** | Google Gemini (`responseMimeType: application/json`), NVIDIA NIM (`/v1/chat/completions`), Groq (`groq==1.7.0`), unified `FailoverAIAnalyzer` |
| **Authentication** | `@supabase/supabase-js` (`2.120.0`), `PyJWT[crypto]` (`2.15.1`) with JWKS (`ES256`/`RS256`) and optional `HS256` fallback |
| **Hosting & Deployment** | Vercel (Frontend SPA with `/review` rewrite in `frontend/vercel.json`), Render (FastAPI backend), Supabase (PostgreSQL, Auth, Private Storage) |
| **Testing & Tooling** | `pytest` (`9.2.0`), `anyio`, Node native test runner (`node --test`), `oxlint` (`1.88.0`), `tsc -b` |

---

## Product Preview & Screenshots

No verified UI screenshots are currently committed to the repository (`frontend/src/assets/` contains starter template assets only). When adding product screenshots, place real captures under `docs/assets/screenshots/` and embed them in a 2-column gallery below:

```markdown
<!-- Example 2-column gallery once genuine screenshots exist under docs/assets/screenshots/ -->
<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/screenshots/results-dashboard.png" alt="Results Dashboard with PDF Citations" />
      <br /><sub><strong>Results Dashboard</strong> — Requirement classification &amp; clickable PDF citations</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/screenshots/client-review-portal.png" alt="Public Client Review Portal" />
      <br /><sub><strong>Client Review Portal</strong> — Accountless /review sign-off &amp; comment threads</sub>
    </td>
  </tr>
</table>
```

---

<a id="developer-onboarding"></a>

## Developer Onboarding

### Prerequisites

- **Python:** 3.12+
- **Node.js & npm:** Node.js 22+ (uses native `node --test` TypeScript support)
- **PostgreSQL / Supabase:** Supabase project with the 7 SQL migrations in `supabase/migrations/` applied (or local PostgreSQL 15+ for integration tests)
- **AI Provider Credentials:** At least one configured AI provider (`GEMINI_API_KEY`, `NVIDIA_API_KEY` + `NVIDIA_MODEL_ID`, or `GROQ_API_KEY`)

### 1. Clone & Install

```powershell
git clone https://github.com/sazzitt/BriefReady.git
cd BriefReady
```

**Backend (`backend/`):**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

*(macOS/Linux: `source .venv/bin/activate && pip install -r requirements.txt`)*

**Frontend (`frontend/`):**

```powershell
cd frontend
npm install
```

### 2. Configure Environment Variables

Copy [backend/.env.example](backend/.env.example) to `backend/.env` and [frontend/.env.example](frontend/.env.example) to `frontend/.env.local`. Replace placeholders with your own values and never commit `.env` files.

<details>
<summary><strong>Environment variable reference (names &amp; placeholders only)</strong></summary>

#### Backend (`backend/.env`)

| Group | Variables | Notes |
| --- | --- | --- |
| **App & CORS** | `APP_NAME`, `APP_VERSION`, `ENVIRONMENT`, `DEBUG`, `HOST`, `PORT`, `CORS_ALLOWED_ORIGINS`, `CORS_ALLOW_CREDENTIALS` | Set exact frontend origin(s) in production; never `*`. |
| **AI Orchestration** | `AI_PRIMARY_PROVIDER` (`gemini` \| `nvidia` \| `groq`), `AI_FALLBACK_ENABLED` | Controls primary engine and automatic transport/rate-limit fallback. |
| **Google Gemini** | `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_OUTPUT_TOKENS`, `GEMINI_RETRY_ATTEMPTS` | Keep `GEMINI_API_KEY` server-side only. |
| **NVIDIA NIM** | `NVIDIA_API_KEY`, `NVIDIA_MODEL_ID`, `NVIDIA_BASE_URL`, `NVIDIA_TIMEOUT_SECONDS`, `NVIDIA_MAX_TOKENS`, `NVIDIA_RETRY_ATTEMPTS` | `NVIDIA_MODEL_ID` is read directly from env with no hardcoded default. |
| **Groq** | `GROQ_API_KEY`, `GROQ_MODEL`, `GROQ_TIMEOUT_SECONDS`, `GROQ_MAX_COMPLETION_TOKENS`, `GROQ_REASONING_EFFORT`, `GROQ_RETRY_ATTEMPTS` | Default model `openai/gpt-oss-120b`. |
| **Database** | `DATABASE_URL`, `DB_POOL_MIN_SIZE`, `DB_POOL_MAX_SIZE`, `DB_COMMAND_TIMEOUT`, `DB_CONNECTION_MODE`, `DB_STATEMENT_CACHE_SIZE` | Use `postgresql://postgres.<ref>:<url-encoded-password>@...:6543/postgres?sslmode=require` with `DB_CONNECTION_MODE=auto`. |
| **Supabase Auth** | `SUPABASE_URL`, `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWKS_TTL_SECONDS`, `SUPABASE_JWKS_TIMEOUT_SECONDS`, `SUPABASE_JWT_SECRET`, `SUPABASE_ANON_KEY` | JWKS uses `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`. |
| **Document Storage** | `DOCUMENT_MAX_FILE_SIZE_BYTES`, `DOCUMENT_MAX_EXTRACTED_CHARS`, `DOCUMENT_MAX_AI_CONTEXT_CHARS`, `DOCUMENT_MAX_PAGES`, `DOCUMENT_MAX_PER_PROJECT`, `DOCUMENT_STORAGE_BUCKET`, `DOCUMENT_STORAGE_DIR`, `SUPABASE_SERVICE_ROLE_KEY` | `SUPABASE_SERVICE_ROLE_KEY` is strictly backend-only for private Supabase Storage. |
| **Rate Limits & Share Links** | `DOCUMENT_UPLOAD_RATE_LIMIT_COUNT`, `DOCUMENT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS`, `SHARE_LINK_DEFAULT_TTL_DAYS`, `SHARE_LINK_MAX_TTL_DAYS`, `SHARE_LINK_MAX_PER_PROJECT`, `PUBLIC_REVIEW_RATE_LIMIT_COUNT`, `PUBLIC_REVIEW_RATE_LIMIT_WINDOW_SECONDS` | Enforced via PostgreSQL `consume_rate_limit` when pooled. |
| **Judge Demo (Optional)** | `JUDGE_DEMO_EMAIL`, `JUDGE_DEMO_PASSWORD`, `JUDGE_DEMO_RATE_LIMIT_COUNT`, `JUDGE_DEMO_RATE_LIMIT_WINDOW_SECONDS` | Server-side only; never exposed to the browser bundle. |

#### Frontend (`frontend/.env.local`)

```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_SUPABASE_URL=https://your-project-id.supabase.co
VITE_SUPABASE_ANON_KEY=your-supabase-anon-key
```

</details>

### 3. Run Locally

Start the backend from `backend/` and the frontend from `frontend/` in separate terminals:

```powershell
# Terminal 1 — Backend API (http://127.0.0.1:8000)
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
# Terminal 2 — Frontend SPA (http://localhost:5173)
cd frontend
npm run dev
```

Open `http://localhost:5173` for the workspace, or `http://localhost:5173/review#<share_token>` for the public client review portal.

---

<a id="api--security"></a>

## API & Security

### Core API Workflow Overview

| Surface | Key Endpoints | Auth / Scoping |
| --- | --- | --- |
| **Health** | `GET /health` | Public readiness check |
| **Projects & Generation** | `POST /api/v1/projects/generate`, `GET/POST /api/v1/projects`, `POST /api/v1/projects/{id}/generate-jobs`, `GET /api/v1/projects/{id}/generate-jobs/{job_id}` | `Authorization: Bearer <jwt>` or `X-Claim-Token` |
| **Document Intelligence** | `POST /api/v1/projects/{id}/documents`, `GET .../documents/{doc_id}/content`, `POST .../reprocess`, `DELETE .../documents/{doc_id}` | Owner RLS + upload rate limit |
| **Brief Versions & Artifacts** | `PUT .../brief`, `POST .../brief/regenerate`, `GET .../brief/versions`, `GET .../brief/compare`, `POST .../brief/versions/{ref}/restore`, `PATCH .../clarifications/{cid}`, `PATCH .../deliverables/{did}` | Owner RLS + immutable `project_brief_versions` |
| **Owner Collaboration** | `POST/GET .../share-links`, `POST .../share-links/{lid}/revoke`, `GET .../reviews`, `GET/POST .../comments`, `GET/PATCH .../clarification-requests` | Owner RLS |
| **Public Client Review** | `GET /api/v1/shared-review`, `POST .../clarifications/{cid}/answer`, `POST .../reviews`, `GET/POST .../comments`, `GET/POST .../clarification-requests` | `X-Share-Token` header only (SHA-256 hashed server-side) |
| **Judge Demo** | `POST /api/v1/auth/judge-demo`, `POST /api/v1/projects/judge-sample` | Per-IP rate limit / authenticated demo user |

### Security Controls Implemented in Code

- **JWKS JWT Verification & Token Hashing:** Backend verifies Supabase JWTs via cached asymmetric JWKS (`ES256`/`RS256`, optional `HS256`), while `X-Claim-Token` and `X-Share-Token` headers are SHA-256 hashed server-side before database scoping.
- **Per-Link Review Isolation:** `public.list_shared_brief_reviews()` scopes visible review history strictly to the active `share_link_id`, preventing cross-link leakage on the same project.
- **Private Document Storage:** Raw binaries live in the private `briefready-documents` bucket (via backend service-role credentials) or private local storage; public `/review` tokens never grant access to raw uploaded documents.
- **Distributed Rate Limiting:** `SlidingWindowRateLimiter` invokes the PostgreSQL `public.consume_rate_limit` RPC for document uploads, public review traffic, and judge demo login attempts.

---

<a id="project-quality"></a>

## Project Quality

### Repository Structure

```text
BriefReady/
├── backend/
│   ├── app/
│   │   ├── api/                 # Dependencies, health & v1 routers (projects, client_review, judge_demo, pipeline)
│   │   ├── core/                # JWKS/JWT verification, pydantic-settings config, JSON error handlers
│   │   ├── db/                  # asyncpg pool, tenant_transaction / share_transaction context managers
│   │   ├── repositories/        # Strategy B asyncpg repositories & user sync cache
│   │   ├── schemas/             # Pydantic v2 request/response & output contracts
│   │   └── services/            # Gemini, NVIDIA NIM, Groq, Failover, DocumentIntelligence, BriefDiff, ClientReview, Jobs
│   ├── tests/                   # Unit, API, security migration, and PostgreSQL integration suites
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── .design-reference/       # Internal Stitch reference specs (excluded from app bundle)
│   ├── src/
│   │   ├── components/          # Layout shell, AuthProvider, AuthModal, shared UI primitives
│   │   ├── features/            # request-input, results-dashboard, project-brief, documents, client-review, deliverables
│   │   ├── hooks/               # useAuth, useBriefReadyApi, useProjectWorkspace, Round 3 feature hooks
│   │   ├── lib/                 # env, supabase, analysis-workflow, analysis-progress, token/diff helpers
│   │   ├── services/            # apiClient.ts, projectsApi.ts, clientReviewApi.ts
│   │   └── types/               # TypeScript DTO definitions
│   ├── tests/                   # Node native test runner suites (tests/*.test.ts)
│   ├── vercel.json              # SPA fallback rewrite for /review#<token>
│   ├── .env.example
│   └── package.json
├── supabase/
│   ├── migrations/              # 7 ordered SQL migrations (initial schema -> client collaboration)
│   └── README.md
└── docs/                        # API_CONTRACT, DATABASE_ARCHITECTURE, DATABASE_SECURITY, ROUND3_FEATURES, RUNBOOK
```

### Testing & Verification Commands

```powershell
# Backend test suite (from backend/)
.\.venv\Scripts\python.exe -m pytest -q

# Frontend tests, linter, typecheck & production build (from frontend/)
npm test
npm run lint
npx tsc -b
npm run build
```

*(PostgreSQL integration tests in `backend/tests/` spin up disposable local PostgreSQL clusters using installed Postgres binaries when available.)*

### Known Limitations

- **No Built-In OCR:** Image-only/scanned PDFs return `OCR_REQUIRED` rather than invoking an external OCR service.
- **In-Memory Background Job Registry:** `GenerationJobManager` tracks active and recently completed job handles in process memory (a backend restart during an active run requires retrying generation).
- **Render Free Spin-Down:** On free hosting tiers, inactive backend containers incur a 30–55s cold start on the first request after sleep.
- **SPA Project URL Routing:** Hard-reloading the owner workspace returns to the default view, requiring re-selection of the saved project from the Projects drawer.

### Contributing & License

1. Fork the repository and create a feature branch from `main`.
2. Keep changes scoped, preserve Strategy B RLS isolation and evidence-grounding invariants, and never commit `.env` files or credentials.
3. Run backend (`pytest -q`) and frontend (`npm test`, `npm run lint`, `npm run build`) checks before opening a pull request.

*License: No `LICENSE` file is currently included in the repository root. Contact the repository owner before redistributing or deploying derived works.*

---

<div align="center">

**BriefReady** &nbsp;·&nbsp; Built for clear scoping, verifiable evidence, and calm client sign-off.

[Open Live Workspace](https://brief-ready-blush.vercel.app/) &nbsp;·&nbsp; [Deployment Runbook](docs/DEPLOYMENT_AND_MIGRATION_RUNBOOK.md) &nbsp;·&nbsp; [Round 3 API &amp; Security Docs](docs/ROUND3_FEATURES_AND_API.md)

</div>

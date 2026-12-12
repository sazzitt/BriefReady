# BriefReady — Round 3 Architecture, Features, API & Security Reference

This document details the three CodeAstra Round 3 features implemented in BriefReady (`Tasks 1–7`), the complete implemented REST API surface, security boundaries, and known limitations.

---

## 1. Client Document Intelligence

### Problem Solved
Client specifications routinely arrive as multi-page PDFs or `.docx` briefs containing key scope rules and constraints. Pasting small snippets manually loses page attribution and mixes explicitly stated requirements with inferred gaps.

### User Workflow
1. Attach PDF or `.docx` files on initial Request Input (`POST /api/v1/projects/{id}/documents` after creation or drag-and-drop) or inside the Results Dashboard Document Library.
2. Monitor extraction state (`PENDING`, `PROCESSING`, `COMPLETED`, `OCR_REQUIRED`, `FAILED`, `UNSUPPORTED`) and reprocess failed items if needed.
3. Click any document to open the extracted page-segmented **Document Content Modal** and see attributed requirements.
4. Click **Analyze with Documents** (`POST /api/v1/projects/{id}/generate`) to synthesize requirements marked with document labels, page citations (`source_page`), and explicit vs. AI-inferred origin (`is_inferred`).

### Backend & Frontend Implementation
- **Database:** `20261212151000_round3_features.sql` and `20261212170000_document_intelligence.sql` add `project_documents`, plus nullable `source_document_id`, `source_page`, `source_label`, and non-null `is_inferred` (`DEFAULT FALSE`) on `requirements`. Deleting a document sets `requirements.source_document_id` to `NULL` cleanly without breaking historical requirements (`ON DELETE SET NULL`).
- **Backend Modules:**
  - `backend/app/services/document_extractor.py`: Validates file extension, ZIP/PK/PDF magic bytes, empty/encrypted/corrupt uploads, and extracts text + page segments (`pypdf` for PDF, `python-docx` for DOCX). Flags scanned image-only PDFs honestly as `OCR_REQUIRED`.
  - `backend/app/services/document_storage.py`: Writes uploaded binaries to non-public server storage (`DOCUMENT_STORAGE_DIR` or private temp dir) under server-generated UUID filenames (`storage_key` never returned by APIs).
  - `backend/app/services/document_service.py`: Enforces sliding-window upload rate limit (`DOCUMENT_UPLOAD_RATE_LIMIT_COUNT` / `DOCUMENT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS`), max file size (`DOCUMENT_MAX_FILE_SIZE_BYTES`), max docs per project (`DOCUMENT_MAX_PER_PROJECT`), SHA-256 deduplication, bounded synchronous executor extraction (`asyncio.to_thread`), and safe failure recovery so rows never remain stuck in `PROCESSING`.
- **Frontend Modules:** `frontend/src/features/documents/` (`DocumentUploadDropzone.tsx`, `DocumentLibrarySection.tsx`, `DocumentContentModal.tsx`), `frontend/src/hooks/useProjectDocuments.ts`, `frontend/src/lib/document-helpers.ts`.

### Data Flow

```mermaid
flowchart LR
    Upload["POST /projects/{id}/documents\n(Multipart PDF/DOCX)"] --> Val["Extension + Magic-Byte +\nSize/Rate-Limit Checks"]
    Val --> PrivStore["Private Storage Write\n(Server UUID Filename)"]
    PrivStore --> Extract["Bounded Thread Extraction\n(pypdf / python-docx)"]
    Extract -- "Image-only PDF" --> OCR["Status: OCR_REQUIRED"]
    Extract -- "Text Extracted" --> Completed["Status: COMPLETED\n(Page Segments + SHA-256)"]
    Completed --> AI["POST /projects/{id}/generate\n(<untrusted_document_content> Envelope)"]
    AI --> Reqs["Requirements Table\n(source_document_id, source_page, is_inferred)"]
```

### Security Controls
- Never trusts client-provided MIME types or filenames; strips directory components and generates internal `storage_key`s omitted from public DTOs.
- Enforces file size (`10 MB` default), extracted char budget (`100,000`), page limit (`200`), per-project document cap (`10`), and AI prompt context cap (`40,000`).
- Prompt-injection boundary wraps document text inside `<untrusted_document_content>` markers with explicit system instructions to ignore embedded directives inside uploaded client files.

### Verification Evidence & Known Limitations
- **Verified locally:** Real PDF/DOCX parser tests, spoofed extension/MIME rejection, prompt-injection tests, rate-limiting, cross-tenant RLS isolation, and Postgres FK retention in `backend/tests/test_document_intelligence.py` plus frontend tests in `frontend/tests/documentIntelligence.test.ts` and browser UI verification.
- **Known limitation:** BriefReady detects image-only scanned PDFs cleanly (`OCR_REQUIRED`) rather than fabricating text, as no OCR binary/service (e.g., Tesseract) is bundled.

---

## 2. Brief Version History & Change Comparison

### Problem Solved
Manual brief edits and regeneration from clarification answers previously risked losing historical context or leaving teams unable to audit what changed between revisions or safely revert.

### User Workflow
1. Inside **Project Brief**, click the **Version History** button or version badge (`vN · ...`).
2. Browse chronological snapshots newest-first (`AI Generated`, `User Edited`, `Clarification Sync`, `Restored`) with timestamps and revision notes.
3. Click any historical version to inspect a strictly read-only snapshot (`BriefVersionSnapshotView`).
4. Compare any two versions (`BriefVersionCompareView`) highlighting green additions, red removals, and amber modifications across scalar text, brief sections, requirements, clarifications, and deliverables.
5. Click **Restore This Version** to record a new current `RESTORED` version without overwriting or deleting history.

### Backend & Frontend Implementation
- **Database:** `20261212160000_brief_version_history.sql` creates append-only `public.project_brief_versions` with `brief_snapshot`, `requirements_snapshot`, `clarifications_snapshot`, `deliverables_snapshot` JSONB columns, `content_hash`, unique `(project_id, version_number)` constraints, and database immutability triggers (`prevent UPDATE/DELETE` for `briefready_app`).
- **Backend Modules:**
  - `backend/app/repositories/brief_versions_repository.py`: Transactionally creates snapshots serialized by `pg_advisory_xact_lock` / row locks so concurrent edits never collide.
  - `backend/app/services/brief_diff_service.py`: Deterministic content hashing (preventing duplicate no-op versions), normalization, clarification-to-brief synchronization, and structured section/entity diff calculation.
  - `backend/app/services/project_service.py`: Automatically records snapshots on initial project generation, brief edits (`USER_EDITED`), regeneration (`AI_GENERATED`), clarification answers that update the brief (`CLARIFICATION_SYNC`), and version restoration (`RESTORED`) — while keeping deliverable toggles version-neutral.
- **Frontend Modules:** `BriefVersionHistoryPanel.tsx`, `BriefVersionSnapshotView.tsx`, `BriefVersionCompareView.tsx`, `useBriefVersionHistory.ts`, `brief-version-helpers.ts`.

### Data Flow

```mermaid
flowchart LR
    Edit["Edit / Regenerate / Clarify /\nRestore Action"] --> Hash["Compute Canonical Content Hash\n(Skip if Unchanged)"]
    Hash --> Lock["Acquire Project Lock Inside\ntenant_transaction()"]
    Lock --> BriefRow["Insert Next Current Row\nin project_briefs"]
    BriefRow --> SnapRow["Append Immutable Row\nin project_brief_versions"]
```

### Security & Verification Evidence
- **Security:** `project_brief_versions` grants `SELECT, INSERT` only to `briefready_app` with `FOR SELECT` / `FOR INSERT` owner RLS (`projects_actor_owns(...)`) and trigger enforcement blocking mutation/deletion.
- **Verified locally:** Concurrent version creation, duplicate no-op avoidance, deliverable toggle non-versioning, structured diff output, restore-as-new-version rollback checks, and cross-tenant isolation in `backend/tests/test_brief_version_history.py`, plus `frontend/tests/briefVersionHistory.test.ts` and browser verification.

---

## 3. Shareable Client Review & Approval

### Problem Solved
Consulting and product teams need external client stakeholders to review generated project briefs, answer open scoping questions, and approve or request revisions cleanly — without forcing client sign-ups or exposing raw discovery notes and internal agency context.

### User Workflow
1. **Owner:** In Project Brief -> **Client Review & Approval**, click **Create Share Link**, optionally specify a label, TTL (`1–90` days), and clarification reply permission, and copy the one-time `/review#<share_token>` link.
2. **Client:** Opens `/review#<share_token>`. The browser immediately extracts the token into volatile memory and scrubs `#<share_token>` from the address bar via `window.history.replaceState`.
3. **Client Review:** Client reads the read-only brief snapshot, answers open clarifications (if `allow_clarifications === true`), and clicks **Request Changes** (feedback required) or **Approve Brief** via an explicit confirmation dialog.
4. **Owner Tracking:** Project approval badge updates (`NONE` -> `PENDING_REVIEW` -> `APPROVED` / `CHANGES_REQUESTED`), client answers appear directly on workspace clarifications, full paginated review history (including reviewer email when supplied) shows in `#client-review-panel`, and links can be revoked anytime without losing review audit history.

### Backend & Frontend Implementation
- **Database (`20261212151000_round3_features.sql`):**
  - Adds `projects.approval_status` (`NONE`, `PENDING_REVIEW`, `APPROVED`, `CHANGES_REQUESTED`), `public.project_share_links` (storing SHA-256 `token_hash` only), and `public.project_brief_reviews` (`ON DELETE NO ACTION` on `project_briefs`, `ON DELETE SET NULL (share_link_id)` on link removal, cascading only on whole-project deletion).
  - Defines isolated `public.actor_share_hash()` + 6 `SECURITY DEFINER` RPCs (`get_shared_project_context`, `get_shared_current_brief`, `list_shared_clarifications`, `list_shared_brief_reviews`, `answer_shared_clarification`, `submit_shared_brief_review`) callable strictly by `briefready_app`.
- **Backend Modules:**
  - `backend/app/db/context.py`: Binds `app.share_token_hash` inside `share_transaction()`, rejecting any attempt to combine `share_token_hash` with `actor_user_id` or `claim_token_hash`.
  - `backend/app/repositories/client_review_repository.py`, `backend/app/services/client_review_service.py` (with `PublicReviewRateLimiter`), `backend/app/api/routes/client_review.py`, and owner endpoints in `projects.py`.
- **Frontend Modules:** `frontend/src/services/clientReviewApi.ts`, `frontend/src/lib/client-review-helpers.ts`, `frontend/src/hooks/useProjectClientReview.ts`, `ProjectClientReviewSection.tsx`, `PublicClientReviewPage.tsx`, plus `/review` routing in `main.tsx` and `frontend/vercel.json`.

### Token Security & Data Isolation Flow

```mermaid
sequenceDiagram
    participant ClientBrowser as Client Browser (/review#token)
    participant PublicAPI as FastAPI (/api/v1/shared-review/*)
    participant DB as PostgreSQL (briefready_app)
    participant RPC as SECURITY DEFINER RPCs

    ClientBrowser->>ClientBrowser: Read #token into heap RAM & scrub URL via replaceState
    ClientBrowser->>PublicAPI: GET /api/v1/shared-review (Header: X-Share-Token only)
    PublicAPI->>PublicAPI: Check IP Rate Limit & Compute SHA-256(token)
    PublicAPI->>DB: share_transaction(): SET LOCAL ROLE briefready_app + app.share_token_hash
    DB->>RPC: Call get_shared_*() RPCs (Direct table SELECTs fail closed -> 0 rows)
    RPC-->>PublicAPI: Sanitized title, brief, allowed clarifications, link-scoped reviews
    PublicAPI-->>ClientBrowser: 200 JSON (No project_id, original_text, project_context, or email)
```

### Verification Evidence & Known Limitations
- **Verified locally:** Full Python/Postgres concurrency tests (`asyncio.gather` concurrent reviews), sibling link review isolation, direct table SELECT fail-closed checks, revocation/expiry (`404`), rate limits (`429`), unit tests (`clientReview.test.ts`), and browser verification at `1440×900` & `375×812` against a local Task 6 mock contract server.
- **Known limitations:** Live Render/Supabase integration and live public Vercel `/review` smoke tests await production migration execution.

---

## 4. Implemented REST API Reference

Base prefix: `/api/v1` (except `GET /health`). All errors use the unified envelope `{ "error": { "code", "message", "details" } }`.

### 4.1 Health & Core Stateless AI Routes
| Method | Route | Auth | Purpose | Key Errors |
| --- | --- | --- | --- | --- |
| `GET` | `/health` | None | Process & DB pool health status | `503` |
| `POST` | `/api/v1/analyze` | None | Stateless requirement classification | `422`, `429`, `502`, `503`, `504` |
| `POST` | `/api/v1/clarifications` | None | Stateless clarification question synthesis | `422`, `429`, `502`, `503`, `504` |
| `POST` | `/api/v1/brief` | None | Stateless `ProjectBrief` synthesis | `422`, `429`, `502`, `503`, `504` |
| `POST` | `/api/v1/deliverables` | None | Stateless deliverables generation | `422`, `429`, `502`, `503`, `504` |
| `POST` | `/api/v1/generate` | None | Full stateless AI pipeline | `422`, `429`, `502`, `503`, `504` |

### 4.2 Projects, Workspace, Clarifications & Deliverables
*(Actor auth accepts `Authorization: Bearer <supabase_jwt>` or valid `X-Claim-Token`; project creation accepts optional auth and mints an `X-Claim-Token` if anonymous.)*

| Method | Route | Auth | Purpose | Key Errors |
| --- | --- | --- | --- | --- |
| `GET` | `/api/v1/projects` | Owner / Claim | List caller-owned projects (`status`, `limit`, `offset`) | `401`, `422` |
| `POST` | `/api/v1/projects` | Optional / Claim | Create draft project | `401`, `422` |
| `POST` | `/api/v1/projects/generate` | Optional / Claim | Run full AI pipeline & persist project atomically | `401`, `422`, `429`, `502`, `504` |
| `GET` | `/api/v1/projects/{project_id}` | Owner / Claim | Load full workspace + documents + deliverables | `401`, `404` |
| `PATCH` | `/api/v1/projects/{project_id}` | Owner / Claim | Update project title, context, text, or status | `401`, `404`, `422` |
| `DELETE` | `/api/v1/projects/{project_id}` | Owner / Claim | Delete project & cascaded artifacts | `401`, `404` |
| `POST` | `/api/v1/projects/{project_id}/claim` | Bearer JWT + `X-Claim-Token` | Transfer anonymous project to authenticated user | `401`, `404` |
| `POST` | `/api/v1/projects/{project_id}/generate` | Owner / Claim | Re-analyze existing project (includes completed docs) | `401`, `404`, `429`, `502` |
| `PATCH` | `/api/v1/projects/{project_id}/clarifications/{clarification_id}` | Owner / Claim | Save/clear clarification answer (syncs brief if answered) | `401`, `404`, `422` |
| `PATCH` | `/api/v1/projects/{project_id}/deliverables/{deliverable_id}` | Owner / Claim | Toggle deliverable completion state | `401`, `404`, `422` |

### 4.3 Brief Editing & Version History
| Method | Route | Auth | Purpose | Key Errors |
| --- | --- | --- | --- | --- |
| `PUT` | `/api/v1/projects/{project_id}/brief` | Owner / Claim | Save edited brief as new `USER_EDITED` version | `401`, `404`, `422` |
| `POST` | `/api/v1/projects/{project_id}/brief/regenerate` | Owner / Claim | Regenerate brief using answered clarifications | `401`, `404`, `429`, `502` |
| `GET` | `/api/v1/projects/{project_id}/brief/current` | Owner / Claim | Fetch active brief version snapshot | `401`, `404` |
| `GET` | `/api/v1/projects/{project_id}/brief/versions` | Owner / Claim | List paginated version history newest first (`limit`, `offset`) | `401`, `404`, `422` |
| `GET` | `/api/v1/projects/{project_id}/brief/compare` | Owner / Claim | Compare `from_version` and `to_version` structured diffs | `401`, `404`, `422` |
| `GET` | `/api/v1/projects/{project_id}/brief/versions/{version_ref}` | Owner / Claim | Inspect specific version by integer or UUID | `401`, `404`, `422` |
| `POST` | `/api/v1/projects/{project_id}/brief/versions/{version_ref}/restore` | Owner / Claim | Restore historical version as a new `RESTORED` version | `401`, `404`, `422` |

### 4.4 Document Intelligence
| Method | Route | Auth | Purpose | Key Errors |
| --- | --- | --- | --- | --- |
| `POST` | `/api/v1/projects/{project_id}/documents` | Owner / Claim | Upload PDF/DOCX multipart file, store privately, extract text | `401`, `404`, `413`, `422`, `429` |
| `GET` | `/api/v1/projects/{project_id}/documents` | Owner / Claim | List uploaded documents without internal storage keys | `401`, `404` |
| `GET` | `/api/v1/projects/{project_id}/documents/{document_id}` | Owner / Claim | Poll extraction status, page count, and error codes | `401`, `404` |
| `GET` | `/api/v1/projects/{project_id}/documents/{document_id}/content` | Owner / Claim | Retrieve extracted text, page segments, & attributed reqs | `401`, `404` |
| `POST` | `/api/v1/projects/{project_id}/documents/{document_id}/reprocess` | Owner / Claim | Retry extraction cleanly on privately stored file | `401`, `404`, `429` |
| `DELETE` | `/api/v1/projects/{project_id}/documents/{document_id}` | Owner / Claim | Delete metadata & private binary file | `401`, `404` |

### 4.5 Owner Share Links & Review Audit History
| Method | Route | Auth | Purpose | Key Errors |
| --- | --- | --- | --- | --- |
| `POST` | `/api/v1/projects/{project_id}/share-links` | Owner / Claim | Mint expiring share link; returns raw `share_token` **once** | `401`, `404`, `409`, `422` |
| `GET` | `/api/v1/projects/{project_id}/share-links` | Owner / Claim | List active, expired & revoked links (never exposes hashes) | `401`, `404` |
| `GET` | `/api/v1/projects/{project_id}/share-links/{share_link_id}` | Owner / Claim | Retrieve single share-link status/metadata | `401`, `404` |
| `POST` | `/api/v1/projects/{project_id}/share-links/{share_link_id}/revoke` | Owner / Claim | Revoke link immediately without removing audit history | `401`, `404` |
| `GET` | `/api/v1/projects/{project_id}/reviews` | Owner / Claim | Paginated review history (`limit`, `offset`, includes `reviewer_email`) | `401`, `404`, `422` |

### 4.6 Public Client Review Portal
*(Header `X-Share-Token: <raw_token>` required; rate-limited per IP; owner JWT / `X-Claim-Token` rejected/never combined.)*

| Method | Route | Auth | Purpose | Key Errors |
| --- | --- | --- | --- | --- |
| `GET` | `/api/v1/shared-review` | `X-Share-Token` | Read-only title, status, brief, allowed clarifications & link reviews | `401`, `404`, `429` |
| `GET` | `/api/v1/shared-review/brief` | `X-Share-Token` | Read-only current brief snapshot | `401`, `404`, `429` |
| `GET` | `/api/v1/shared-review/clarifications` | `X-Share-Token` | Clarification list (`[]` when `allow_clarifications=false`) | `401`, `404`, `429` |
| `PATCH` | `/api/v1/shared-review/clarifications/{clarification_id}` | `X-Share-Token` | Answer open question in active run (`1..2000` chars) | `401`, `403`, `404`, `422`, `429` |
| `POST` | `/api/v1/shared-review/approve` | `X-Share-Token` | Submit immutable `APPROVED` decision | `401`, `404`, `422`, `429` |
| `POST` | `/api/v1/shared-review/request-changes` | `X-Share-Token` | Submit immutable `CHANGES_REQUESTED` decision (`feedback` required) | `401`, `404`, `422`, `429` |

---

## 5. Security Boundaries Summary

| Boundary | Enforcement Mechanism |
| --- | --- |
| **Supabase JWT Auth** | `SupabaseJWTVerifier` validates `ES256`/`RS256` tokens via `<SUPABASE_URL>/auth/v1/.well-known/jwks.json` (plus optional `HS256`), rejects `alg=none`, and validates `iss` & `aud`. |
| **Anonymous Claim Tokens** | Minted via `secrets.token_urlsafe(32)`, passed in `X-Claim-Token`, stored as lowercase 64-hex SHA-256 (`claim_token_hash`), transferred atomically via `claim_anonymous_project()`. |
| **Share Tokens (`/review`)** | Sent in URL fragment `#<share_token>`, captured into JS heap RAM, immediately scrubbed from `window.history.replaceState`, passed solely in `X-Share-Token` header; hashed to `token_hash` before binding `app.share_token_hash`. |
| **Tenant & Role Isolation** | Every repository query executes inside `tenant_transaction()` or `share_transaction()`, calling `SET LOCAL ROLE briefready_app` (`NOBYPASSRLS`) and `set_config` GUCs. `share_token_hash` cannot coexist with owner actors (`ValueError`). |
| **Private Document Storage** | Files stored outside Vite public assets and API static mounts under generated storage keys; deleted when a document record is removed. |
| **Upload Validation** | Double check of file extension and magic bytes (`%PDF-` / PK ZIP `[Content_Types].xml` + `word/document.xml`), empty/encrypted rejection, byte & page ceilings. |
| **Prompt Injection Defense** | Extracted text isolated inside `<untrusted_document_content>` envelopes; LLM instructed to treat document body as data only. |
| **Review Audit History** | Reviews append immutable rows referencing `project_briefs` with `ON DELETE NO ACTION`; revoking a link keeps submitted decisions intact and isolates sibling share links' review feeds. |
| **Rate Limiting** | In-memory sliding windows protect both document upload/reprocess (`20/60s` default) and public client review endpoints (`60/60s` default, HTTP `429`). |

---

## 6. Verification Summary (Local Tasks 1–7)

- **Backend (`cd backend; .\.venv\Scripts\python.exe -m pytest -q`):** `272 passed, 0 failed` (includes offline unit/API suites plus real local PostgreSQL 18 integration suites in `test_security_migration.py`, `test_brief_version_history.py`, `test_document_intelligence.py`, and `test_client_review.py`).
- **Frontend (`cd frontend`):** `npm test` (`30 passed, 0 failed`), `npm run lint` (`0` errors), `npx tsc -b` (`0` errors), `npm run build` (`vite build` succeeded).
- **Browser E2E (Local Mock Server Only):** Exercised owner create/copy/revoke, `/review#<token>` fragment scrub, read-only brief, clarification answers, Request Changes & Approve confirmation dialogs, and expired/revoked failsafe at `1440×900` and `375×812` against temporary local servers (`127.0.0.1:5174` + `127.0.0.1:18100`). **Live Supabase, Render, and Vercel deployments were not modified or tested against Round 3 migrations yet.**

---

## 7. Roadmap & Known Limitations

### Implemented in Round 3 & Verified Locally
- Client Document Intelligence (PDF/DOCX upload, private storage, page segments, source attribution, AI analysis integration, UI viewer/library).
- Brief Version History (immutable snapshots, structured comparison diffs, version restoration, Version History drawer).
- Shareable Client Review & Approval (owner share-link controls, isolated public `/review` portal, clarification replies, Approve / Request Changes workflow).

### Pending Production Verification
- Explicit owner sign-off and execution of pending Round 3 database migrations (`20261212151000`, `20261212160000`, `20261212170000`) on live Supabase.
- Live deployment push and end-to-end smoke testing across Render backend, Vercel SPA `/review` routing, Supabase Auth, and Groq API.

### Known Limitations & Future Improvements
- **In-Memory Rate Limiting:** Both `UploadRateLimiter` and `PublicReviewRateLimiter` keep sliding windows per Python worker process; scaling horizontally across multiple backend replicas should migrate rate-limit counters to shared Redis or PostgreSQL.
- **No Built-In OCR Engine:** Scanned image-only PDFs are accurately flagged `OCR_REQUIRED`; adding an optional worker queue with Tesseract / vision OCR is a future enhancement.
- **Ephemeral Local Document Disk:** On Render free/ephemeral filesystems without a mounted persistent disk (`DOCUMENT_STORAGE_DIR`), raw document binaries do not survive container restarts (though extracted text/metadata persist in PostgreSQL). Migrating binaries to private Supabase Storage / S3 buckets is recommended for multi-instance persistence.
- **Frontend Bundle Size Warning:** Vite reports ~`705 kB` minified main JS bundle (`>500 kB`); code-splitting the public review route and diff/modal views with `React.lazy` can reduce initial bundle size further.

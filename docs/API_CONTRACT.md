# BriefReady — API Contract (Frontend Coordination)

**Prepared for:** Sushma (Frontend)  
**Author:** Sajit Thakur (Team Leader + AI & Backend Developer)  
**Status:** Phase 3 — Task 3.9 (All Phase 3 endpoints active, including unified `POST /api/v1/generate`; requires `GROQ_API_KEY` in `backend/.env` for live AI execution)

---

## 1. Existing Active Endpoints

### `GET /health`
Returns service health and environment metadata.

**Response (`200 OK`):**
```json
{
  "status": "ok",
  "service": "BriefReady API",
  "version": "0.1.0",
  "environment": "development"
}
```

---

## 2. Client Request Analysis Endpoint

### Endpoint Details
- **URL:** `/api/v1/analyze`
- **HTTP Method:** `POST`
- **Content-Type:** `application/json`

### Request Schema (`ClientRequest`)
Submitted by the frontend when sending an unstructured client request for analysis.

| Field | Type | Required | Constraints / Notes |
| --- | --- | --- | --- |
| `original_text` | `string` | Yes | Non-empty after trimming whitespace; max 20,000 chars |
| `project_context` | `string \| null` | No | Optional domain/platform context; max 5,000 chars; blank strings normalize to `null` |

**Example Request JSON:**
```json
{
  "original_text": "We need a client portal where customers can log in with email and password, upload project documents, and see status updates. The dashboard should be super fast and modern. Let us launch next month.",
  "project_context": "B2B agency client onboarding web application"
}
```

---

### Requirement Classification Status (`RequirementStatus`)
Allowed enum values (exact uppercase strings):
- `"CONFIRMED"` — Clearly specified in the client request.
- `"UNCLEAR"` — Mentioned in the client request, but ambiguous or lacking measurable acceptance criteria.
- `"MISSING"` — Essential requirement omitted from the client request that must be defined before delivery.

---

### Requirement Item (`Requirement`)

| Field | Type | Required | Constraints / Notes |
| --- | --- | --- | --- |
| `id` | `string` | Yes | Non-empty identifier (e.g., `"REQ-001"`), max 64 chars |
| `title` | `string` | Yes | Non-empty summary title, max 200 chars |
| `description` | `string` | Yes | Non-empty detailed description, max 2,000 chars |
| `status` | `RequirementStatus` | Yes | `"CONFIRMED" \| "UNCLEAR" \| "MISSING"` |
| `source_text` | `string \| null` | No | Exact client wording excerpt; `null` when `MISSING` |
| `clarification_needed` | `boolean` | Yes | `true` when follow-up with client is needed |

---

### Successful Response Structure (`200 OK` — `AnalysisResponse`)

| Field | Type | Required | Constraints / Notes |
| --- | --- | --- | --- |
| `original_request` | `string` | Yes | Non-empty original request text |
| `requirements` | `Requirement[]` | Yes | List of extracted requirements |
| `total_requirements` | `integer` | Yes | `>= 0`; must equal `requirements.length` |
| `confirmed_count` | `integer` | Yes | `>= 0`; must equal count of `"CONFIRMED"` items |
| `unclear_count` | `integer` | Yes | `>= 0`; must equal count of `"UNCLEAR"` items |
| `missing_count` | `integer` | Yes | `>= 0`; must equal count of `"MISSING"` items |

**Example Response JSON:**
```json
{
  "original_request": "We need a client portal where customers can log in with email and password, upload project documents, and see status updates. The dashboard should be super fast and modern. Let us launch next month.",
  "requirements": [
    {
      "id": "REQ-001",
      "title": "Email and Password Authentication",
      "description": "Customers must be able to sign in using email and password credentials.",
      "status": "CONFIRMED",
      "source_text": "customers can log in with email and password",
      "clarification_needed": false
    },
    {
      "id": "REQ-002",
      "title": "Dashboard Performance Target",
      "description": "Target load time and concurrency expectations are not quantified.",
      "status": "UNCLEAR",
      "source_text": "The dashboard should be super fast and modern.",
      "clarification_needed": true
    },
    {
      "id": "REQ-003",
      "title": "Supported Document File Types and Size Limits",
      "description": "Allowed file formats, maximum upload size, and retention rules are unspecified.",
      "status": "MISSING",
      "source_text": null,
      "clarification_needed": true
    }
  ],
  "total_requirements": 3,
  "confirmed_count": 1,
  "unclear_count": 1,
  "missing_count": 1
}
```

---

## 3. Future Output Models (Contracts Ready)

These schemas are defined in `backend/app/schemas/output_models.py` for upcoming phases:

### `ProjectBrief`
Editable structured project brief:
```json
{
  "title": "Agency Client Portal MVP",
  "summary": "Web portal enabling clients to sign in, upload documents, and track project status.",
  "objectives": ["Centralize client file sharing and status visibility"],
  "scope_in": ["Email/password login", "Document upload", "Status dashboard"],
  "scope_out": ["Native mobile applications"],
  "target_users": ["Agency clients", "Account managers"],
  "constraints": ["Target launch within 1 month"],
  "assumptions": ["Single workspace per client account"]
}
```

### `DeliverableItem`
Checklist item linked to extracted requirements:
```json
{
  "id": "DEL-001",
  "title": "Authentication Module",
  "description": "Implement email/password login and session handling.",
  "category": "Backend",
  "completed": false,
  "related_requirement_ids": ["REQ-001"]
}
```

### `ClarificationQuestion`
Prioritised follow-up question (`priority`: `"HIGH" | "MEDIUM" | "LOW"`):
```json
{
  "id": "CLR-001",
  "question": "Which file types and maximum file size should document uploads support?",
  "priority": "HIGH",
  "reason": "Required to configure storage limits and upload validation.",
  "related_requirement_ids": ["REQ-003"],
  "answered": false,
  "answer": null
}
```

---

## 4. Consistent Error Response Structures

All error responses share the unified `ErrorResponse` envelope:

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `error.code` | `string` | Yes | Machine-readable error identifier (`VALIDATION_ERROR`, `SERVICE_UNAVAILABLE`, `RATE_LIMIT_EXCEEDED`, `AI_PROVIDER_ERROR`, `AI_PROVIDER_TIMEOUT`, `HTTP_<status>`) |
| `error.message` | `string` | Yes | Human-readable error message suitable for logging or UI feedback |
| `error.details` | `object[] \| null` | No | Optional field-level validation details |

### Validation Error (`422 Unprocessable Entity`)
Returned when the request body is missing required fields, contains empty/whitespace `original_text`, has invalid JSON types, or is malformed JSON:
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed.",
    "details": [
      {
        "field": "body.original_text",
        "message": "String should have at least 1 character",
        "type": "string_too_short"
      }
    ]
  }
}
```

### Service Unavailable (`503 Service Unavailable`)
Returned by `POST /api/v1/analyze` until the AI analysis engine is configured and enabled:
```json
{
  "error": {
    "code": "SERVICE_UNAVAILABLE",
    "message": "AI analysis engine is not configured yet. Please try again once AI integration is enabled.",
    "details": null
  }
}
```

---

## 5. Frontend Integration & CORS Configuration

### Local Backend Base URL
- Default API base URL: `http://127.0.0.1:8000` (or `http://localhost:8000`)
- Interactive Swagger docs: `http://127.0.0.1:8000/docs`

### CORS Policy
The backend uses FastAPI `CORSMiddleware` configured via environment variables in `backend/.env`:
- **`CORS_ALLOWED_ORIGINS`** (comma-separated URLs or JSON array):
  - Default in `development`: `http://localhost:5173,http://127.0.0.1:5173`
  - Production (`ENVIRONMENT=production`): defaults to `[]` (no origins allowed unless explicitly configured); wildcard `*` is rejected.
- **Allowed HTTP Methods:** `GET`, `POST`, `OPTIONS`
- **Allowed Request Headers:** `Content-Type`, `Accept`
- **Credentials (`CORS_ALLOW_CREDENTIALS`):** `false` by default (authentication is not yet implemented, so frontend requests must **not** set `credentials: "include"`).

### Frontend `fetch` Example (React / Vite)
```ts
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export async function analyzeClientRequest(originalText: string, projectContext?: string) {
  const response = await fetch(`${API_BASE_URL}/api/v1/analyze`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Accept": "application/json",
    },
    body: JSON.stringify({
      original_text: originalText,
      project_context: projectContext ?? null,
    }),
  });

  const data = await response.json();
  if (!response.ok) {
    // Unified ErrorResponse: data.error.code, data.error.message, data.error.details
    throw data.error;
  }
  return data;
}
```

### Adding Another Frontend Origin Locally
If the Vite dev server runs on another port (for example `3000`), add it to `backend/.env`:
```env
CORS_ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000
```

---

## 6. Groq AI Provider Configuration

`POST /api/v1/analyze` uses `GroqAIAnalyzer` (implementing `BaseAIAnalyzer`) via `groq.AsyncGroq`.

### Environment Variables (`backend/.env`)

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `GROQ_API_KEY` | For live AI analysis | `null` (unset) | Secret Groq API key loaded via `SecretStr`. Never commit or expose in logs/responses. |
| `GROQ_MODEL` | No | `openai/gpt-oss-120b` | Groq chat completion model identifier. |
| `GROQ_TIMEOUT_SECONDS` | No | `30.0` | Request timeout in seconds (`> 0` and `<= 300`). |

### Safe API-Key Setup Instructions
1. Copy `backend/.env.example` to `backend/.env` (note: `.env` is ignored by `.gitignore`).
2. Add your Groq key to `backend/.env` (never commit this file or paste real keys into source control):
   ```env
   GROQ_API_KEY=your-actual-groq-api-key
   GROQ_MODEL=openai/gpt-oss-120b
   GROQ_TIMEOUT_SECONDS=30.0
   ```
3. Restart the FastAPI server so `Settings` loads the key.

### Expected Provider Failure Behavior
All provider errors are sanitized into the unified `ErrorResponse` envelope (no raw stack traces, upstream tokens, or credentials are ever exposed):

| Condition | HTTP Status | `error.code` |
| --- | --- | --- |
| `GROQ_API_KEY` not configured | `503` | `SERVICE_UNAVAILABLE` |
| Groq authentication / permission failure | `503` | `SERVICE_UNAVAILABLE` |
| Groq network connection failure or upstream `5xx` | `503` | `SERVICE_UNAVAILABLE` |
| Groq rate limit exceeded | `429` | `RATE_LIMIT_EXCEEDED` |
| Groq request timeout | `504` | `AI_PROVIDER_TIMEOUT` |
| Invalid JSON, empty output, or Pydantic schema mismatch | `502` | `AI_PROVIDER_ERROR` |

---

## 7. Clarification Questions Endpoint (`POST /api/v1/clarifications`)

Generates prioritised client follow-up questions solely for `UNCLEAR` and `MISSING` requirements from a validated `AnalysisResponse`.

### Endpoint Details
- **URL:** `/api/v1/clarifications`
- **HTTP Method:** `POST`
- **Content-Type:** `application/json`

### Request Schema (`ClarificationsRequest`)
```json
{
  "analysis": {
    "original_request": "I need a portfolio website with a contact form. My budget is around ₹25,000. I have not decided the deadline yet.",
    "requirements": [
      {
        "id": "REQ-001",
        "title": "Contact form",
        "description": "Include a contact form for visitor inquiries.",
        "status": "CONFIRMED",
        "source_text": "a contact form",
        "clarification_needed": false
      },
      {
        "id": "REQ-002",
        "title": "Budget",
        "description": "Approximate budget around ₹25,000.",
        "status": "UNCLEAR",
        "source_text": "My budget is around ₹25,000.",
        "clarification_needed": true
      },
      {
        "id": "REQ-003",
        "title": "Project deadline",
        "description": "Deadline is undecided.",
        "status": "UNCLEAR",
        "source_text": "I have not decided the deadline yet.",
        "clarification_needed": true
      },
      {
        "id": "REQ-004",
        "title": "Hosting provision",
        "description": "Hosting preference was not mentioned.",
        "status": "MISSING",
        "source_text": null,
        "clarification_needed": true
      }
    ],
    "total_requirements": 4,
    "confirmed_count": 1,
    "unclear_count": 2,
    "missing_count": 1
  }
}
```

### Successful Response (`200 OK` — `ClarificationsResponse`)
- All generated questions always have `answered: false` and `answer: null`.
- Every `related_requirement_ids` entry references a valid `UNCLEAR` or `MISSING` requirement ID from `analysis.requirements`.
- If `analysis` has no `UNCLEAR` or `MISSING` requirements, the endpoint returns `questions: []` and all counts `0` immediately without calling Groq.

```json
{
  "questions": [
    {
      "id": "CLR-001",
      "question": "What is your target launch window or preferred project deadline?",
      "priority": "HIGH",
      "reason": "Clarifying the timeline determines sprint scope and delivery milestones.",
      "related_requirement_ids": ["REQ-003"],
      "answered": false,
      "answer": null
    },
    {
      "id": "CLR-002",
      "question": "Is ₹25,000 a strict maximum budget or an approximate estimate?",
      "priority": "HIGH",
      "reason": "Helps align feature scope and hosting choices with your budget.",
      "related_requirement_ids": ["REQ-002"],
      "answered": false,
      "answer": null
    },
    {
      "id": "CLR-003",
      "question": "Do you already have a domain and web hosting provider, or should hosting setup be included?",
      "priority": "MEDIUM",
      "reason": "Hosting setup affects deployment planning and ongoing costs.",
      "related_requirement_ids": ["REQ-004"],
      "answered": false,
      "answer": null
    }
  ],
  "total_questions": 3,
  "high_priority_count": 2,
  "medium_priority_count": 1,
  "low_priority_count": 0
}
```

---

## 8. Structured Project Brief Endpoint (`POST /api/v1/brief`)

Generates an editable `ProjectBrief` from a validated `AnalysisResponse`, optional `project_context`, and optional `clarifications`. Only answered clarifications (`answered: true` with a non-empty `answer`) can resolve `UNCLEAR` or `MISSING` requirements into confirmed scope.

### Endpoint Details
- **URL:** `/api/v1/brief`
- **HTTP Method:** `POST`
- **Content-Type:** `application/json`

### Request Schema (`ProjectBriefRequest`)
```json
{
  "analysis": {
    "original_request": "I need a portfolio website with a contact form. My budget is around ₹25,000. I have not decided the deadline yet.",
    "requirements": [
      {
        "id": "REQ-001",
        "title": "Contact form",
        "description": "Include a contact form for visitor inquiries.",
        "status": "CONFIRMED",
        "source_text": "a contact form",
        "clarification_needed": false
      },
      {
        "id": "REQ-002",
        "title": "Budget",
        "description": "Approximate budget around ₹25,000.",
        "status": "UNCLEAR",
        "source_text": "My budget is around ₹25,000.",
        "clarification_needed": true
      },
      {
        "id": "REQ-003",
        "title": "Project deadline",
        "description": "Deadline is undecided.",
        "status": "UNCLEAR",
        "source_text": "I have not decided the deadline yet.",
        "clarification_needed": true
      }
    ],
    "total_requirements": 3,
    "confirmed_count": 1,
    "unclear_count": 2,
    "missing_count": 0
  },
  "project_context": "Photography business website",
  "clarifications": [
    {
      "id": "CLR-001",
      "question": "Is ₹25,000 a strict maximum budget?",
      "priority": "HIGH",
      "reason": "Clarifies scope boundaries.",
      "related_requirement_ids": ["REQ-002"],
      "answered": true,
      "answer": "Yes, ₹25,000 is the maximum budget."
    }
  ]
}
```

### Successful Response (`200 OK` — `ProjectBrief`)
```json
{
  "title": "Photography Business Portfolio Website",
  "summary": "A portfolio website for a photography business featuring a visitor contact form, operating within a confirmed maximum budget of ₹25,000.",
  "objectives": [
    "Establish an online portfolio presence for the photography business",
    "Enable prospective clients to send inquiries via a contact form"
  ],
  "scope_in": [
    "Visitor contact form"
  ],
  "scope_out": [],
  "target_users": [
    "Prospective photography clients"
  ],
  "constraints": [
    "Maximum budget: ₹25,000"
  ],
  "assumptions": [
    "Pending confirmation: Target launch deadline has not been decided yet."
  ]
}
```

---

## 9. Deliverables Checklist Endpoint (`POST /api/v1/deliverables`)

Generates an actionable `DeliverableItem` checklist from a validated `AnalysisResponse` and an optional `ProjectBrief`.

### Endpoint Details
- **URL:** `/api/v1/deliverables`
- **HTTP Method:** `POST`
- **Content-Type:** `application/json`

### Request Schema (`DeliverablesRequest`)
```json
{
  "analysis": {
    "original_request": "I need a portfolio website with a photo gallery and contact form. I may need payment integration.",
    "requirements": [
      {
        "id": "REQ-001",
        "title": "Photo gallery",
        "description": "Include a gallery to display photographs.",
        "status": "CONFIRMED",
        "source_text": "a photo gallery",
        "clarification_needed": false
      },
      {
        "id": "REQ-002",
        "title": "Contact form",
        "description": "Include a visitor contact form.",
        "status": "CONFIRMED",
        "source_text": "contact form",
        "clarification_needed": false
      },
      {
        "id": "REQ-003",
        "title": "Payment integration",
        "description": "Tentative online payment capability.",
        "status": "UNCLEAR",
        "source_text": "I may need payment integration.",
        "clarification_needed": true
      }
    ],
    "total_requirements": 3,
    "confirmed_count": 2,
    "unclear_count": 1,
    "missing_count": 0
  },
  "project_brief": {
    "title": "Photography Portfolio Website",
    "summary": "Portfolio website with photo gallery and contact form.",
    "objectives": ["Showcase photography work"],
    "scope_in": ["Photo gallery", "Contact form"],
    "scope_out": ["Native mobile application"],
    "target_users": ["Prospective clients"],
    "constraints": [],
    "assumptions": ["Pending confirmation: Payment integration"]
  }
}
```

### Successful Response (`200 OK` — `DeliverablesResponse`)
- All items deterministically start with `completed: false`.
- Every deliverable links to valid requirement IDs in `analysis.requirements` and excludes `ProjectBrief.scope_out`.
- `total_deliverables` always equals `deliverables.length`.

```json
{
  "deliverables": [
    {
      "id": "DEL-001",
      "title": "Photo Gallery Module",
      "description": "Build a responsive photo gallery displaying portfolio images.",
      "category": "Frontend",
      "completed": false,
      "related_requirement_ids": ["REQ-001"]
    },
    {
      "id": "DEL-002",
      "title": "Visitor Contact Form",
      "description": "Implement visitor inquiry form with input validation and submission handling.",
      "category": "Backend",
      "completed": false,
      "related_requirement_ids": ["REQ-002"]
    }
  ],
  "total_deliverables": 2
}
```

---

## 10. End-to-End BriefReady Pipeline (`POST /api/v1/generate`)

Executes the complete Phase 3 BriefReady workflow from a single `ClientRequest`.

### Endpoint Details
- **URL:** `/api/v1/generate`
- **HTTP Method:** `POST`
- **Content-Type:** `application/json`

### Pipeline Execution Sequence
1. **Requirement Extraction & Classification:** Runs `AnalysisService.analyze_client_request` (`ClientRequest` → `AnalysisResponse`).
2. **Concurrent Generation:** Runs `ClarificationService.generate_clarifications` and `BriefService.generate_brief` concurrently via `asyncio.gather` (short-circuiting clarifications if there are zero `UNCLEAR`/`MISSING` items).
3. **Deliverables Generation:** Runs `DeliverablesService.generate_deliverables` using both `AnalysisResponse` and the generated `ProjectBrief`.
4. **Cross-Artifact Validation:** Verifies all `clarifications` and `deliverables` reference valid requirement IDs, `answered=false` / `answer=null`, `completed=false`, `ProjectBrief` scope isolation, and `scope_out` exclusions.

### Request Schema (`ClientRequest`)
```json
{
  "original_text": "I need a portfolio website for my photography business. It should have a gallery of my photographs and a contact form. I want the website to work on mobile phones too. My budget is around ₹25,000. I have not decided the deadline yet. I may also need payment integration.",
  "project_context": "Photography business web presence"
}
```

### Successful Response (`200 OK` — `BriefReadyPipelineResponse`)
```json
{
  "analysis": {
    "original_request": "I need a portfolio website for my photography business. It should have a gallery of my photographs and a contact form. I want the website to work on mobile phones too. My budget is around ₹25,000. I have not decided the deadline yet. I may also need payment integration.",
    "requirements": [
      {
        "id": "REQ-001",
        "title": "Portfolio website",
        "description": "Create a portfolio website for the photography business.",
        "status": "CONFIRMED",
        "source_text": "I need a portfolio website for my photography business.",
        "clarification_needed": false
      },
      {
        "id": "REQ-002",
        "title": "Project deadline",
        "description": "Deadline has not been decided yet.",
        "status": "UNCLEAR",
        "source_text": "I have not decided the deadline yet.",
        "clarification_needed": true
      }
    ],
    "total_requirements": 2,
    "confirmed_count": 1,
    "unclear_count": 1,
    "missing_count": 0
  },
  "clarifications": [
    {
      "id": "CLR-001",
      "question": "What is your preferred launch window or deadline?",
      "priority": "HIGH",
      "reason": "Defines delivery timeline and milestones.",
      "related_requirement_ids": ["REQ-002"],
      "answered": false,
      "answer": null
    }
  ],
  "brief": {
    "title": "Photography Business Portfolio Website",
    "summary": "Portfolio website showcasing photography work with open timeline clarification.",
    "objectives": ["Showcase client photography online"],
    "scope_in": ["Portfolio website"],
    "scope_out": [],
    "target_users": ["Prospective photography clients"],
    "constraints": [],
    "assumptions": ["Pending confirmation: Project deadline has not been decided yet."]
  },
  "deliverables": [
    {
      "id": "DEL-001",
      "title": "Portfolio Website Foundation",
      "description": "Build the core portfolio website structure.",
      "category": "Frontend",
      "completed": false,
      "related_requirement_ids": ["REQ-001"]
    }
  ]
}
```

### Error Responses
Uses the unified `ErrorResponse` envelope documented in Section 4:
- `422 VALIDATION_ERROR`: Empty or invalid `ClientRequest`.
- `429 RATE_LIMIT_EXCEEDED`: Upstream Groq rate limit reached.
- `502 AI_PROVIDER_ERROR`: Invalid JSON, schema mismatch, ungrounded evidence, or cross-artifact integrity violation.
- `503 SERVICE_UNAVAILABLE`: Missing `GROQ_API_KEY`, provider authentication/connection error, or upstream `5xx`.
- `504 AI_PROVIDER_TIMEOUT`: Upstream Groq request timeout.

"""Dedicated Judge Demo login and idempotent ShopEase sample project orchestration."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path
import time
from typing import Protocol
from uuid import UUID

import httpx
from fastapi import Depends

from app.api.dependencies import AuthenticatedCaller, get_verifier_dependency
from app.core.auth import SupabaseJWTVerifier
from app.core.config import Settings, settings
from app.core.exceptions import ServiceUnavailableError, UnauthorizedError
from app.db.context import tenant_transaction
from app.db.pool import get_pool_epoch
from app.repositories import (
    DocumentsRepository,
    ProjectDocumentRecord,
    ProjectRecord,
    ProjectsRepository,
    UsersRepository,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import BriefReadyPipelineResponse
from app.schemas.output_models import (
    ClarificationPriority,
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)
from app.schemas.persistence import (
    JudgeDemoLoginResponse,
    JudgeSampleProjectResponse,
    ProjectWorkspaceResponse,
)
from app.schemas.requirement import Requirement, RequirementStatus
from app.services.document_service import (
    DocumentIntelligenceService,
    get_document_intelligence_service,
)
from app.services.project_service import (
    ProjectPersistenceService,
    get_project_persistence_service,
)
from app.services.rate_limiter import SlidingWindowRateLimiter

logger = logging.getLogger(__name__)

SHOPEASE_SAMPLE_TITLE = "ShopEase E-Commerce Platform"
SHOPEASE_SAMPLE_PROMPT = (
    "Build an e-commerce website called ShopEase.\n\n"
    "Users should be able to register, log in, browse products, search products by name, "
    "and view product categories.\n\n"
    "The website must have a responsive design for mobile and desktop.\n\n"
    "Create a modern, professional interface."
)
SHOPEASE_SAMPLE_CONTEXT = "ShopEase responsive e-commerce web application"
SHOPEASE_SAMPLE_PDF_FILENAME = "ShopEase_Project_Requirements.pdf"
DEFAULT_SHOPEASE_PDF_PATH = (
    Path(__file__).resolve().parent.parent / "assets" / SHOPEASE_SAMPLE_PDF_FILENAME
)

_MAX_DEMO_SESSION_CACHE_TTL_SECONDS = 900.0
_MIN_REMAINING_TOKEN_SECONDS = 120.0
_SAMPLE_PDF_CACHE: dict[Path, tuple[bytes, str]] = {}
_JUDGE_SESSION_CACHE: dict[tuple[str, str, int], tuple[JudgeDemoLoginResponse, float]] = {}
_JUDGE_REFRESH_LOCKS: dict[tuple[int, str, str, int], asyncio.Lock] = {}
_JUDGE_HTTP_CLIENTS: dict[tuple[int, float], httpx.AsyncClient] = {}


def clear_judge_demo_caches() -> None:
    """Clear in-memory ShopEase asset and verified demo session caches (used in tests)."""
    _SAMPLE_PDF_CACHE.clear()
    _JUDGE_SESSION_CACHE.clear()
    _JUDGE_REFRESH_LOCKS.clear()


def _get_judge_http_client(timeout_seconds: float = 15.0) -> httpx.AsyncClient:
    """Reuse a loop-scoped keep-alive HTTP client for Supabase Auth password grants."""
    loop = asyncio.get_running_loop()
    key = (id(loop), timeout_seconds)
    client = _JUDGE_HTTP_CLIENTS.get(key)
    if client is None or client.is_closed:
        for existing_key, existing_client in list(_JUDGE_HTTP_CLIENTS.items()):
            if existing_client.is_closed:
                _JUDGE_HTTP_CLIENTS.pop(existing_key, None)
        client = httpx.AsyncClient(timeout=timeout_seconds)
        _JUDGE_HTTP_CLIENTS[key] = client
    return client


def _get_refresh_lock(cache_key: tuple[str, str, int]) -> asyncio.Lock:
    loop_id = id(asyncio.get_running_loop())
    lock_key = (loop_id, cache_key[0], cache_key[1], cache_key[2])
    lock = _JUDGE_REFRESH_LOCKS.get(lock_key)
    if lock is None:
        lock = asyncio.Lock()
        _JUDGE_REFRESH_LOCKS[lock_key] = lock
    return lock


def _build_precomputed_shopease_pipeline(sample_document_id: UUID) -> BriefReadyPipelineResponse:
    """Return a precomputed, verbatim-grounded ShopEase pipeline snapshot for instant demo entry."""
    doc_label = f"{SHOPEASE_SAMPLE_PDF_FILENAME} (p. 1)"
    requirements = [
        Requirement(
            id="REQ-001",
            title="User registration and authentication",
            description="Users can create accounts and sign in to access shopping and order features.",
            status=RequirementStatus.CONFIRMED,
            source_text="Users should be able to register, log in, browse products, search products by name, and view product categories.",
            clarification_needed=False,
            source_type="USER_INPUT",
            source_label="Client request",
            category="Authentication & Accounts",
            priority="HIGH",
        ),
        Requirement(
            id="REQ-002",
            title="Responsive desktop and mobile storefront",
            description="Deliver a responsive, modern interface working cleanly across desktop and mobile viewports.",
            status=RequirementStatus.CONFIRMED,
            source_text="The website must have a responsive design for mobile and desktop.",
            clarification_needed=False,
            source_type="USER_INPUT",
            source_label="Client request",
            category="Frontend & UX",
            priority="HIGH",
        ),
        Requirement(
            id="REQ-003",
            title="Shopping cart and quantity management",
            description="Users can add products to their shopping cart and update item quantities prior to checkout.",
            status=RequirementStatus.CONFIRMED,
            source_text="1 Users can add products to a shopping cart and update quantities.",
            clarification_needed=False,
            source_document_id=sample_document_id,
            source_page=1,
            source_label=doc_label,
            source_type="DOCUMENT",
            category="Shopping Cart & Checkout",
            priority="HIGH",
        ),
        Requirement(
            id="REQ-004",
            title="Order placement and order history",
            description="Authenticated users can submit orders and review their previously placed orders.",
            status=RequirementStatus.CONFIRMED,
            source_text="2 Users can place orders.",
            clarification_needed=False,
            source_document_id=sample_document_id,
            source_page=1,
            source_label=doc_label,
            source_type="DOCUMENT",
            category="Orders & Fulfillment",
            priority="HIGH",
        ),
        Requirement(
            id="REQ-005",
            title="Admin product catalog CRUD",
            description="Administrators can add new products, edit existing product records, and remove items.",
            status=RequirementStatus.CONFIRMED,
            source_text="4 Admins can add, edit, and delete products.",
            clarification_needed=False,
            source_document_id=sample_document_id,
            source_page=1,
            source_label=doc_label,
            source_type="DOCUMENT",
            category="Admin Management",
            priority="HIGH",
        ),
        Requirement(
            id="REQ-006",
            title="Secure password storage and order privacy",
            description="Passwords must use secure hashing and customer order details must stay strictly isolated.",
            status=RequirementStatus.CONFIRMED,
            source_text="6 User passwords must be securely stored.",
            clarification_needed=False,
            source_document_id=sample_document_id,
            source_page=1,
            source_label=doc_label,
            source_type="DOCUMENT",
            category="Security & Privacy",
            priority="HIGH",
        ),
        Requirement(
            id="REQ-007",
            title="Admin order status workflow",
            description="Admins can update order statuses, though the exact status transitions require confirmation.",
            status=RequirementStatus.UNCLEAR,
            source_text="5 Admins can manage order statuses.",
            clarification_needed=True,
            source_document_id=sample_document_id,
            source_page=1,
            source_label=doc_label,
            source_type="DOCUMENT",
            category="Orders & Fulfillment",
            priority="MEDIUM",
        ),
        Requirement(
            id="REQ-008",
            title="Payment gateway selection",
            description="No payment processor has been selected yet for processing customer checkout transactions.",
            status=RequirementStatus.UNCLEAR,
            source_text="Payment gateway is not selected.",
            clarification_needed=True,
            source_document_id=sample_document_id,
            source_page=1,
            source_label=doc_label,
            source_type="DOCUMENT",
            category="Payments & Billing",
            priority="HIGH",
        ),
        Requirement(
            id="REQ-009",
            title="Refund policy and product reviews scope",
            description="Refund rules and whether customer product reviews are in initial release remain undefined.",
            status=RequirementStatus.UNCLEAR,
            source_text="Refund policy is not defined.",
            clarification_needed=True,
            source_document_id=sample_document_id,
            source_page=1,
            source_label=doc_label,
            source_type="DOCUMENT",
            category="Scope & Governance",
            priority="MEDIUM",
        ),
        Requirement(
            id="REQ-010",
            title="Shipping rate and tax calculation rules",
            description="Recommended specification: define flat-rate or carrier shipping rules and tax calculation before checkout build.",
            status=RequirementStatus.MISSING,
            source_text=None,
            clarification_needed=True,
            is_inferred=True,
            source_type="AI_INFERRED",
            category="Shopping Cart & Checkout",
            priority="MEDIUM",
        ),
        Requirement(
            id="REQ-011",
            title="Password reset and account recovery flow",
            description="Recommended baseline: specify email reset tokens and session expiry rules alongside user registration.",
            status=RequirementStatus.MISSING,
            source_text=None,
            clarification_needed=True,
            is_inferred=True,
            source_type="AI_INFERRED",
            category="Authentication & Accounts",
            priority="MEDIUM",
        ),
    ]
    analysis = AnalysisResponse(
        original_request=SHOPEASE_SAMPLE_PROMPT,
        requirements=requirements,
        total_requirements=len(requirements),
        confirmed_count=6,
        unclear_count=3,
        missing_count=2,
    )
    clarifications = [
        ClarificationQuestion(
            id="CLR-001",
            question="Which payment gateway (e.g. Stripe, Razorpay, PayPal) and payment methods should ShopEase integrate at launch?",
            priority=ClarificationPriority.HIGH,
            reason="Checkout API integration and PCI compliance boundaries depend on the chosen provider.",
            related_requirement_ids=["REQ-004", "REQ-008"],
        ),
        ClarificationQuestion(
            id="CLR-002",
            question="What refund window and approval rules apply to cancelled or returned orders, and should product reviews ship in v1?",
            priority=ClarificationPriority.HIGH,
            reason="Refund handling affects admin workflows and order lifecycle state transitions.",
            related_requirement_ids=["REQ-009"],
        ),
        ClarificationQuestion(
            id="CLR-003",
            question="Which exact order statuses (e.g. Pending, Paid, Shipped, Delivered, Cancelled) should admins manage?",
            priority=ClarificationPriority.MEDIUM,
            reason="Clear status definitions prevent mismatched fulfillment tracking between customers and admins.",
            related_requirement_ids=["REQ-007"],
        ),
    ]
    brief = ProjectBrief(
        title=SHOPEASE_SAMPLE_TITLE,
        summary=(
            "ShopEase is a responsive e-commerce web application enabling customers to register, "
            "sign in, browse categorized products, search by name, manage shopping carts, place "
            "orders, and view order history while giving admins catalog and order management."
        ),
        objectives=[
            "Launch a fast, responsive desktop and mobile e-commerce storefront.",
            "Support self-service customer onboarding, product discovery, cart management, and checkout.",
            "Provide secure admin controls for product CRUD and order status management.",
        ],
        scope_in=[
            "Customer registration, login, and secure credential hashing",
            "Category browsing, product name search, and responsive product views",
            "Persistent shopping cart, quantity edits, order submission, and order history",
            "Admin product management (create, edit, delete) and order status updates",
        ],
        scope_out=[
            "Customer product reviews (pending confirmation; excluded unless confirmed in v1)",
            "Multi-vendor marketplace onboarding",
        ],
        target_users=["Online shoppers (desktop and mobile)", "Store administrators"],
        constraints=[
            "Customer passwords must be hashed securely and customer order records kept strictly private.",
            "Product catalog pages must maintain low response latency.",
        ],
        assumptions=[
            "Single-merchant catalog at launch until payment gateway and refund policies are finalized.",
        ],
    )
    deliverables = [
        DeliverableItem(
            id="DEL-001",
            title="Authentication & Account Security",
            description="Implement user registration, login, hashed password storage, and private session boundaries.",
            category="Security",
            related_requirement_ids=["REQ-001", "REQ-006", "REQ-011"],
        ),
        DeliverableItem(
            id="DEL-002",
            title="Responsive Storefront & Category Catalog",
            description="Build desktop and mobile product listing, category navigation, and name search.",
            category="Frontend",
            related_requirement_ids=["REQ-002"],
        ),
        DeliverableItem(
            id="DEL-003",
            title="Shopping Cart & Checkout API",
            description="Deliver cart item quantity updates, order placement persistence, and tax/shipping hooks.",
            category="Backend",
            related_requirement_ids=["REQ-003", "REQ-004", "REQ-008", "REQ-010"],
        ),
        DeliverableItem(
            id="DEL-004",
            title="Customer Order History View",
            description="Allow authenticated customers to inspect their own past orders securely.",
            category="Frontend",
            related_requirement_ids=["REQ-004", "REQ-006"],
        ),
        DeliverableItem(
            id="DEL-005",
            title="Admin Product & Order Dashboard",
            description="Create role-gated CRUD workflows for products and order status transitions.",
            category="Admin",
            related_requirement_ids=["REQ-005", "REQ-007"],
        ),
    ]
    return BriefReadyPipelineResponse(
        analysis=analysis,
        brief=brief,
        deliverables=deliverables,
        clarifications=clarifications,
    )


class _InMemoryPdfUpload:
    """Minimal AsyncReadableUpload adapter for bundled sample PDF bytes."""

    def __init__(self, *, filename: str, raw_bytes: bytes) -> None:
        self.filename = filename
        self.content_type = "application/pdf"
        self._bytes = raw_bytes
        self._offset = 0

    async def read(self, size: int = -1) -> bytes:
        if self._offset >= len(self._bytes):
            return b""
        if size is None or size < 0:
            chunk = self._bytes[self._offset :]
            self._offset = len(self._bytes)
            return chunk
        chunk = self._bytes[self._offset : self._offset + size]
        self._offset += len(chunk)
        return chunk


class AuthVerifierProtocol(Protocol):
    """Minimal verifier protocol satisfied by SupabaseJWTVerifier."""

    async def verify_token(self, token: str): ...


def _norm_text(value: str) -> str:
    return " ".join(value.split())


def _is_verified_sample_document(
    doc: ProjectDocumentRecord,
    *,
    expected_sha256: str,
) -> bool:
    """Verify source integrity before reusing an existing extracted sample document."""
    extracted = (doc.extracted_text or "").strip()
    return (
        doc.filename == SHOPEASE_SAMPLE_PDF_FILENAME
        and doc.file_format == "PDF"
        and doc.extraction_status == "COMPLETED"
        and doc.content_sha256 == expected_sha256
        and doc.page_count == 1
        and bool(extracted)
        and doc.extracted_char_count == len(doc.extracted_text or "")
        and bool(doc.page_segments)
    )


class JudgeDemoRateLimiter(SlidingWindowRateLimiter):
    """Per-IP sliding-window limiter for judge demo authentication requests."""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: int,
        use_shared_store: bool = True,
        fail_closed_on_store_error: bool = True,
    ) -> None:
        # Reuse existing DB-allowed 'public_review' scope with disjoint 'judge_demo_login:' actor prefix.
        super().__init__(
            scope="public_review",
            max_requests=max_requests,
            window_seconds=window_seconds,
            exceeded_message="Too many judge demo login attempts. Please wait a moment and retry.",
            use_shared_store=use_shared_store,
            fail_closed_on_store_error=fail_closed_on_store_error,
        )


_default_demo_limiter = JudgeDemoRateLimiter(
    max_requests=settings.judge_demo_rate_limit_count,
    window_seconds=settings.judge_demo_rate_limit_window_seconds,
)


class JudgeDemoService:
    """Authenticates dedicated demo judge accounts cleanly and loads ShopEase deterministically."""

    def __init__(
        self,
        *,
        app_settings: Settings | None = None,
        jwt_verifier: AuthVerifierProtocol | None = None,
        users_repo: UsersRepository | None = None,
        projects_repo: ProjectsRepository | None = None,
        documents_repo: DocumentsRepository | None = None,
        document_service: DocumentIntelligenceService | None = None,
        project_service: ProjectPersistenceService | None = None,
        http_client: httpx.AsyncClient | None = None,
        rate_limiter: SlidingWindowRateLimiter | None = None,
        sample_pdf_path: Path | None = None,
        use_session_cache: bool | None = None,
    ) -> None:
        self._settings = app_settings or settings
        self._jwt_verifier = jwt_verifier or get_verifier_dependency()
        self._users_repo = users_repo or UsersRepository()
        self._projects_repo = projects_repo or ProjectsRepository()
        self._documents_repo = documents_repo or DocumentsRepository()
        self._document_service = document_service
        self._project_service = project_service
        self._http_client = http_client
        self._rate_limiter = rate_limiter or _default_demo_limiter
        self._sample_pdf_path = sample_pdf_path or DEFAULT_SHOPEASE_PDF_PATH
        self._use_session_cache = (
            use_session_cache
            if use_session_cache is not None
            else (http_client is None and jwt_verifier is None)
        )

    def _resolve_supabase_apikey(self) -> str | None:
        if self._settings.supabase_anon_key is not None:
            val = self._settings.supabase_anon_key.get_secret_value().strip()
            if val:
                return val
        if self._settings.supabase_service_role_key is not None:
            val = self._settings.supabase_service_role_key.get_secret_value().strip()
            if val:
                return val
        return None

    async def authenticate_judge_demo(self, *, client_ip: str) -> JudgeDemoLoginResponse:
        """Sign into the configured isolated demo account via Supabase Auth password grant."""
        supabase_url = (self._settings.supabase_url or "").strip().rstrip("/")
        demo_email = (self._settings.judge_demo_email or "").strip()
        demo_password = (
            self._settings.judge_demo_password.get_secret_value().strip()
            if self._settings.judge_demo_password is not None
            else ""
        )
        supabase_apikey = self._resolve_supabase_apikey() or ""

        if not (supabase_url and demo_email and demo_password and supabase_apikey):
            raise ServiceUnavailableError(
                message=(
                    "Judge demo login is not configured on this server. "
                    "Sign in manually or configure JUDGE_DEMO_EMAIL and JUDGE_DEMO_PASSWORD."
                ),
            )

        await self._rate_limiter.check_and_record_async(f"judge_demo_login:{client_ip}")

        cache_key = (supabase_url, demo_email.lower(), get_pool_epoch())
        if self._use_session_cache:
            cached = _JUDGE_SESSION_CACHE.get(cache_key)
            if cached is not None and cached[1] > time.monotonic():
                return cached[0]

        lock = _get_refresh_lock(cache_key)
        async with lock:
            if self._use_session_cache:
                cached = _JUDGE_SESSION_CACHE.get(cache_key)
                if cached is not None and cached[1] > time.monotonic():
                    return cached[0]

            token_url = f"{supabase_url}/auth/v1/token?grant_type=password"
            headers = {
                "apikey": supabase_apikey,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            payload = {"email": demo_email, "password": demo_password}

            try:
                client = self._http_client or _get_judge_http_client(timeout_seconds=15.0)
                response = await client.post(
                    token_url, headers=headers, json=payload, timeout=15.0
                )
            except httpx.HTTPError as exc:
                logger.warning("Judge demo Supabase token exchange error: type=%s", type(exc).__name__)
                raise ServiceUnavailableError(
                    message="Authentication service is temporarily unavailable.",
                ) from exc

            if response.status_code != 200:
                logger.warning(
                    "Judge demo Supabase token exchange rejected: status=%d",
                    response.status_code,
                )
                if response.status_code in {400, 401, 403}:
                    raise UnauthorizedError(
                        message="Configured judge demo account could not be authenticated.",
                    )
                raise ServiceUnavailableError(
                    message="Authentication service is temporarily unavailable.",
                )

            try:
                body = response.json()
            except ValueError as exc:
                raise ServiceUnavailableError(
                    message="Authentication service returned an invalid response.",
                ) from exc

            access_token = body.get("access_token") if isinstance(body, dict) else None
            refresh_token = body.get("refresh_token") if isinstance(body, dict) else None
            expires_in = body.get("expires_in") if isinstance(body, dict) else None
            if not isinstance(access_token, str) or not access_token.strip():
                raise ServiceUnavailableError(
                    message="Authentication service did not return a valid session token.",
                )
            if not isinstance(refresh_token, str) or not refresh_token.strip():
                raise ServiceUnavailableError(
                    message="Authentication service did not return a valid refresh token.",
                )

            claims = await self._jwt_verifier.verify_token(access_token)
            user = await self._users_repo.sync_authenticated_user(
                user_id=claims.user_id,
                email=claims.email,
                full_name=claims.full_name,
            )

            expires_in_int = int(expires_in) if isinstance(expires_in, int) else None
            result = JudgeDemoLoginResponse(
                access_token=access_token,
                refresh_token=refresh_token,
                token_type="bearer",
                expires_in=expires_in_int,
                user_id=user.id,
                email=user.email,
                full_name=user.full_name,
                is_demo=True,
            )
            if (
                self._use_session_cache
                and expires_in_int is not None
                and expires_in_int > int(_MIN_REMAINING_TOKEN_SECONDS + 30)
            ):
                ttl = min(
                    float(expires_in_int) - _MIN_REMAINING_TOKEN_SECONDS,
                    _MAX_DEMO_SESSION_CACHE_TTL_SECONDS,
                )
                if ttl > 0:
                    _JUDGE_SESSION_CACHE[cache_key] = (result, time.monotonic() + ttl)
            return result

    def _read_sample_pdf_bytes(self) -> tuple[bytes, str]:
        cached = _SAMPLE_PDF_CACHE.get(self._sample_pdf_path)
        if cached is not None:
            return cached
        if not self._sample_pdf_path.is_file():
            raise ServiceUnavailableError(
                message="Bundled ShopEase sample PDF asset is missing on the server.",
            )
        pdf_bytes = self._sample_pdf_path.read_bytes()
        entry = (pdf_bytes, hashlib.sha256(pdf_bytes).hexdigest())
        _SAMPLE_PDF_CACHE[self._sample_pdf_path] = entry
        return entry

    async def load_shopease_sample_project(
        self, caller: AuthenticatedCaller
    ) -> JudgeSampleProjectResponse:
        """Create or reuse the isolated ShopEase sample project, verified PDF, and precomputed brief."""
        assert self._document_service is not None
        assert self._project_service is not None

        pdf_bytes, expected_sha256 = self._read_sample_pdf_bytes()
        actor = caller.actor
        normalized_prompt = _norm_text(SHOPEASE_SAMPLE_PROMPT)

        project: ProjectRecord | None = None
        verified_doc_id: UUID | None = None
        existing_docs: list[ProjectDocumentRecord] = []
        reused_project = False
        reused_document = False
        workspace: ProjectWorkspaceResponse | None = None
        supports_inline_seeding = isinstance(self._project_service, ProjectPersistenceService)

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            owned_projects = await self._projects_repo.list_for_actor(
                actor, limit=50, connection=conn
            )
            for candidate in owned_projects:
                if candidate.status == "ARCHIVED":
                    continue
                if (
                    candidate.title == SHOPEASE_SAMPLE_TITLE
                    or _norm_text(candidate.original_text) == normalized_prompt
                ):
                    project = candidate
                    reused_project = True
                    break

            if project is None:
                project = await self._projects_repo.create_authenticated(
                    user_id=caller.user.id,
                    title=SHOPEASE_SAMPLE_TITLE,
                    original_text=SHOPEASE_SAMPLE_PROMPT,
                    project_context=SHOPEASE_SAMPLE_CONTEXT,
                    status="DRAFT",
                    connection=conn,
                )
            elif _norm_text(project.original_text) != normalized_prompt and project.status == "DRAFT":
                refreshed = await self._projects_repo.update_fields(
                    actor,
                    project.id,
                    title=SHOPEASE_SAMPLE_TITLE,
                    original_text=SHOPEASE_SAMPLE_PROMPT,
                    project_context=SHOPEASE_SAMPLE_CONTEXT,
                    connection=conn,
                )
                if refreshed is not None:
                    project = refreshed

            existing_docs = await self._documents_repo.list_for_project(
                actor, project.id, connection=conn
            )
            for doc in existing_docs:
                if _is_verified_sample_document(doc, expected_sha256=expected_sha256):
                    reused_document = True
                    verified_doc_id = doc.id
                    break

            # Single-transaction fast path when document is already verified and service is concrete.
            if reused_document and supports_inline_seeding and verified_doc_id is not None:
                assert isinstance(self._project_service, ProjectPersistenceService)
                current_brief = await self._project_service._briefs_repo.get_current_for_project(
                    actor, project.id, connection=conn
                )
                if current_brief is None and project.status == "DRAFT":
                    workspace = await self._project_service._persist_pipeline_snapshot(
                        actor=actor,
                        project=project,
                        pipeline=_build_precomputed_shopease_pipeline(verified_doc_id),
                        used_document_ids=[verified_doc_id],
                        is_initial_brief=True,
                        connection=conn,
                    )
                else:
                    workspace = await self._project_service._load_workspace_on_connection(
                        actor,
                        project.id,
                        connection=conn,
                        prefetched_project=project,
                        prefetched_brief=current_brief,
                        has_prefetched_brief=True,
                        prefetched_documents=existing_docs,
                    )

        if not reused_document:
            upload = _InMemoryPdfUpload(
                filename=SHOPEASE_SAMPLE_PDF_FILENAME,
                raw_bytes=pdf_bytes,
            )
            uploaded_summary = await self._document_service.upload_and_extract(
                actor,
                project_id=project.id,
                upload=upload,
            )
            verified_doc_id = uploaded_summary.id

        if workspace is None:
            if supports_inline_seeding and verified_doc_id is not None:
                assert isinstance(self._project_service, ProjectPersistenceService)
                async with tenant_transaction(
                    actor_user_id=actor.user_id,
                    claim_token_hash=actor.claim_token_hash,
                ) as conn:
                    current_brief = await self._project_service._briefs_repo.get_current_for_project(
                        actor, project.id, connection=conn
                    )
                    if current_brief is None and project.status == "DRAFT":
                        workspace = await self._project_service._persist_pipeline_snapshot(
                            actor=actor,
                            project=project,
                            pipeline=_build_precomputed_shopease_pipeline(verified_doc_id),
                            used_document_ids=[verified_doc_id],
                            is_initial_brief=True,
                            connection=conn,
                        )
                    else:
                        workspace = await self._project_service._load_workspace_on_connection(
                            actor,
                            project.id,
                            connection=conn,
                            prefetched_project=project,
                            prefetched_brief=current_brief,
                            has_prefetched_brief=True,
                        )
            else:
                workspace = await self._project_service.get_workspace(actor, project.id)

        return JudgeSampleProjectResponse(
            workspace=workspace,
            reused_project=reused_project,
            reused_document=reused_document,
            sample_pdf_filename=SHOPEASE_SAMPLE_PDF_FILENAME,
        )


def get_judge_demo_service(
    jwt_verifier: SupabaseJWTVerifier = Depends(get_verifier_dependency),
    document_service: DocumentIntelligenceService = Depends(get_document_intelligence_service),
    project_service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> JudgeDemoService:
    """FastAPI dependency provider for JudgeDemoService."""
    return JudgeDemoService(
        jwt_verifier=jwt_verifier,
        document_service=document_service,
        project_service=project_service,
    )

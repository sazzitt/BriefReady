"""Context-aware project classification, multi-source requirement consolidation, and structured report synthesis."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from app.schemas.analysis import AnalysisResponse
from app.schemas.output_models import ClarificationQuestion, DeliverableItem, ProjectBrief
from app.schemas.requirement import (
    DocumentAnalysisContext,
    Requirement,
    RequirementPriority,
    RequirementStatus,
)

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "application",
        "app",
        "as",
        "be",
        "build",
        "capability",
        "create",
        "feature",
        "features",
        "for",
        "functionality",
        "implement",
        "in",
        "include",
        "module",
        "must",
        "need",
        "needed",
        "of",
        "on",
        "or",
        "platform",
        "portal",
        "project",
        "provide",
        "required",
        "requirement",
        "requirements",
        "should",
        "support",
        "system",
        "the",
        "to",
        "user",
        "users",
        "website",
        "with",
    }
)


@dataclass(frozen=True, slots=True)
class ProjectTypeProfile:
    """Detected project classification, platform labels, and context-sensitive categories."""

    project_type: str
    platforms: tuple[str, ...]
    relevant_categories: tuple[str, ...]


def infer_project_type_profile(
    original_text: str,
    project_context: str | None = None,
    document_contexts: Sequence[DocumentAnalysisContext] | None = None,
) -> ProjectTypeProfile:
    """Detect project type, target platforms, and relevant engineering focus categories."""
    combined_parts = [original_text]
    if project_context:
        combined_parts.append(project_context)
    if document_contexts:
        for doc in document_contexts:
            combined_parts.append(doc.filename)
            combined_parts.append(doc.extracted_text[:4000])
    haystack = " ".join(combined_parts).lower()

    platforms: list[str] = []
    if re.search(r"\bandroid\b", haystack):
        platforms.append("Android")
    if re.search(r"\bios\b|\biphone\b|\bipad\b", haystack):
        platforms.append("iOS")
    if re.search(r"\bmobile app|\breact native\b|\bflutter\b", haystack) and not platforms:
        platforms.extend(["Android", "iOS"])
    if re.search(r"\bweb app|\bwebapp|\bsaas\b|\bbrowser\b|\bportal\b|\bdashboard\b|\bwebsite\b|\breact\b|\bnext\.js\b", haystack):
        platforms.append("Web")
    if re.search(r"\bapi\b|\bbackend\b|\brest\b|\bgraphql\b|\bmicroservice\b", haystack) and "Web" not in platforms:
        platforms.append("Backend / API")
    if not platforms:
        platforms.append("Web")

    is_mobile = "Android" in platforms or "iOS" in platforms or bool(
        re.search(r"\bmobile\b|\bandroid\b|\bios\b|\bflutter\b|\breact native\b", haystack)
    )
    is_ecommerce = bool(
        re.search(r"\be-?commerce\b|\bshopping cart\b|\bcheckout\b|\bstorefront\b|\bshopify\b|\bcatalog\b|\border management\b", haystack)
    )
    is_ai = bool(
        re.search(r"\bai[- ]powered\b|\bllm\b|\bchatbot\b|\bmachine learning\b|\bopenai\b|\bgemini\b|\bgroq\b|\brag\b", haystack)
    )
    is_management = bool(
        re.search(r"\bmanagement system\b|\bcrm\b|\berp\b|\binventory\b|\bhr system\b|\bworkflow management\b", haystack)
    )
    is_static_website = bool(
        re.search(r"\bportfolio\b|\blanding page\b|\bbrochure\b|\bmarketing site\b|\bstatic site\b", haystack)
    ) and not (is_mobile or is_ecommerce or is_management)

    if is_mobile and "Web" in platforms:
        project_type = "Cross-Platform Mobile & Web Application"
    elif "Android" in platforms and "iOS" not in platforms:
        project_type = "Android Mobile Application"
    elif "iOS" in platforms and "Android" not in platforms:
        project_type = "iOS Mobile Application"
    elif is_mobile:
        project_type = "Mobile Application"
    elif is_ecommerce:
        project_type = "E-Commerce Platform"
    elif is_ai:
        project_type = "AI-Powered Web Application"
    elif is_static_website:
        project_type = "Website"
    elif is_management:
        project_type = "Management System / Web Application"
    elif "Backend / API" in platforms and "Web" not in platforms:
        project_type = "Backend API Platform"
    else:
        project_type = "Web Application"

    categories: list[str] = []
    if is_static_website:
        categories.extend(
            [
                "Core Workflows",
                "Responsive Design",
                "Accessibility",
                "Input Validation & Error Handling",
                "Performance & Reliability",
                "Testing & Deployment",
            ]
        )
    else:
        categories.extend(
            [
                "Authentication & Authorization",
                "User Roles & Permissions",
                "Core Workflows",
                "Input Validation & Error Handling",
                "Data Storage & Database",
                "Security & Privacy",
                "Performance & Reliability",
                "Testing & Deployment",
            ]
        )
        if re.search(r"\bapi\b|\bwebhook\b|\bintegration|\bpayment|\bstripe\b|\bslack\b|\boauth\b", haystack):
            categories.append("API Integrations")
        if re.search(r"\bnotif|\bemail\b|\bsms\b|\bpush\b|\balert\b|\breminder\b", haystack) or is_mobile:
            categories.append("Notifications")
        if is_management or is_ecommerce or re.search(r"\badmin\b|\bmoderator\b|\boperator\b", haystack):
            categories.append("Admin Functionality")
        if "Web" in platforms:
            categories.extend(["Responsive Design", "Accessibility"])
        if is_mobile:
            categories.append("Mobile Offline, Device Permissions & Store Compliance")
        if is_ai:
            categories.append("AI Safety, Grounding & Latency Controls")

    return ProjectTypeProfile(
        project_type=project_type,
        platforms=tuple(platforms),
        relevant_categories=tuple(dict.fromkeys(categories)),
    )


def infer_requirement_category(title: str, description: str) -> str:
    """Infer a concise domain category for a requirement when omitted."""
    text = f"{title} {description}".lower()
    if re.search(r"\bconflict|\bcontradict|\bdisagree", text):
        return "Conflict"
    if re.search(r"\blogin\b|\bsign[- ]?in\b|\bauth|\bsso\b|\bmfa\b|\boauth\b|\bjwt\b|\bpassword\b", text):
        return "Authentication & Authorization"
    if re.search(r"\brole\b|\brbac\b|\bpermission|\baccess control\b|\badmin\b", text):
        return "User Roles & Permissions"
    if re.search(r"\bsecurity\b|\bprivacy\b|\bgdpr\b|\bhipaa\b|\bencrypt|\baudit\b|\bcompliance\b", text):
        return "Security & Privacy"
    if re.search(r"\bdatabase\b|\bpostgres|\bstorage\b|\bschema\b|\bbackup\b|\bretention\b|\bdata\b", text):
        return "Data Storage & Database"
    if re.search(r"\bapi\b|\bwebhook\b|\bintegration|\bpayment\b|\bstripe\b|\bsync\b", text):
        return "API Integrations"
    if re.search(r"\bresponsive\b|\bmobile layout\b|\bviewport\b", text):
        return "Responsive Design"
    if re.search(r"\baccessibility\b|\bwcag\b|\bscreen reader\b|\bkeyboard\b", text):
        return "Accessibility"
    if re.search(r"\bperformance\b|\blatency\b|\buptime\b|\bsla\b|\breliability\b|\bcaching\b|\bscale\b", text):
        return "Performance & Reliability"
    if re.search(r"\bnotif|\bemail\b|\bpush\b|\bsms\b|\balert\b", text):
        return "Notifications"
    if re.search(r"\bvalidat|\berror\b|\bfallback\b|\bretry\b", text):
        return "Input Validation & Error Handling"
    if re.search(r"\btest|\bci/cd\b|\bdeploy|\bmonitoring\b|\blogging\b", text):
        return "Testing & Deployment"
    if re.search(r"\bdeadline\b|\btimeline\b|\bbudget\b|\blaunch\b", text):
        return "Scope & Constraints"
    return "Core Workflows"


def infer_requirement_priority(
    status: RequirementStatus,
    category: str,
    title: str,
    description: str,
) -> RequirementPriority:
    """Estimate requirement priority cleanly when omitted by a model/mock response."""
    text = f"{title} {description}".lower()
    if category in {
        "Conflict",
        "Authentication & Authorization",
        "Security & Privacy",
        "Scope & Constraints",
    }:
        return "HIGH"
    if status == RequirementStatus.CONFIRMED and category in {
        "Core Workflows",
        "User Roles & Permissions",
        "Data Storage & Database",
        "API Integrations",
    }:
        return "HIGH"
    if re.search(r"\bmust\b|\bcritical\b|\bprimary\b|\bcore\b|\bpayment\b|\bdeadline\b|\bbudget\b", text):
        return "HIGH"
    if category in {"Accessibility", "Notifications", "Responsive Design"} and status == RequirementStatus.MISSING:
        return "MEDIUM"
    if status == RequirementStatus.MISSING:
        return "MEDIUM"
    return "MEDIUM"


def _significant_tokens(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    return {tok for tok in cleaned.split() if len(tok) >= 3 and tok not in _STOPWORDS}


def _are_duplicate_requirements(first: Requirement, second: Requirement) -> bool:
    """Return True only when two requirements clearly express the same capability across sources."""
    # Never merge explicit items with MISSING/AI_INFERRED items or conflicting statuses
    if first.status != second.status:
        return False
    first_src = first.source_type or ("DOCUMENT" if first.source_document_id else "USER_INPUT")
    second_src = second.source_type or ("DOCUMENT" if second.source_document_id else "USER_INPUT")
    if first_src == "AI_INFERRED" or second_src == "AI_INFERRED":
        return False
    # Preserve distinct requirements from different parts of a document unless identical titles
    t1 = " ".join(first.title.lower().split())
    t2 = " ".join(second.title.lower().split())
    if t1 == t2:
        return True
    if first_src == second_src:
        return False

    toks1 = _significant_tokens(first.title)
    toks2 = _significant_tokens(second.title)
    if toks1 and toks2:
        overlap = len(toks1 & toks2)
        min_len = min(len(toks1), len(toks2))
        union_len = len(toks1 | toks2)
        if overlap >= 1 and (overlap == min_len or (overlap / union_len) >= 0.65):
            return True

    ratio = SequenceMatcher(None, t1, t2).ratio()
    return ratio >= 0.85


def _merge_label_with_corroboration(doc_label: str | None, fallback_filename: str | None = None) -> str:
    base = (doc_label or fallback_filename or "Uploaded Document").strip()
    if "+ Client Request" in base:
        return base[:120]
    suffix = " + Client Request"
    return f"{base[: 120 - len(suffix)]}{suffix}"


def _pick_richer_requirement(
    first: Requirement,
    second: Requirement,
    submitted_original_text: str,
) -> Requirement:
    """Merge an overlapping USER_INPUT and DOCUMENT requirement while keeping document provenance."""
    def _score(item: Requirement) -> tuple[int, int, int, int]:
        return (
            1 if (item.source_document_id is not None or item.source_type == "DOCUMENT") else 0,
            1 if item.source_page is not None else 0,
            len(item.source_text or ""),
            len(item.description.strip()),
        )

    if _score(second) > _score(first):
        primary, secondary = second, first
    else:
        primary, secondary = first, second

    richer_desc = (
        primary.description
        if len(primary.description.strip()) >= len(secondary.description.strip())
        else f"{primary.description.strip()} ({secondary.title.strip()})"[:2000]
    )
    merged_label = primary.source_label
    has_client_corroboration = (
        secondary.source_type == "USER_INPUT"
        or (secondary.source_label or "") == "Client Request"
        or (
            bool(secondary.source_text)
            and secondary.source_text.lower() in submitted_original_text.lower()
        )
    )
    if has_client_corroboration and primary.source_document_id is not None:
        merged_label = _merge_label_with_corroboration(primary.source_label)

    # Ensure priority reflects highest urgency between merged entries
    priority_rank = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
    p1 = primary.priority or infer_requirement_priority(
        primary.status, primary.category or "General", primary.title, primary.description
    )
    p2 = secondary.priority or infer_requirement_priority(
        secondary.status, secondary.category or "General", secondary.title, secondary.description
    )
    best_priority: RequirementPriority = p1 if priority_rank[p1] >= priority_rank[p2] else p2

    return primary.model_copy(
        update={
            "description": richer_desc,
            "source_label": merged_label,
            "priority": best_priority,
            "source_type": "DOCUMENT" if primary.source_document_id is not None else primary.source_type,
        }
    )


def consolidate_multisource_requirements(
    analysis: AnalysisResponse,
    submitted_original_text: str,
) -> AnalysisResponse:
    """Deduplicate overlapping user/document requirements, enrich metadata, and recount totals."""
    enriched: list[Requirement] = []
    for req in analysis.requirements:
        category = req.category or infer_requirement_category(req.title, req.description)
        priority = req.priority or infer_requirement_priority(
            req.status, category, req.title, req.description
        )
        source_type = req.source_type
        if req.is_inferred or (req.status == RequirementStatus.MISSING and req.source_text is None):
            source_type = "AI_INFERRED"
        elif req.source_document_id is not None:
            source_type = "DOCUMENT"
        elif source_type is None:
            source_type = "USER_INPUT"

        enriched.append(
            req.model_copy(
                update={
                    "category": category[:100],
                    "priority": priority,
                    "source_type": source_type,
                }
            )
        )

    merged: list[Requirement] = []
    for candidate in enriched:
        matched_idx: int | None = None
        for idx, existing in enumerate(merged):
            if _are_duplicate_requirements(existing, candidate):
                matched_idx = idx
                break
        if matched_idx is None:
            merged.append(candidate)
        else:
            merged[matched_idx] = _pick_richer_requirement(
                merged[matched_idx], candidate, submitted_original_text
            )

    reindexed: list[Requirement] = [
        item.model_copy(update={"id": f"REQ-{idx:03d}"})
        for idx, item in enumerate(merged, start=1)
    ]

    confirmed_count = sum(1 for item in reindexed if item.status == RequirementStatus.CONFIRMED)
    unclear_count = sum(1 for item in reindexed if item.status == RequirementStatus.UNCLEAR)
    missing_count = sum(1 for item in reindexed if item.status == RequirementStatus.MISSING)

    return analysis.model_copy(
        update={
            "requirements": reindexed,
            "total_requirements": len(reindexed),
            "confirmed_count": confirmed_count,
            "unclear_count": unclear_count,
            "missing_count": missing_count,
        }
    )


def build_structured_brief_sections(
    *,
    original_text: str,
    project_context: str | None,
    analysis: AnalysisResponse,
    brief: ProjectBrief,
    clarifications: Sequence[ClarificationQuestion] = (),
    deliverables: Sequence[DeliverableItem] = (),
    document_contexts: Sequence[DocumentAnalysisContext] | None = None,
) -> dict[str, list[str]]:
    """Build all 13 traceable brief sections from consolidated multi-source artifacts."""
    profile = infer_project_type_profile(
        original_text,
        project_context=project_context,
        document_contexts=document_contexts,
    )

    user_reqs = [
        r for r in analysis.requirements
        if (r.source_type == "USER_INPUT" or (r.source_document_id is None and not r.is_inferred))
        and r.status != RequirementStatus.MISSING
    ]
    doc_reqs = [
        r for r in analysis.requirements
        if r.source_type == "DOCUMENT" or r.source_document_id is not None
    ]
    ai_recs = [
        r for r in analysis.requirements
        if r.is_inferred or r.source_type == "AI_INFERRED"
    ]
    nfr_categories = {
        "Security & Privacy",
        "Performance & Reliability",
        "Accessibility",
        "Responsive Design",
        "Testing & Deployment",
        "Input Validation & Error Handling",
    }
    tech_categories = {
        "Data Storage & Database",
        "API Integrations",
        "Authentication & Authorization",
        "Mobile Offline, Device Permissions & Store Compliance",
        "AI Safety, Grounding & Latency Controls",
    }

    functional_items = [
        f"[{r.id}] {r.title}: {r.description}"
        for r in analysis.requirements
        if not r.is_inferred
        and r.status != RequirementStatus.MISSING
        and (r.category or "") not in nfr_categories
    ] or list(brief.scope_in)

    nfr_items = [
        f"[{r.id}] {r.title}: {r.description}"
        for r in analysis.requirements
        if (r.category or "") in nfr_categories and not r.is_inferred
    ]
    nfr_items.extend(c for c in brief.constraints if c not in nfr_items)

    role_workflow_items = list(brief.target_users)
    for r in analysis.requirements:
        if r.category in {"User Roles & Permissions", "Core Workflows"} and not r.is_inferred:
            line = f"[{r.id}] {r.title}: {r.description}"
            if line not in role_workflow_items:
                role_workflow_items.append(line)

    tech_items = [
        f"[{r.id}] {r.title}: {r.description}"
        for r in analysis.requirements
        if (r.category or "") in tech_categories and not r.is_inferred
    ]

    ai_rec_lines = [
        f"[AI-Recommended · Optional] [{r.id}] {r.title}: {r.description}"
        for r in ai_recs
    ]
    ai_rec_titles_lower = [r.title.strip().lower() for r in ai_recs if r.title.strip()]
    for item in brief.assumptions:
        lowered_item = item.lower()
        if "[ai-recommended" in lowered_item and item not in ai_rec_lines:
            if not any(title in lowered_item for title in ai_rec_titles_lower):
                ai_rec_lines.append(item)

    missing_and_clarifications = [
        f"[{q.priority.value}] [{q.id}] {q.question}"
        + (f" — Answered: {q.answer}" if q.answered and q.answer else " (Pending client decision)")
        for q in clarifications
    ]

    conflicts_and_constraints = [
        f"[Conflict] [{r.id}] {r.title}: {r.description}"
        for r in analysis.requirements
        if r.category == "Conflict" or "conflict" in r.description.lower()
    ]
    conflicts_and_constraints.extend(brief.constraints)
    conflicts_and_constraints.extend(
        a for a in brief.assumptions if "[ai-recommended" not in a.lower()
    )

    deliverable_lines = [
        f"[{d.id}] {d.title} ({d.category or 'General'}): {d.description}"
        for d in deliverables
    ]

    evidence_lines = []
    for r in analysis.requirements:
        if r.source_text:
            origin = r.source_label or "Client Request"
            page_part = f" (Page {r.source_page})" if r.source_page and f"p. {r.source_page}" not in origin else ""
            evidence_lines.append(f"[{r.id}] {r.title} — {origin}{page_part}: \"{r.source_text}\"")

    return {
        "Project Overview": [brief.summary, *brief.objectives],
        "Project Type and Platform": [
            f"Type: {profile.project_type}",
            f"Platforms: {', '.join(profile.platforms)}",
            f"Evaluated Engineering Areas: {', '.join(profile.relevant_categories)}",
        ],
        "User-Provided Requirements": [
            f"[{r.id}] ({r.status.value}) {r.title}: {r.description}" for r in user_reqs
        ],
        "Document-Extracted Requirements": [
            f"[{r.id}] ({r.status.value} · {r.source_label or 'Document'}) {r.title}: {r.description}"
            for r in doc_reqs
        ],
        "Consolidated Functional Requirements": functional_items,
        "Non-Functional Requirements": nfr_items,
        "AI-Recommended Requirements": ai_rec_lines,
        "User Roles and Workflows": role_workflow_items,
        "Technical Considerations": tech_items,
        "Missing Decisions and Clarifications": missing_and_clarifications,
        "Risks, Dependencies and Constraints": conflicts_and_constraints,
        "Deliverables and Acceptance Criteria": deliverable_lines,
        "Source Evidence and Page References": evidence_lines,
    }

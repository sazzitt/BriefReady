"""Canonical brief hashing, clarification brief sync, and structured version diff service."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from difflib import SequenceMatcher
from typing import Any
from uuid import UUID

from app.repositories.models import (
    ClarificationRecord,
    DeliverableRecord,
    ProjectBriefVersionRecord,
    RequirementRecord,
)
from app.schemas.output_models import ClarificationQuestion, DeliverableItem, ProjectBrief
from app.schemas.persistence import (
    BriefVersionComparisonResponse,
    BriefVersionSummaryResponse,
    DiffSummaryCounts,
    EntityModifiedItem,
    ListSectionDiff,
    ModifiedTextItem,
    ScalarFieldDiff,
    StructuredEntityDiff,
)
from app.schemas.requirement import Requirement

_BRIEF_LIST_FIELDS: tuple[str, ...] = (
    "objectives",
    "scope_in",
    "scope_out",
    "target_users",
    "constraints",
    "assumptions",
)

_MODIFIED_ITEM_SIMILARITY_THRESHOLD = 0.55


def _norm(value: str) -> str:
    return " ".join(value.split())


def normalize_brief(brief: ProjectBrief) -> ProjectBrief:
    """Return a whitespace-normalized ProjectBrief for stable hashing and comparison."""
    return ProjectBrief(
        title=_norm(brief.title),
        summary=_norm(brief.summary),
        objectives=[_norm(item) for item in brief.objectives if _norm(item)],
        scope_in=[_norm(item) for item in brief.scope_in if _norm(item)],
        scope_out=[_norm(item) for item in brief.scope_out if _norm(item)],
        target_users=[_norm(item) for item in brief.target_users if _norm(item)],
        constraints=[_norm(item) for item in brief.constraints if _norm(item)],
        assumptions=[_norm(item) for item in brief.assumptions if _norm(item)],
    )


def are_briefs_equivalent(first: ProjectBrief, second: ProjectBrief) -> bool:
    """Return True when all normalized brief fields are identical."""
    return normalize_brief(first).model_dump() == normalize_brief(second).model_dump()


def serialize_requirements_snapshot(
    requirements: Sequence[Requirement | RequirementRecord | dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert requirement records or schemas into deterministic snapshot dictionaries."""
    items: list[dict[str, Any]] = []
    for item in requirements:
        if isinstance(item, dict):
            req_id = str(item.get("id") or "")
            title = _norm(str(item.get("title") or ""))
            desc = _norm(str(item.get("description") or ""))
            status_val = str(item.get("status") or "")
            source_raw = item.get("source_text")
            clr_needed = bool(item.get("clarification_needed"))
            source_doc_id = item.get("source_document_id")
            source_page = item.get("source_page")
            source_label = item.get("source_label")
            is_inferred = bool(item.get("is_inferred", False))
            category = item.get("category")
            priority = item.get("priority")
            source_type = item.get("source_type")
        else:
            schema = item.to_schema() if isinstance(item, RequirementRecord) else item
            req_id = schema.id
            title = _norm(schema.title)
            desc = _norm(schema.description)
            status_val = schema.status.value
            source_raw = schema.source_text
            clr_needed = schema.clarification_needed
            source_doc_id = str(schema.source_document_id) if schema.source_document_id else None
            source_page = schema.source_page
            source_label = schema.source_label
            is_inferred = schema.is_inferred
            category = schema.category
            priority = schema.priority
            source_type = schema.source_type

        payload: dict[str, Any] = {
            "id": req_id,
            "title": title,
            "description": desc,
            "status": status_val,
            "source_text": _norm(str(source_raw)) if source_raw is not None else None,
            "clarification_needed": clr_needed,
        }
        if source_doc_id is not None:
            payload["source_document_id"] = str(source_doc_id)
        if source_page is not None:
            payload["source_page"] = int(source_page)
        if source_label is not None:
            payload["source_label"] = str(source_label)
        if is_inferred:
            payload["is_inferred"] = True
        if category is not None:
            payload["category"] = str(category)
        if priority is not None:
            payload["priority"] = str(priority)
        if source_type is not None:
            payload["source_type"] = str(source_type)
        items.append(payload)
    return items


def serialize_clarifications_snapshot(
    clarifications: Sequence[ClarificationQuestion | ClarificationRecord | dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert clarification records or schemas into deterministic snapshot dictionaries."""
    items: list[dict[str, Any]] = []
    for item in clarifications:
        if isinstance(item, dict):
            q_id = str(item.get("id") or "")
            q_text = _norm(str(item.get("question") or ""))
            priority = str(item.get("priority") or "")
            reason = _norm(str(item.get("reason") or ""))
            rel = sorted(str(r) for r in (item.get("related_requirement_ids") or []))
            answered = bool(item.get("answered"))
            raw_ans = item.get("answer")
        else:
            schema = item.to_schema() if isinstance(item, ClarificationRecord) else item
            q_id = schema.id
            q_text = _norm(schema.question)
            priority = schema.priority.value
            reason = _norm(schema.reason)
            rel = sorted(schema.related_requirement_ids)
            answered = schema.answered
            raw_ans = schema.answer

        items.append(
            {
                "id": q_id,
                "question": q_text,
                "priority": priority,
                "reason": reason,
                "related_requirement_ids": rel,
                "answered": answered,
                "answer": _norm(str(raw_ans)) if answered and raw_ans is not None else None,
            }
        )
    return items


def serialize_deliverables_snapshot(
    deliverables: Sequence[DeliverableItem | DeliverableRecord | dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert deliverable records or schemas into deterministic snapshot dictionaries."""
    items: list[dict[str, Any]] = []
    for item in deliverables:
        if isinstance(item, dict):
            del_id = str(item.get("id") or "")
            title = _norm(str(item.get("title") or ""))
            desc = _norm(str(item.get("description") or ""))
            category = item.get("category")
            completed = bool(item.get("completed"))
            rel = sorted(str(r) for r in (item.get("related_requirement_ids") or []))
        else:
            schema = item.to_schema() if isinstance(item, DeliverableRecord) else item
            del_id = schema.id
            title = _norm(schema.title)
            desc = _norm(schema.description)
            category = schema.category
            completed = schema.completed
            rel = sorted(schema.related_requirement_ids)

        items.append(
            {
                "id": del_id,
                "title": title,
                "description": desc,
                "category": _norm(str(category)) if category else None,
                "completed": completed,
                "related_requirement_ids": rel,
            }
        )
    return items


def compute_version_content_hash(
    *,
    brief: ProjectBrief,
    requirements: Sequence[dict[str, Any]] = (),
    clarifications: Sequence[dict[str, Any]] = (),
    deliverables: Sequence[dict[str, Any]] = (),
) -> str:
    """Compute a deterministic 64-char SHA-256 hash over canonical brief and context snapshots."""
    payload = {
        "brief": normalize_brief(brief).model_dump(),
        "requirements": serialize_requirements_snapshot(requirements),
        "clarifications": serialize_clarifications_snapshot(clarifications),
        "deliverables": serialize_deliverables_snapshot(deliverables),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def apply_clarification_to_brief(
    brief: ProjectBrief,
    clarification: ClarificationRecord,
) -> ProjectBrief:
    """Deterministically reflect a clarification answer or clearance into brief constraints."""
    prefix = f"[{clarification.question_code}]"
    remaining_constraints = [
        item for item in brief.constraints if not item.startswith(prefix)
    ]

    if clarification.answered and clarification.answer:
        entry = f"{prefix} {_norm(clarification.question)} — {_norm(clarification.answer)}"
        if len(entry) > 500:
            entry = entry[:497].rstrip() + "..."
        updated_constraints = [*remaining_constraints, entry]
    else:
        updated_constraints = remaining_constraints

    return brief.model_copy(update={"constraints": updated_constraints})


def _diff_list_section(before_items: list[str], after_items: list[str]) -> ListSectionDiff:
    norm_to_before: dict[str, list[str]] = {}
    for item in before_items:
        norm_to_before.setdefault(_norm(item).lower(), []).append(item)

    unmatched_after: list[str] = []
    unchanged_count = 0
    for item in after_items:
        key = _norm(item).lower()
        bucket = norm_to_before.get(key)
        if bucket:
            bucket.pop(0)
            unchanged_count += 1
        else:
            unmatched_after.append(item)

    # Preserve original occurrence counts accurately
    unmatched_before: list[str] = []
    counts_left = {k: len(v) for k, v in norm_to_before.items() if v}
    for item in before_items:
        key = _norm(item).lower()
        if counts_left.get(key, 0) > 0:
            unmatched_before.append(item)
            counts_left[key] -= 1

    # Pair similar unmatched items as modified edits rather than delete+add
    modified: list[ModifiedTextItem] = []
    used_after_indices: set[int] = set()
    final_removed: list[str] = []

    for old_item in unmatched_before:
        best_idx: int | None = None
        best_ratio = 0.0
        for idx, new_item in enumerate(unmatched_after):
            if idx in used_after_indices:
                continue
            ratio = SequenceMatcher(
                None, _norm(old_item).lower(), _norm(new_item).lower()
            ).ratio()
            if ratio >= _MODIFIED_ITEM_SIMILARITY_THRESHOLD and ratio > best_ratio:
                best_ratio = ratio
                best_idx = idx

        if best_idx is not None:
            used_after_indices.add(best_idx)
            modified.append(
                ModifiedTextItem(before=old_item, after=unmatched_after[best_idx])
            )
        else:
            final_removed.append(old_item)

    final_added = [
        item for idx, item in enumerate(unmatched_after) if idx not in used_after_indices
    ]
    return ListSectionDiff(
        added=final_added,
        removed=final_removed,
        modified=modified,
        unchanged_count=unchanged_count,
    )


def _entity_key(item: dict[str, Any], *, fallback_field: str) -> str:
    code = str(item.get("id") or "").strip()
    if code:
        return code
    return _norm(str(item.get(fallback_field) or "")).lower()


def _diff_entities(
    before_items: list[dict[str, Any]],
    after_items: list[dict[str, Any]],
    *,
    fallback_field: str,
    compared_fields: tuple[str, ...],
) -> StructuredEntityDiff:
    before_map: dict[str, dict[str, Any]] = {}
    for item in before_items:
        before_map[_entity_key(item, fallback_field=fallback_field)] = item

    after_map: dict[str, dict[str, Any]] = {}
    for item in after_items:
        after_map[_entity_key(item, fallback_field=fallback_field)] = item

    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    modified: list[EntityModifiedItem] = []
    unchanged_count = 0

    for key, after_item in after_map.items():
        if key not in before_map:
            added.append(after_item)
            continue
        before_item = before_map[key]
        changed_fields = [
            field
            for field in compared_fields
            if before_item.get(field) != after_item.get(field)
        ]
        if changed_fields:
            modified.append(
                EntityModifiedItem(
                    key=key,
                    changed_fields=changed_fields,
                    before=before_item,
                    after=after_item,
                )
            )
        else:
            unchanged_count += 1

    for key, before_item in before_map.items():
        if key not in after_map:
            removed.append(before_item)

    return StructuredEntityDiff(
        added=added,
        removed=removed,
        modified=modified,
        unchanged_count=unchanged_count,
    )


def compare_brief_versions(
    *,
    project_id: UUID,
    from_record: ProjectBriefVersionRecord,
    to_record: ProjectBriefVersionRecord,
    current_version: int | None,
) -> BriefVersionComparisonResponse:
    """Compute a complete structured diff between two ProjectBriefVersionRecord snapshots."""
    from_brief = from_record.to_brief_schema()
    to_brief = to_record.to_brief_schema()

    scalar_changes = {
        "title": ScalarFieldDiff(
            changed=_norm(from_brief.title) != _norm(to_brief.title),
            before=from_brief.title,
            after=to_brief.title,
        ),
        "summary": ScalarFieldDiff(
            changed=_norm(from_brief.summary) != _norm(to_brief.summary),
            before=from_brief.summary,
            after=to_brief.summary,
        ),
    }

    section_changes = {
        field: _diff_list_section(
            list(getattr(from_brief, field)),
            list(getattr(to_brief, field)),
        )
        for field in _BRIEF_LIST_FIELDS
    }

    requirements_diff = _diff_entities(
        serialize_requirements_snapshot(from_record.requirements_snapshot),
        serialize_requirements_snapshot(to_record.requirements_snapshot),
        fallback_field="title",
        compared_fields=(
            "title",
            "description",
            "status",
            "source_text",
            "clarification_needed",
        ),
    )
    clarifications_diff = _diff_entities(
        serialize_clarifications_snapshot(from_record.clarifications_snapshot),
        serialize_clarifications_snapshot(to_record.clarifications_snapshot),
        fallback_field="question",
        compared_fields=(
            "question",
            "priority",
            "reason",
            "related_requirement_ids",
            "answered",
            "answer",
        ),
    )
    deliverables_diff = _diff_entities(
        serialize_deliverables_snapshot(from_record.deliverables_snapshot),
        serialize_deliverables_snapshot(to_record.deliverables_snapshot),
        fallback_field="title",
        compared_fields=(
            "title",
            "description",
            "category",
            "completed",
            "related_requirement_ids",
        ),
    )

    changed_sections: list[str] = []
    if scalar_changes["title"].changed:
        changed_sections.append("title")
    if scalar_changes["summary"].changed:
        changed_sections.append("summary")
    for field, diff in section_changes.items():
        if diff.added or diff.removed or diff.modified:
            changed_sections.append(field)
    if requirements_diff.added or requirements_diff.removed or requirements_diff.modified:
        changed_sections.append("requirements")
    if clarifications_diff.added or clarifications_diff.removed or clarifications_diff.modified:
        changed_sections.append("clarifications")
    if deliverables_diff.added or deliverables_diff.removed or deliverables_diff.modified:
        changed_sections.append("deliverables")

    added_count = (
        sum(len(d.added) for d in section_changes.values())
        + len(requirements_diff.added)
        + len(clarifications_diff.added)
        + len(deliverables_diff.added)
    )
    removed_count = (
        sum(len(d.removed) for d in section_changes.values())
        + len(requirements_diff.removed)
        + len(clarifications_diff.removed)
        + len(deliverables_diff.removed)
    )
    modified_count = (
        sum(1 for sc in scalar_changes.values() if sc.changed)
        + sum(len(d.modified) for d in section_changes.values())
        + len(requirements_diff.modified)
        + len(clarifications_diff.modified)
        + len(deliverables_diff.modified)
    )

    return BriefVersionComparisonResponse(
        project_id=project_id,
        from_version=BriefVersionSummaryResponse.from_records(
            from_record,
            is_current=(current_version == from_record.version_number),
        ),
        to_version=BriefVersionSummaryResponse.from_records(
            to_record,
            is_current=(current_version == to_record.version_number),
        ),
        has_changes=bool(changed_sections),
        changed_sections=changed_sections,
        summary_counts=DiffSummaryCounts(
            added_count=added_count,
            removed_count=removed_count,
            modified_count=modified_count,
        ),
        scalar_changes=scalar_changes,  # type: ignore[arg-type]
        section_changes=section_changes,  # type: ignore[arg-type]
        requirements_diff=requirements_diff,
        clarifications_diff=clarifications_diff,
        deliverables_diff=deliverables_diff,
    )

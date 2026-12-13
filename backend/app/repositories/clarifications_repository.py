"""Repository for public.clarification_questions and requirement links."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

import asyncpg

from app.repositories._base import (
    DbActor,
    group_requirement_codes,
    scoped_connection,
)
from app.repositories.models import ClarificationRecord
from app.schemas.output_models import ClarificationPriority, ClarificationQuestion

_CLARIFICATION_COLUMNS = (
    "id, project_id, analysis_run_id, question_code, question, priority, reason, "
    "answered, answer, answered_at, display_order, created_at, updated_at"
)


def _row_to_clarification(
    row: Mapping[str, Any],
    *,
    related_requirement_ids: list[str],
) -> ClarificationRecord:
    return ClarificationRecord(
        id=row["id"],
        project_id=row["project_id"],
        analysis_run_id=row["analysis_run_id"],
        question_code=row["question_code"],
        question=row["question"],
        priority=ClarificationPriority(row["priority"]),
        reason=row["reason"],
        answered=row["answered"],
        answer=row["answer"],
        answered_at=row["answered_at"],
        display_order=row["display_order"],
        related_requirement_ids=related_requirement_ids,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def _fetch_links_map(
    conn: asyncpg.Connection,
    *,
    project_id: UUID,
    clarification_ids: list[UUID],
) -> dict[UUID, list[str]]:
    if not clarification_ids:
        return {}
    rows = await conn.fetch(
        """
        SELECT l.clarification_id, r.req_code
        FROM public.clarification_requirement_links AS l
        JOIN public.requirements AS r
          ON r.project_id = l.project_id
         AND r.analysis_run_id = l.analysis_run_id
         AND r.id = l.requirement_id
        WHERE l.project_id = $1
          AND l.clarification_id = ANY($2::uuid[])
        ORDER BY r.display_order ASC
        """.strip(),
        project_id,
        clarification_ids,
    )
    return group_requirement_codes(rows, entity_key="clarification_id")


class ClarificationsRepository:
    """Data-access operations for clarification questions and requirement links."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def create_batch(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        analysis_run_id: UUID,
        questions: list[ClarificationQuestion],
        requirement_id_by_code: Mapping[str, UUID],
        connection: asyncpg.Connection | None = None,
    ) -> list[ClarificationRecord]:
        """Persist clarification questions and requirement links for an analysis run."""
        if not questions:
            return []

        for question in questions:
            for req_code in question.related_requirement_ids:
                if req_code not in requirement_id_by_code:
                    raise ValueError(
                        f"Clarification {question.id} references unknown requirement {req_code!r}."
                    )

        records: list[ClarificationRecord] = []
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            if hasattr(conn, "get_server_pid") and len(questions) > 1:
                question_codes = [item.id for item in questions]
                question_texts = [item.question for item in questions]
                priorities = [item.priority.value for item in questions]
                reasons = [item.reason for item in questions]
                answered_flags = [
                    bool(item.answered and isinstance(item.answer, str) and item.answer.strip())
                    for item in questions
                ]
                answers = [
                    (
                        item.answer.strip()
                        if item.answered and isinstance(item.answer, str) and item.answer.strip()
                        else None
                    )
                    for item in questions
                ]
                orders = list(range(len(questions)))

                rows = await conn.fetch(
                    f"""
                    INSERT INTO public.clarification_questions (
                        project_id,
                        analysis_run_id,
                        question_code,
                        question,
                        priority,
                        reason,
                        answered,
                        answer,
                        display_order
                    )
                    SELECT
                        $1,
                        $2,
                        t.question_code,
                        t.question,
                        t.priority,
                        t.reason,
                        t.answered,
                        t.answer,
                        t.display_order
                    FROM UNNEST(
                        $3::varchar[],
                        $4::varchar[],
                        $5::varchar[],
                        $6::varchar[],
                        $7::boolean[],
                        $8::varchar[],
                        $9::int[]
                    ) AS t(
                        question_code,
                        question,
                        priority,
                        reason,
                        answered,
                        answer,
                        display_order
                    )
                    ORDER BY t.display_order ASC
                    RETURNING {_CLARIFICATION_COLUMNS}
                    """.strip(),
                    project_id,
                    analysis_run_id,
                    question_codes,
                    question_texts,
                    priorities,
                    reasons,
                    answered_flags,
                    answers,
                    orders,
                )

                rows_ordered = sorted(rows, key=lambda r: int(r["display_order"]))
                link_clr_ids: list[UUID] = []
                link_req_ids: list[UUID] = []
                unique_codes_by_row: list[list[str]] = []
                for item, row in zip(questions, rows_ordered):
                    unique_codes = list(dict.fromkeys(item.related_requirement_ids))
                    unique_codes_by_row.append(unique_codes)
                    for req_code in unique_codes:
                        link_clr_ids.append(row["id"])
                        link_req_ids.append(requirement_id_by_code[req_code])

                if link_clr_ids:
                    await conn.execute(
                        """
                        INSERT INTO public.clarification_requirement_links (
                            clarification_id,
                            requirement_id,
                            project_id,
                            analysis_run_id
                        )
                        SELECT t.clr_id, t.req_id, $3, $4
                        FROM UNNEST($1::uuid[], $2::uuid[]) AS t(clr_id, req_id)
                        """.strip(),
                        link_clr_ids,
                        link_req_ids,
                        project_id,
                        analysis_run_id,
                    )

                return [
                    _row_to_clarification(row, related_requirement_ids=unique_codes)
                    for row, unique_codes in zip(rows_ordered, unique_codes_by_row)
                ]

            for idx, item in enumerate(questions):
                clean_answer = (
                    item.answer.strip()
                    if item.answered and isinstance(item.answer, str) and item.answer.strip()
                    else None
                )
                answered_flag = bool(item.answered and clean_answer is not None)
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO public.clarification_questions (
                        project_id,
                        analysis_run_id,
                        question_code,
                        question,
                        priority,
                        reason,
                        answered,
                        answer,
                        display_order
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                    RETURNING {_CLARIFICATION_COLUMNS}
                    """.strip(),
                    project_id,
                    analysis_run_id,
                    item.id,
                    item.question,
                    item.priority.value,
                    item.reason,
                    answered_flag,
                    clean_answer,
                    idx,
                )
                assert row is not None

                unique_codes = list(dict.fromkeys(item.related_requirement_ids))
                for req_code in unique_codes:
                    await conn.execute(
                        """
                        INSERT INTO public.clarification_requirement_links (
                            clarification_id,
                            requirement_id,
                            project_id,
                            analysis_run_id
                        )
                        VALUES ($1, $2, $3, $4)
                        """.strip(),
                        row["id"],
                        requirement_id_by_code[req_code],
                        project_id,
                        analysis_run_id,
                    )

                records.append(
                    _row_to_clarification(row, related_requirement_ids=unique_codes)
                )
        return records

    async def list_for_run(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        analysis_run_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> list[ClarificationRecord]:
        """List clarification questions and linked req_codes for an analysis run."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_CLARIFICATION_COLUMNS} FROM public.clarification_questions "
                "WHERE project_id = $1 AND analysis_run_id = $2 "
                "ORDER BY display_order ASC, created_at ASC",
                project_id,
                analysis_run_id,
            )
            links = await _fetch_links_map(
                conn,
                project_id=project_id,
                clarification_ids=[row["id"] for row in rows],
            )
        return [
            _row_to_clarification(
                row, related_requirement_ids=links.get(row["id"], [])
            )
            for row in rows
        ]

    async def get_by_id(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        clarification_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> ClarificationRecord | None:
        """Fetch a single clarification question scoped to a project."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_CLARIFICATION_COLUMNS} FROM public.clarification_questions "
                "WHERE project_id = $1 AND id = $2",
                project_id,
                clarification_id,
            )
            if row is None:
                return None
            links = await _fetch_links_map(
                conn,
                project_id=project_id,
                clarification_ids=[row["id"]],
            )
        return _row_to_clarification(
            row, related_requirement_ids=links.get(row["id"], [])
        )

    async def update_answer(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        clarification_id: UUID,
        answered: bool,
        answer: str | None,
        connection: asyncpg.Connection | None = None,
    ) -> ClarificationRecord | None:
        """Update answer state on a clarification question; returns None if not found."""
        if answered:
            clean_answer = answer.strip() if isinstance(answer, str) else ""
            if not clean_answer or len(clean_answer) > 2000:
                raise ValueError(
                    "Answer must be between 1 and 2000 characters when answered=True."
                )
        else:
            clean_answer = None

        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                UPDATE public.clarification_questions
                SET answered = $1,
                    answer = $2
                WHERE project_id = $3 AND id = $4
                RETURNING {_CLARIFICATION_COLUMNS}
                """.strip(),
                answered,
                clean_answer,
                project_id,
                clarification_id,
            )
            if row is None:
                return None
            links = await _fetch_links_map(
                conn,
                project_id=project_id,
                clarification_ids=[row["id"]],
            )
        return _row_to_clarification(
            row, related_requirement_ids=links.get(row["id"], [])
        )

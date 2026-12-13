"""Repository for public.deliverables and requirement links."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

import asyncpg

from app.repositories._base import (
    DbActor,
    group_requirement_codes,
    lock_project_for_actor,
    scoped_connection,
)
from app.repositories.models import DeliverableRecord
from app.schemas.output_models import DeliverableItem

_DELIVERABLE_COLUMNS = (
    "id, project_id, project_brief_id, deliverable_code, title, description, "
    "category, completed, completed_at, is_active, display_order, created_at, updated_at"
)


def _row_to_deliverable(
    row: Mapping[str, Any],
    *,
    related_requirement_ids: list[str],
) -> DeliverableRecord:
    return DeliverableRecord(
        id=row["id"],
        project_id=row["project_id"],
        project_brief_id=row["project_brief_id"],
        deliverable_code=row["deliverable_code"],
        title=row["title"],
        description=row["description"],
        category=row["category"],
        completed=row["completed"],
        completed_at=row["completed_at"],
        is_active=row["is_active"],
        display_order=row["display_order"],
        related_requirement_ids=related_requirement_ids,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def _fetch_deliverable_links_map(
    conn: asyncpg.Connection,
    *,
    project_id: UUID,
    deliverable_ids: list[UUID],
) -> dict[UUID, list[str]]:
    if not deliverable_ids:
        return {}
    rows = await conn.fetch(
        """
        SELECT l.deliverable_id, r.req_code
        FROM public.deliverable_requirement_links AS l
        JOIN public.requirements AS r
          ON r.project_id = l.project_id
         AND r.id = l.requirement_id
        WHERE l.project_id = $1
          AND l.deliverable_id = ANY($2::uuid[])
        ORDER BY r.display_order ASC
        """.strip(),
        project_id,
        deliverable_ids,
    )
    return group_requirement_codes(rows, entity_key="deliverable_id")


class DeliverablesRepository:
    """Data-access operations for public.deliverables under Strategy B RLS."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def replace_active_deliverables(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        deliverables: list[DeliverableItem],
        project_brief_id: UUID | None = None,
        requirement_id_by_code: Mapping[str, UUID] | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> list[DeliverableRecord]:
        """Archive current active deliverables and insert a new active checklist."""
        id_map = requirement_id_by_code or {}
        for item in deliverables:
            for req_code in item.related_requirement_ids:
                if req_code not in id_map:
                    raise ValueError(
                        f"Deliverable {item.id} references unknown requirement {req_code!r}."
                    )

        records: list[DeliverableRecord] = []
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            await lock_project_for_actor(conn, project_id)
            await conn.execute(
                "UPDATE public.deliverables SET is_active = FALSE "
                "WHERE project_id = $1 AND is_active = TRUE",
                project_id,
            )

            if hasattr(conn, "get_server_pid") and len(deliverables) > 1:
                del_codes = [item.id for item in deliverables]
                titles = [item.title for item in deliverables]
                descriptions = [item.description for item in deliverables]
                categories = [item.category for item in deliverables]
                completed_flags = [bool(item.completed) for item in deliverables]
                orders = list(range(len(deliverables)))

                rows = await conn.fetch(
                    f"""
                    INSERT INTO public.deliverables (
                        project_id,
                        project_brief_id,
                        deliverable_code,
                        title,
                        description,
                        category,
                        completed,
                        is_active,
                        display_order
                    )
                    SELECT
                        $1,
                        $2,
                        t.deliverable_code,
                        t.title,
                        t.description,
                        t.category,
                        t.completed,
                        TRUE,
                        t.display_order
                    FROM UNNEST(
                        $3::varchar[],
                        $4::varchar[],
                        $5::varchar[],
                        $6::varchar[],
                        $7::boolean[],
                        $8::int[]
                    ) AS t(
                        deliverable_code,
                        title,
                        description,
                        category,
                        completed,
                        display_order
                    )
                    ORDER BY t.display_order ASC
                    RETURNING {_DELIVERABLE_COLUMNS}
                    """.strip(),
                    project_id,
                    project_brief_id,
                    del_codes,
                    titles,
                    descriptions,
                    categories,
                    completed_flags,
                    orders,
                )

                rows_ordered = sorted(rows, key=lambda r: int(r["display_order"]))
                link_del_ids: list[UUID] = []
                link_req_ids: list[UUID] = []
                unique_codes_by_row: list[list[str]] = []
                for item, row in zip(deliverables, rows_ordered):
                    unique_codes = list(dict.fromkeys(item.related_requirement_ids))
                    unique_codes_by_row.append(unique_codes)
                    for req_code in unique_codes:
                        link_del_ids.append(row["id"])
                        link_req_ids.append(id_map[req_code])

                if link_del_ids:
                    await conn.execute(
                        """
                        INSERT INTO public.deliverable_requirement_links (
                            deliverable_id,
                            requirement_id,
                            project_id
                        )
                        SELECT t.del_id, t.req_id, $3
                        FROM UNNEST($1::uuid[], $2::uuid[]) AS t(del_id, req_id)
                        """.strip(),
                        link_del_ids,
                        link_req_ids,
                        project_id,
                    )

                return [
                    _row_to_deliverable(row, related_requirement_ids=unique_codes)
                    for row, unique_codes in zip(rows_ordered, unique_codes_by_row)
                ]

            for idx, item in enumerate(deliverables):
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO public.deliverables (
                        project_id,
                        project_brief_id,
                        deliverable_code,
                        title,
                        description,
                        category,
                        completed,
                        is_active,
                        display_order
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, TRUE, $8)
                    RETURNING {_DELIVERABLE_COLUMNS}
                    """.strip(),
                    project_id,
                    project_brief_id,
                    item.id,
                    item.title,
                    item.description,
                    item.category,
                    bool(item.completed),
                    idx,
                )
                assert row is not None

                unique_codes = list(dict.fromkeys(item.related_requirement_ids))
                for req_code in unique_codes:
                    await conn.execute(
                        """
                        INSERT INTO public.deliverable_requirement_links (
                            deliverable_id,
                            requirement_id,
                            project_id
                        )
                        VALUES ($1, $2, $3)
                        """.strip(),
                        row["id"],
                        id_map[req_code],
                        project_id,
                    )

                records.append(
                    _row_to_deliverable(row, related_requirement_ids=unique_codes)
                )
        return records

    async def list_active_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[DeliverableRecord]:
        """List active deliverables for a project ordered by display_order."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_DELIVERABLE_COLUMNS} FROM public.deliverables "
                "WHERE project_id = $1 AND is_active = TRUE "
                "ORDER BY display_order ASC, created_at ASC",
                project_id,
            )
            links = await _fetch_deliverable_links_map(
                conn,
                project_id=project_id,
                deliverable_ids=[row["id"] for row in rows],
            )
        return [
            _row_to_deliverable(
                row, related_requirement_ids=links.get(row["id"], [])
            )
            for row in rows
        ]

    async def get_by_id(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        deliverable_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> DeliverableRecord | None:
        """Fetch an active deliverable by ID scoped to project_id."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_DELIVERABLE_COLUMNS} FROM public.deliverables "
                "WHERE project_id = $1 AND id = $2 AND is_active = TRUE",
                project_id,
                deliverable_id,
            )
            if row is None:
                return None
            links = await _fetch_deliverable_links_map(
                conn,
                project_id=project_id,
                deliverable_ids=[row["id"]],
            )
        return _row_to_deliverable(
            row, related_requirement_ids=links.get(row["id"], [])
        )

    async def set_completed(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        deliverable_id: UUID,
        completed: bool,
        connection: asyncpg.Connection | None = None,
    ) -> DeliverableRecord | None:
        """Toggle completion status on an active deliverable."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                UPDATE public.deliverables
                SET completed = $1
                WHERE project_id = $2 AND id = $3 AND is_active = TRUE
                RETURNING {_DELIVERABLE_COLUMNS}
                """.strip(),
                completed,
                project_id,
                deliverable_id,
            )
            if row is None:
                return None
            links = await _fetch_deliverable_links_map(
                conn,
                project_id=project_id,
                deliverable_ids=[row["id"]],
            )
        return _row_to_deliverable(
            row, related_requirement_ids=links.get(row["id"], [])
        )
